"""OpenAI GPT extraction with the shared prompt, fence and validation (llm_common).

The system prompt is the same constant as for DeepSeek, so OpenAI's automatic
prefix caching applies; the message and its context go in the user message.
"""
from __future__ import annotations

import json
import logging
import time

import requests

from apps.ai.engine import credentials
from apps.ai.providers.llm_common import (
    IMAGE_PROMPT, MAX_INPUT_CHARS, SYSTEM_PROMPT, LlmApiError, attachment_images, extraction_result, image_request, image_texts,
    openai_content, user_message,
)
from apps.ai.schemas import ContentBundle, ExtractionResult

logger = logging.getLogger(__name__)

API_URL = "https://api.openai.com/v1/chat/completions"
MODELS_URL = "https://api.openai.com/v1/models"
# USD per 1M tokens (cached input, input, output), checked 2026-10.
PRICES = {
    "gpt-5-mini": (0.025, 0.25, 2.0),
    "gpt-5": (0.125, 1.25, 10.0),
    "gpt-5-nano": (0.005, 0.05, 0.4),
}
# Reasoning models reject a custom temperature and take a reasoning effort instead.
REASONING_PREFIXES = ("gpt-5", "o1", "o3", "o4")


class OpenAIError(LlmApiError):
    """Safe to show: never contains the API key or message content."""


class OpenAITextExtractor:
    provider = "openai"  # Listed in LLM_TEXT_PROVIDERS: it judges relevance instead of the email rules.

    def __init__(self) -> None:
        self.model, self._key = credentials(self.provider)
        if not self._key:
            raise OpenAIError("OpenAI is selected but its API key is not configured. Add one on the Connections page.")

    def extract(self, bundle: ContentBundle) -> ExtractionResult:
        text = bundle.text.strip()
        if not text and not bundle.subject.strip():
            return ExtractionResult(False, [], "Empty content; OpenAI was not called.")
        payload, usage = self._complete(openai_content(user_message(bundle, text[:MAX_INPUT_CHARS]), bundle))
        return extraction_result(bundle, payload, usage, label="OpenAI", model=self.model)

    def read_images(self, bundle: ContentBundle) -> tuple[list[str], dict]:
        """Transcriptions of the image attachments, one per image, for another engine to extract from."""
        payload, usage = self._complete(openai_content(image_request(bundle), bundle), system=IMAGE_PROMPT)
        return image_texts(payload, len(attachment_images(bundle)), label="OpenAI"), usage

    def _complete(self, content, *, system: str = SYSTEM_PROMPT) -> tuple[dict, dict]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
            "max_completion_tokens": 6000,
        }
        if self.model.startswith(REASONING_PREFIXES):
            body["reasoning_effort"] = "low"
        else:
            body["temperature"] = 0
        headers = {"Authorization": f"Bearer {self._key}"}
        for attempt in range(3):
            if attempt:
                time.sleep(2 ** attempt)
            try:
                response = requests.post(API_URL, json=body, headers=headers, timeout=(5, 120))
            except requests.RequestException:
                continue
            if response.status_code == 429 and _error_code(response) == "insufficient_quota":
                raise OpenAIError("OpenAI account quota or billing limit is exhausted.")
            if response.status_code == 429 or response.status_code >= 500:
                continue
            if response.status_code in {401, 403}:
                raise OpenAIError("OpenAI rejected the API key.")
            if response.status_code == 404:
                raise OpenAIError(f"OpenAI does not offer the model {self.model} to this key.")
            if not response.ok:
                raise OpenAIError(f"OpenAI request failed with HTTP {response.status_code}.")
            try:
                data = response.json()
                choice = data["choices"][0]
                if choice.get("finish_reason") == "content_filter":
                    raise OpenAIError("OpenAI declined to process this message.")
                content = choice["message"].get("content") or ""
                payload = json.loads(content) if content.strip() and choice.get("finish_reason") != "length" else None
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                payload = None
            if not isinstance(payload, dict):
                continue  # Truncated or empty JSON: try again rather than reading it as "no tasks".
            raw = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            details = raw.get("prompt_tokens_details") if isinstance(raw.get("prompt_tokens_details"), dict) else {}
            cached = int(details.get("cached_tokens") or 0)
            usage = {
                "prompt_cache_hit_tokens": cached,
                "prompt_cache_miss_tokens": max(0, int(raw.get("prompt_tokens") or 0) - cached),
                "completion_tokens": int(raw.get("completion_tokens") or 0),
            }
            logger.info("OpenAI usage model=%s cached=%s uncached=%s output=%s", self.model, *usage.values())
            return payload, usage
        raise OpenAIError("OpenAI was unavailable or returned no usable json after 3 attempts.")


def _error_code(response) -> str:
    try:
        return str(response.json().get("error", {}).get("code") or "")
    except (ValueError, AttributeError):
        return ""


def verify_key(key: str) -> None:
    """Free check (lists models); raises OpenAIError with a safe message."""
    try:
        response = requests.get(MODELS_URL, headers={"Authorization": f"Bearer {key}"}, timeout=(5, 15))
    except requests.RequestException:
        raise OpenAIError("OpenAI could not be reached.") from None
    if response.status_code in {401, 403}:
        raise OpenAIError("OpenAI rejected the API key.")
    if not response.ok:
        raise OpenAIError(f"OpenAI returned HTTP {response.status_code}.")
