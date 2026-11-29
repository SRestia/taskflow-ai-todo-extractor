"""DeepSeek extraction: the model decides what is a task and resolves its time.

The prompt, fence and output validation are shared with the other API
extractors in llm_common. DeepSeek reuses whole request prefixes, so the system
prompt stays byte-identical across calls and every per-message value goes in
the user message.
"""
from __future__ import annotations

import json
import logging
import time

import requests

from apps.ai.engine import credentials
from apps.ai.providers.llm_common import (  # noqa: F401 - re-exported for callers and tests
    IMAGE_PROMPT, MAX_INPUT_CHARS, SYSTEM_PROMPT, USAGE_KEYS, LlmApiError, attachment_images, delivery_hints, extraction_result,
    image_request, image_texts, openai_content, user_message,
)
from apps.ai.schemas import ContentBundle, ExtractionResult

logger = logging.getLogger(__name__)

API_URL = "https://api.deepseek.com/chat/completions"
MODELS_URL = "https://api.deepseek.com/models"
# USD per 1M tokens for deepseek-flash at peak (off-peak is half), checked 2026-10.
PRICE_PER_MILLION = {"prompt_cache_hit_tokens": 0.006, "prompt_cache_miss_tokens": 0.3, "completion_tokens": 1.2}


class DeepSeekError(LlmApiError):
    """Safe to show: never contains the API key or message content."""


class DeepSeekTextExtractor:
    provider = "deepseek"  # Listed in LLM_TEXT_PROVIDERS: it judges relevance instead of the email rules.

    def __init__(self) -> None:
        self.model, self._key = credentials(self.provider)
        if not self._key:
            raise DeepSeekError("DeepSeek is selected but its API key is not configured. Add one on the Connections page.")

    def extract(self, bundle: ContentBundle) -> ExtractionResult:
        text = bundle.text.strip()
        if not text and not bundle.subject.strip():
            return ExtractionResult(False, [], "Empty content; DeepSeek was not called.")
        payload, usage = self._complete(openai_content(user_message(bundle, text[:MAX_INPUT_CHARS]), bundle))
        return extraction_result(bundle, payload, usage, label="DeepSeek", model=self.model)

    def read_images(self, bundle: ContentBundle) -> tuple[list[str], dict]:
        """Transcriptions of the image attachments, one per image, for another engine to extract from."""
        payload, usage = self._complete(openai_content(image_request(bundle), bundle), system=IMAGE_PROMPT)
        return image_texts(payload, len(attachment_images(bundle)), label="DeepSeek"), usage

    def _complete(self, content, *, system: str = SYSTEM_PROMPT) -> tuple[dict, dict]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
            # Reasoning tokens are billed as output and add little to extraction.
            "thinking": {"type": "disabled"},
            "temperature": 0,
            "max_tokens": 3000,
        }
        headers = {"Authorization": f"Bearer {self._key}"}
        for attempt in range(3):
            if attempt:
                time.sleep(2 ** attempt)
            try:
                response = requests.post(API_URL, json=body, headers=headers, timeout=(5, 90))
            except requests.RequestException:
                continue
            if response.status_code == 429 or response.status_code >= 500:
                continue
            if response.status_code in {401, 403}:
                raise DeepSeekError("DeepSeek rejected the API key.")
            if response.status_code == 402:
                raise DeepSeekError("DeepSeek account balance is insufficient.")
            if not response.ok:
                raise DeepSeekError(f"DeepSeek request failed with HTTP {response.status_code}.")
            try:
                data = response.json()
                content = data["choices"][0]["message"]["content"] or ""
                payload = json.loads(content) if content.strip() else None
            except (ValueError, KeyError, IndexError, TypeError):
                payload = None
            if not isinstance(payload, dict):
                continue  # JSON mode can occasionally return empty content.
            raw = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            usage = {key: int(raw.get(key) or 0) for key in USAGE_KEYS}
            logger.info("DeepSeek usage model=%s cache_hit=%s cache_miss=%s output=%s", self.model,
                        usage["prompt_cache_hit_tokens"], usage["prompt_cache_miss_tokens"], usage["completion_tokens"])
            return payload, usage
        raise DeepSeekError("DeepSeek was unavailable or returned no usable json after 3 attempts.")


def verify_key(key: str) -> None:
    """Free check (lists models); raises DeepSeekError with a safe message."""
    try:
        response = requests.get(MODELS_URL, headers={"Authorization": f"Bearer {key}"}, timeout=(5, 15))
    except requests.RequestException:
        raise DeepSeekError("DeepSeek could not be reached.") from None
    if response.status_code in {401, 403}:
        raise DeepSeekError("DeepSeek rejected the API key.")
    if not response.ok:
        raise DeepSeekError(f"DeepSeek returned HTTP {response.status_code}.")
