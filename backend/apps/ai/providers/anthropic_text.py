"""Claude extraction with the shared prompt, fence and validation (llm_common).

Structured outputs constrain the reply to the task schema; the constant system
prompt is marked for prompt caching. Claude's safety classifiers can decline a
message, so "default" server-side fallbacks are requested and a final refusal
fails the item instead of reading as "no tasks".
"""
from __future__ import annotations

import json
import logging
import re

import anthropic

from apps.ai.engine import credentials
from apps.ai.providers.llm_common import (
    IMAGE_PROMPT, MAX_INPUT_CHARS, SYSTEM_PROMPT, LlmApiError, LlmRefusalError, anthropic_content, attachment_images,
    extraction_result, image_request, image_texts, user_message,
)
from apps.ai.schemas import ContentBundle, ExtractionResult

logger = logging.getLogger(__name__)

# USD per 1M tokens (cache read, input, output), checked 2026-10. Cache writes are billed as input here.
PRICES = {
    "claude-opus-5-5": (0.20, 4.0, 20.0),
    "claude-sonnet-5-5": (0.20, 2.0, 10.0),
    "claude-haiku-5-5": (0.01, 0.10, 0.50),
}
# Models that take output_config.effort; older ones reject it.
EFFORT_MODELS = re.compile(r"^claude-(opus|sonnet|haiku|fable|mythos)-(5|4-[6-9])")
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_NULLABLE_STRING = {"anyOf": [{"type": "string"}, {"type": "null"}]}
TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "tasks": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"}, "description": {"type": "string"}, "evidence": {"type": "string"},
                "kind": {"type": "string", "enum": ["meeting", "deadline", "todo"]},
                "due_at": _NULLABLE_STRING, "due_date": _NULLABLE_STRING,
                "starts_at": _NULLABLE_STRING, "ends_at": _NULLABLE_STRING,
                "source_timezone": {"type": "string"},
                "time_review": {"type": "array", "items": {"type": "string"}},
                "time_evidence": {"type": "array", "items": {"type": "string"}},
                "time_resolution": {"type": "string"},
                "assignee": {"type": "string"}, "importance": {"type": "string"}, "confidence": {"type": "number"},
            },
            "required": ["title", "description", "evidence", "kind", "due_at", "due_date", "starts_at", "ends_at",
                         "source_timezone", "time_review", "time_evidence", "time_resolution", "assignee", "importance", "confidence"],
            "additionalProperties": False,
        }},
        "ignore_category": {"type": "string"},
        "suspicious_instructions": {"type": "boolean"},
    },
    "required": ["tasks", "ignore_category", "suspicious_instructions"],
    "additionalProperties": False,
}
IMAGE_SCHEMA = {
    "type": "object",
    "properties": {"images": {"type": "array", "items": {
        "type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False,
    }}},
    "required": ["images"],
    "additionalProperties": False,
}


class ClaudeError(LlmApiError):
    """Safe to show: never contains the API key or message content."""


class ClaudeTextExtractor:
    provider = "anthropic"  # Listed in LLM_TEXT_PROVIDERS: it judges relevance instead of the email rules.

    def __init__(self) -> None:
        self.model, self._key = credentials(self.provider)
        if not self._key:
            raise ClaudeError("Claude is selected but its API key is not configured. Add one on the Connections page.")

    def extract(self, bundle: ContentBundle) -> ExtractionResult:
        text = bundle.text.strip()
        if not text and not bundle.subject.strip():
            return ExtractionResult(False, [], "Empty content; Claude was not called.")
        payload, usage = self._complete(anthropic_content(user_message(bundle, text[:MAX_INPUT_CHARS]), bundle))
        return extraction_result(bundle, payload, usage, label="Claude", model=self.model)

    def read_images(self, bundle: ContentBundle) -> tuple[list[str], dict]:
        """Transcriptions of the image attachments, one per image, for another engine to extract from."""
        payload, usage = self._complete(anthropic_content(image_request(bundle), bundle), system=IMAGE_PROMPT, schema=IMAGE_SCHEMA)
        return image_texts(payload, len(attachment_images(bundle)), label="Claude"), usage

    def _complete(self, content, *, system: str = SYSTEM_PROMPT, schema: dict = TASK_SCHEMA) -> tuple[dict, dict]:
        output_config = {"format": {"type": "json_schema", "schema": schema}}
        if EFFORT_MODELS.match(self.model):
            output_config["effort"] = "low"  # Extraction is classification-like; deeper thinking adds cost, not accuracy.
        client = anthropic.Anthropic(api_key=self._key, max_retries=2, timeout=120.0)
        try:
            response = client.beta.messages.create(
                model=self.model,
                max_tokens=8000,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": content}],
                output_config=output_config,
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise ClaudeError("Claude rejected the API key.") from None
        except anthropic.NotFoundError:
            raise ClaudeError(f"Claude does not offer the model {self.model} to this key.") from None
        except anthropic.RateLimitError:
            raise ClaudeError("Claude rate limit reached; TaskFlow will try again later.") from None
        except anthropic.BadRequestError as exc:
            if "credit balance" in str(getattr(exc, "message", "")).lower():
                raise ClaudeError("Anthropic account credit balance is too low.") from None
            raise ClaudeError("Claude rejected the request (HTTP 400). Check the model name.") from None
        except anthropic.APIStatusError as exc:
            raise ClaudeError(f"Claude request failed with HTTP {exc.status_code}.") from None
        except anthropic.APIConnectionError:
            raise ClaudeError("Claude could not be reached.") from None

        if response.stop_reason == "refusal":
            raise LlmRefusalError("Claude declined to process this message. Your source is saved; choose another engine to retry it.")
        if response.stop_reason == "max_tokens":
            raise ClaudeError("Claude's reply was cut off before the task list was complete.")
        text = next((block.text for block in response.content if block.type == "text"), "")
        try:
            payload = json.loads(text)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise ClaudeError("Claude returned no usable json.")
        raw = response.usage
        cache_read = int(raw.cache_read_input_tokens or 0)
        usage = {
            "prompt_cache_hit_tokens": cache_read,
            "prompt_cache_miss_tokens": int(raw.input_tokens or 0) + int(raw.cache_creation_input_tokens or 0),
            "completion_tokens": int(raw.output_tokens or 0),
        }
        logger.info("Claude usage model=%s served_by=%s cache_read=%s uncached=%s output=%s",
                    self.model, response.model, *usage.values())
        return payload, usage


def verify_key(key: str) -> None:
    """Free check (lists models); raises ClaudeError with a safe message."""
    client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=15.0)
    try:
        client.models.list(limit=1)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise ClaudeError("Claude rejected the API key.") from None
    except anthropic.APIStatusError as exc:
        raise ClaudeError(f"Claude returned HTTP {exc.status_code}.") from None
    except anthropic.APIConnectionError:
        raise ClaudeError("Claude could not be reached.") from None
