"""Reading and changing a user's extraction engine, and the optional local add-ons (model and OCR)."""
from __future__ import annotations

import re

from django.conf import settings
from django.db import transaction

from apps.ai.engine import (
    API_PROVIDERS, IMAGES_OCR, IMAGES_OFF, LOCAL_PROVIDER, SELECTABLE_PROVIDERS, EngineSettingsError, default_model, engine_for,
    engine_for_user, ocr_available, ocr_status, seal_key, server_key, unseal_key,
)
from apps.ai.models import UserAISettings

MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$")


def local_model_status() -> str:
    """"ready", "not_installed" (a local deploy can install it from the app) or "unavailable" (the cloud)."""
    from apps.ai.local_model_addon import current_dir

    if not settings.AI_LOCAL_MODEL_ENABLED:
        return "unavailable"
    return "ready" if current_dir() is not None else "not_installed"


def settings_payload(user) -> dict:
    row = UserAISettings.objects.filter(user=user).first()
    active = engine_for_user(user.id)
    providers = []
    for provider, meta in API_PROVIDERS.items():
        has_user_key = bool(row and unseal_key(row, provider))
        providers.append({
            "id": provider, "label": meta["label"], "kind": "api", "host": meta["host"],
            "model": (row.model_choices.get(provider) if row else "") or default_model(provider),
            "default_model": default_model(provider), "suggested_models": meta["models"],
            "key_source": "user" if has_user_key else "server" if server_key(provider) else "none",
            "key_hint": row.key_hints.get(provider, "") if has_user_key else "",
            "key_url": meta["key_url"],
        })
    from apps.ai.local_model_addon import MODEL_NAME as LOCAL_MODEL_NAME

    providers.append({
        "id": LOCAL_PROVIDER, "label": "Qwen3.5 (local)", "kind": "local", "host": "",
        "model": LOCAL_MODEL_NAME, "default_model": LOCAL_MODEL_NAME, "suggested_models": [LOCAL_MODEL_NAME],
        "key_source": "none", "key_hint": "", "key_url": "", "available": local_model_status() == "ready",
    })
    return {
        "provider": active.provider, "chosen_by_user": active.chosen_by_user,
        # "" = the text engine reads images itself (an API engine) or the server's OCR does.
        "image_provider": row.image_provider if row and _image_choice_valid(row.image_provider) else "",
        "ocr_available": ocr_available(),
        "ocr_status": ocr_status(),
        "server_default": settings.AI_TEXT_PROVIDER, "providers": providers,
        "local_enabled": settings.AI_LOCAL_MODEL_ENABLED,
        "local_model_status": local_model_status(),
    }


@transaction.atomic
def update_settings(user, *, provider: str | None = None, image_provider: str | None = None, model: str | None = None,
                    api_key: str | None = None, clear_key: bool = False) -> dict:
    """Switch the text engine (`provider`) and/or the image engine (`image_provider`).

    A model or key in the same request belongs to `provider`, or to `image_provider`
    when only that is given, so a key can be added for the image engine without
    switching the text engine.
    """
    if provider is None and image_provider is None:
        raise EngineSettingsError("Choose a text engine or an image engine.")
    if provider is not None and provider not in SELECTABLE_PROVIDERS:
        raise EngineSettingsError("Choose DeepSeek, OpenAI GPT, Claude or the local model.")
    if provider == LOCAL_PROVIDER and not settings.AI_LOCAL_MODEL_ENABLED:
        raise EngineSettingsError("The local model is not available on this server.")
    if provider == LOCAL_PROVIDER and local_model_status() != "ready":
        raise EngineSettingsError("The local model is not installed yet. Install it under Local first, then use it.")
    if image_provider == IMAGES_OCR and ocr_status() == "not_installed":
        raise EngineSettingsError("Local OCR is not installed yet. Install it under Local first, then use it.")
    if image_provider == IMAGES_OCR and not ocr_available():
        raise EngineSettingsError("Local OCR is not installed on this server. It is available when TaskFlow runs on your own computer.")
    if image_provider is not None and not _image_choice_valid(image_provider):
        raise EngineSettingsError("Images can be read by DeepSeek, OpenAI GPT, Claude or local OCR, by the text engine, or not at all.")
    row = UserAISettings.objects.select_for_update().filter(user=user).first()
    if row is None:
        row = UserAISettings(user=user, provider=provider or engine_for_user(user.id).provider)
    if provider is not None:
        row.provider = provider
    if image_provider is not None:
        row.image_provider = image_provider
    target = provider if provider is not None else image_provider
    if model is not None and target in API_PROVIDERS:
        model = model.strip()
        if model and not MODEL_NAME.match(model):
            raise EngineSettingsError("Model names use letters, digits, dots, dashes, colons and slashes only.")
        row.model_choices = {**row.model_choices, target: model} if model else {k: v for k, v in row.model_choices.items() if k != target}
    if target in API_PROVIDERS and (clear_key or api_key):
        keys, hints = dict(row.sealed_keys), dict(row.key_hints)
        keys.pop(target, None)
        hints.pop(target, None)
        if api_key:
            api_key = api_key.strip()
            if len(api_key) < 16 or len(api_key) > 400 or any(ch.isspace() for ch in api_key):
                raise EngineSettingsError("That does not look like an API key.")
            keys[target] = seal_key(row, target, api_key)
            hints[target] = api_key[-4:]
        row.sealed_keys, row.key_hints = keys, hints
    # Removing the key is allowed; the engine panel then shows the image engine as missing its key.
    if image_provider in API_PROVIDERS and not clear_key and not (unseal_key(row, image_provider) or server_key(image_provider)):
        label = API_PROVIDERS[image_provider]["label"]
        raise EngineSettingsError(f"Add a {label} API key to read images with {label}.")
    row.save()
    return settings_payload(user)


def _image_choice_valid(choice: str) -> bool:
    return choice in {"", IMAGES_OFF, *API_PROVIDERS} or (choice == IMAGES_OCR and ocr_available())


def verify_settings(user, provider: str) -> dict:
    """Free provider call that proves the effective key works. Never returns the key."""
    from apps.ai.providers import verify_api_key
    from apps.ai.providers.llm_common import LlmApiError

    if provider not in API_PROVIDERS:
        raise EngineSettingsError("Only API engines have a key to check.")
    row = UserAISettings.objects.filter(user=user).first()
    engine = engine_for(provider, user_key=unseal_key(row, provider) if row else "")
    if not engine.api_key:
        return {"ok": False, "message": "No API key is saved for this provider yet."}
    try:
        verify_api_key(provider, engine.api_key)
    except LlmApiError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": f"{API_PROVIDERS[provider]['label']} accepted the key."}


def local_ocr_payload() -> dict:
    """The optional local OCR add-on: installed or not, and the progress of an install."""
    from apps.ai import addons, ocr_addon

    return addons.payload(ocr_addon.ADDON_SPEC, ocr_status())


def start_local_ocr_install(user) -> dict:
    from apps.ai import addons, ocr_addon
    from apps.ai.tasks import install_local_ocr

    if ocr_status() == "unavailable":
        raise EngineSettingsError("Local OCR is not available on this server. It is available when TaskFlow runs on your own computer.")
    addons.queue_install(ocr_addon.ADDON_SPEC, user, install_local_ocr)
    return local_ocr_payload()


def uninstall_local_ocr() -> dict:
    from apps.ai import addons, ocr_addon

    if addons.busy(ocr_addon.ADDON_SPEC):
        raise EngineSettingsError("Local OCR is being installed. Wait until it finishes, then remove it.")
    # Removing it while in use is allowed: those accounts read images with their text engine again.
    with transaction.atomic():
        UserAISettings.objects.filter(image_provider=IMAGES_OCR).update(image_provider="")
        addons.remove(ocr_addon.ADDON_SPEC)
    return local_ocr_payload()


def local_model_payload() -> dict:
    """The optional local model add-on (Qwen3.5 on llama.cpp): installed or not, and install progress."""
    from apps.ai import addons, local_model_addon

    return {**addons.payload(local_model_addon.ADDON_SPEC, local_model_status()), "model": local_model_addon.MODEL_NAME}


def start_local_model_install(user) -> dict:
    from apps.ai import addons, local_model_addon
    from apps.ai.tasks import install_local_model

    if local_model_status() == "unavailable":
        raise EngineSettingsError("The local model is not available on this server. It is available when TaskFlow runs on your own computer.")
    addons.queue_install(local_model_addon.ADDON_SPEC, user, install_local_model)
    return local_model_payload()


def remove_local_model() -> dict:
    """Delete the local model add-on, unless it is being installed.

    Removing it while in use is allowed: those accounts switch text back to an API engine, the
    first one they have a key for, otherwise the server default.
    """
    from apps.ai import addons, local_model_addon

    if addons.busy(local_model_addon.ADDON_SPEC):
        raise EngineSettingsError("The local model is being installed. Wait until it finishes, then remove it.")
    with transaction.atomic():
        for row in UserAISettings.objects.select_for_update().filter(provider=LOCAL_PROVIDER):
            row.provider = fallback_api_provider(row)
            row.save(update_fields=["provider", "updated_at"])
        addons.remove(local_model_addon.ADDON_SPEC)
    return local_model_payload()


def fallback_api_provider(row) -> str:
    """The API engine an account returns to when its local model goes away."""
    for provider in API_PROVIDERS:
        if unseal_key(row, provider) or server_key(provider):
            return provider
    return settings.AI_TEXT_PROVIDER if settings.AI_TEXT_PROVIDER in API_PROVIDERS else next(iter(API_PROVIDERS))
