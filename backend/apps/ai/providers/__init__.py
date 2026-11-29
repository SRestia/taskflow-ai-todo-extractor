from django.conf import settings

from apps.ai.engine import API_PROVIDERS, IMAGES_OCR, IMAGES_OFF, OCR_PROVIDERS, current_engine, ocr_installed


# Providers that read whole messages and decide relevance themselves.
LLM_TEXT_PROVIDERS = {"deepseek", "openai", "anthropic", "qwen35"}

_TEXT_PROVIDERS = {
    **{key: {"label": meta["label"], "kind": "api", "host": meta["host"]} for key, meta in API_PROVIDERS.items()},
    "qwen35": {"label": "Qwen3.5", "kind": "local", "host": ""},
    "gliner": {"label": "GLiNER", "kind": "local", "host": ""},
    "mock": {"label": "Rule-based demo extractor", "kind": "local", "host": ""},
}
_VISION_PROVIDERS = {
    "easyocr": {"label": "EasyOCR", "kind": "local"},
    "paddleocr": {"label": "PaddleOCR", "kind": "local"},
    "hybrid_ocr": {"label": "Hybrid OCR", "kind": "local"},
    "placeholder": {"label": "Not enabled", "kind": "none"},
}


def engine_status(engine=None, *, check_availability=False):
    """What reads messages and images right now. Never includes credentials."""
    engine = engine or current_engine()
    provider = engine.provider
    meta = _TEXT_PROVIDERS.get(provider, {"label": provider, "kind": "unknown", "host": ""})
    ready = bool(engine.api_key) if provider in API_PROVIDERS else provider in _TEXT_PROVIDERS
    if provider == "qwen35":
        from apps.ai.providers.qwen_text import _model_for_backend, _resolve_backend

        try:
            model = _model_for_backend(_resolve_backend())
        except RuntimeError:
            model, ready = "", False
        if check_availability and ready:
            from apps.ai.providers.qwen_text import qwen_ready
            ready = qwen_ready()
    elif provider in API_PROVIDERS:
        model = engine.model
    else:
        model = {"gliner": settings.AI_GLINER_MODEL, "mock": "mock-text-extractor-v1"}.get(provider, "")
    return {
        "text": {
            "provider": provider, "label": meta["label"], "kind": meta["kind"], "model": model, "host": meta["host"],
            "ready": ready,
            "judges_relevance": provider in LLM_TEXT_PROVIDERS,
        },
        "vision": _image_status(engine, model, ready),
    }


def _image_status(engine, text_model: str, text_ready: bool) -> dict:
    """Who reads image attachments: the text engine, a separate API engine, OCR, or nobody."""
    image = engine.image
    if image is not None and image.provider == IMAGES_OFF:
        return {"provider": IMAGES_OFF, "label": "Off", "kind": "none", "model": "", "ready": True, "separate": True}
    if image is not None and image.provider == IMAGES_OCR:
        return {"provider": IMAGES_OCR, "label": "Local OCR", "kind": "local", "model": ocr_model(), "ready": True, "separate": True}
    if image is not None:
        meta = API_PROVIDERS[image.provider]
        return {"provider": image.provider, "label": meta["label"], "kind": "api", "model": image.model,
                "ready": bool(image.api_key), "separate": True}
    if engine.provider in API_PROVIDERS:
        return {"provider": engine.provider, "label": API_PROVIDERS[engine.provider]["label"], "kind": "api",
                "model": text_model, "ready": text_ready, "separate": False}
    vision = settings.AI_VISION_PROVIDER
    if vision in OCR_PROVIDERS and not ocr_installed():
        return {"provider": vision, "label": "Not installed", "kind": "none", "model": "", "ready": False, "separate": False}
    vision_meta = _VISION_PROVIDERS.get(vision, {"label": vision, "kind": "unknown"})
    return {"provider": vision, "label": vision_meta["label"], "kind": vision_meta["kind"], "model": ocr_model(),
            "ready": vision != "placeholder", "separate": False}


def ocr_model() -> str:
    paddle = settings.AI_PADDLEOCR_MODEL + "@" + settings.AI_PADDLEOCR_ENGINE
    return {"easyocr": settings.AI_VISION_MODEL, "paddleocr": paddle, "hybrid_ocr": "EasyOCR + " + paddle}.get(settings.AI_VISION_PROVIDER, "")


def ocr_image_texts(attachments) -> list[str]:
    """Text the server's OCR reads from each image attachment, in order (local deploys only)."""
    from apps.ai.providers import easyocr_vision, hybrid_ocr_vision, paddleocr_vision

    texts = []
    for attachment, path in easyocr_vision.image_attachments(attachments):
        if settings.AI_VISION_PROVIDER == "hybrid_ocr":
            lines, _ = hybrid_ocr_vision.recognize_attachment(attachment, path)
        elif settings.AI_VISION_PROVIDER == "easyocr":
            lines = easyocr_vision.recognize_image(path)
        else:
            lines = paddleocr_vision.recognize_image(path)
        texts.append("\n".join(line.text for line in lines))
    return texts


def text_extractor():
    """The active engine's text extractor; every provider returns ExtractionResult."""
    from apps.ai.providers.gliner_text import GlinerTextExtractor
    from apps.ai.providers.mock_text import MockTextExtractor

    provider = current_engine().provider
    if provider == "deepseek":
        from apps.ai.providers.deepseek_text import DeepSeekTextExtractor
        return DeepSeekTextExtractor()
    if provider == "openai":
        from apps.ai.providers.openai_text import OpenAITextExtractor
        return OpenAITextExtractor()
    if provider == "anthropic":
        from apps.ai.providers.anthropic_text import ClaudeTextExtractor
        return ClaudeTextExtractor()
    if provider == "qwen35":
        from apps.ai.providers.qwen_text import QwenTextExtractor
        return QwenTextExtractor()
    if provider == "gliner":
        return GlinerTextExtractor()
    if provider == "mock":
        return MockTextExtractor()
    raise ValueError(f"Unsupported AI_TEXT_PROVIDER: {provider}")


def verify_api_key(provider: str, key: str) -> None:
    """A free request that proves the key works; raises LlmApiError with a safe message."""
    if provider == "deepseek":
        from apps.ai.providers.deepseek_text import verify_key
    elif provider == "openai":
        from apps.ai.providers.openai_text import verify_key
    elif provider == "anthropic":
        from apps.ai.providers.anthropic_text import verify_key
    else:
        raise ValueError(provider)
    verify_key(key)


def estimated_cost_usd(provider: str, model: str, usage: dict) -> float | None:
    """List-price estimate for one run, or None when the model's price is unknown."""
    from apps.ai.providers.anthropic_text import PRICES as CLAUDE_PRICES
    from apps.ai.providers.deepseek_text import PRICE_PER_MILLION as DEEPSEEK_PRICE
    from apps.ai.providers.openai_text import PRICES as OPENAI_PRICES

    if provider == "deepseek":
        rates = tuple(DEEPSEEK_PRICE[key] for key in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "completion_tokens"))
    else:
        rates = {"openai": OPENAI_PRICES, "anthropic": CLAUDE_PRICES}.get(provider, {}).get(model)
    if not rates:
        return None
    tokens = (usage.get("prompt_cache_hit_tokens", 0), usage.get("prompt_cache_miss_tokens", 0), usage.get("completion_tokens", 0))
    return sum(rate * count for rate, count in zip(rates, tokens)) / 1e6
