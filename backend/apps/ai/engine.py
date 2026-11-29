"""Which text extractor runs, and with whose key.

The server default comes from settings (AI_TEXT_PROVIDER and the provider's key
in the environment). A user can pick another engine on the Connections page and
bring their own API key; it is stored sealed and bound to that user. Extraction
for one raw item runs inside `use_engine(engine_for_user(user_id))`, so every
extractor, including the OCR ones that hand text on, sees the same choice.

Image attachments can go to a different API engine than the text: `Engine.image`
is None when the text engine reads them itself, IMAGES_OFF when they are skipped,
or the engine that transcribes them before the text engine extracts tasks: an API
engine, or IMAGES_OCR for the server's local OCR (local deploys only).
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace

from cryptography.fernet import InvalidToken
from django.conf import settings

API_PROVIDERS = {
    "deepseek": {"label": "DeepSeek", "host": "api.deepseek.com", "model_setting": "AI_DEEPSEEK_MODEL",
                 "key_setting": "DEEPSEEK_API_KEY", "models": ["deepseek-flash"],
                 "key_url": "https://platform.deepseek.com/api_keys"},
    "openai": {"label": "OpenAI GPT", "host": "api.openai.com", "model_setting": "AI_OPENAI_MODEL",
               "key_setting": "OPENAI_API_KEY", "models": ["gpt-5-mini", "gpt-5", "gpt-5-nano"],
               "key_url": "https://platform.openai.com/api-keys"},
    "anthropic": {"label": "Claude", "host": "api.anthropic.com", "model_setting": "AI_ANTHROPIC_MODEL",
                  "key_setting": "ANTHROPIC_API_KEY", "models": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
                  "key_url": "https://platform.claude.com/settings/keys"},
}
LOCAL_PROVIDER = "qwen35"
SELECTABLE_PROVIDERS = (*API_PROVIDERS, LOCAL_PROVIDER)
IMAGES_OFF = "off"
IMAGES_OCR = "ocr"
OCR_PROVIDERS = ("easyocr", "paddleocr", "hybrid_ocr")


class EngineSettingsError(Exception):
    """Safe to show to the user."""


@dataclass(frozen=True)
class Engine:
    provider: str
    model: str = ""
    api_key: str = ""
    key_source: str = ""  # "user", "server" or "" (none)
    chosen_by_user: bool = False
    image: Engine | None = None  # See the module docstring.

    def __repr__(self) -> str:  # Keep keys out of logs and tracebacks.
        return f"Engine(provider={self.provider!r}, model={self.model!r}, key_source={self.key_source!r}, image={self.image!r})"


_active: ContextVar[Engine | None] = ContextVar("ai_engine", default=None)


def default_model(provider: str) -> str:
    meta = API_PROVIDERS.get(provider)
    return str(getattr(settings, meta["model_setting"], "") or meta["models"][0]) if meta else ""


def server_key(provider: str) -> str:
    meta = API_PROVIDERS.get(provider)
    return str(getattr(settings, meta["key_setting"], "") or "").strip() if meta else ""


def server_engine() -> Engine:
    provider = settings.AI_TEXT_PROVIDER
    key = server_key(provider)
    return Engine(provider, default_model(provider), key, "server" if key else "")


def engine_for(provider: str, *, model: str = "", user_key: str = "", chosen_by_user: bool = False) -> Engine:
    key, source = (user_key, "user") if user_key else (server_key(provider), "server")
    return Engine(provider, model or default_model(provider), key, source if key else "", chosen_by_user)


def engine_for_user(user_id) -> Engine:
    from apps.ai.models import UserAISettings

    row = UserAISettings.objects.filter(user_id=user_id).first()
    if row is None or row.provider not in SELECTABLE_PROVIDERS:
        return server_engine()
    if row.provider == LOCAL_PROVIDER and not settings.AI_LOCAL_MODEL_ENABLED:
        return replace(server_engine(), image=image_engine(row, settings.AI_TEXT_PROVIDER))
    text = engine_for(row.provider, model=row.model_choices.get(row.provider, ""), user_key=unseal_key(row, row.provider),
                      chosen_by_user=True)
    return replace(text, image=image_engine(row, text.provider))


def ocr_configured() -> bool:
    """This deploy offers local OCR (local Docker); the cloud bundle never does."""
    return settings.AI_VISION_PROVIDER in OCR_PROVIDERS


def ocr_installed() -> bool:
    """The OCR packages are an optional add-on installed from the app (apps.ai.ocr_addon)."""
    from importlib.util import find_spec

    from apps.ai import ocr_addon

    ocr_addon.activate()

    modules = {"easyocr": ("easyocr",), "paddleocr": ("paddleocr",), "hybrid_ocr": ("easyocr", "paddleocr")}
    return all(find_spec(name) is not None for name in modules.get(settings.AI_VISION_PROVIDER, ("easyocr",)))


def ocr_available() -> bool:
    return ocr_configured() and ocr_installed()


def ocr_status() -> str:
    """"ready", "not_installed" (a local deploy that can install it from the app) or "unavailable" (cloud)."""
    if not ocr_configured():
        return "unavailable"
    return "ready" if ocr_installed() else "not_installed"


def image_engine(row, text_provider: str) -> Engine | None:
    choice = row.image_provider if row else ""
    if choice == IMAGES_OFF:
        return Engine(IMAGES_OFF)
    if choice == IMAGES_OCR:
        return Engine(IMAGES_OCR, settings.AI_VISION_PROVIDER) if ocr_available() else None
    if choice not in API_PROVIDERS or choice == text_provider:
        return None
    return engine_for(choice, model=row.model_choices.get(choice, ""), user_key=unseal_key(row, choice), chosen_by_user=True)


def current_engine() -> Engine:
    return _active.get() or server_engine()


@contextmanager
def use_engine(engine: Engine):
    token = _active.set(engine)
    try:
        yield engine
    finally:
        _active.reset(token)


def credentials(provider: str) -> tuple[str, str]:
    """(model, key) for an API extractor: the active engine's when it is this provider, else the server's."""
    engine = current_engine()
    if engine.provider == provider:
        return engine.model or default_model(provider), engine.api_key
    return default_model(provider), server_key(provider)


def seal_key(row, provider: str, key: str) -> str:
    from apps.integrations.security import CredentialError, cipher

    try:
        payload = {"user_id": row.user_id, "provider": provider, "key": key}
        return cipher().encrypt(json.dumps(payload).encode()).decode()
    except CredentialError:
        raise EngineSettingsError("API keys cannot be saved because server encryption is not configured "
                                  "(SOURCE_TOKEN_ENCRYPTION_KEYS).") from None


def unseal_key(row, provider: str) -> str:
    from apps.integrations.security import CredentialError, cipher

    sealed = row.sealed_keys.get(provider)
    if not sealed:
        return ""
    try:
        payload = json.loads(cipher().decrypt(sealed.encode()))
        if payload.get("user_id") != row.user_id or payload.get("provider") != provider:
            return ""
        return str(payload.get("key") or "")
    except (CredentialError, InvalidToken, ValueError, TypeError, UnicodeError):
        return ""  # A rotated-away key reads as missing; the user is asked to enter it again.
