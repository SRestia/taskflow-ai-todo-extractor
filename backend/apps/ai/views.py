from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai.engine import EngineSettingsError
from apps.ai.services import (
    local_model_payload, local_ocr_payload, remove_local_model, settings_payload, start_local_model_install,
    start_local_ocr_install, uninstall_local_ocr, update_settings, verify_settings,
)


class AiSettingsView(APIView):
    """The signed-in user's extraction engine and which keys exist (never the keys themselves)."""

    def get(self, request):
        return Response(settings_payload(request.user))

    def put(self, request):
        data = request.data
        provider, image_provider = data.get("provider"), data.get("image_provider")
        model, api_key = data.get("model"), data.get("api_key")
        if any(value is not None and not isinstance(value, str) for value in (provider, image_provider, model, api_key)) \
                or (provider is None and image_provider is None):
            raise ValidationError({"detail": "Send provider or image_provider, and optionally model and api_key, as text."})
        try:
            return Response(update_settings(request.user, provider=provider, image_provider=image_provider, model=model,
                                            api_key=api_key or None, clear_key=data.get("clear_key") is True))
        except EngineSettingsError as exc:
            raise ValidationError({"detail": str(exc)}) from None


class AiSettingsVerifyView(APIView):
    def post(self, request):
        provider = request.data.get("provider")
        try:
            return Response(verify_settings(request.user, provider if isinstance(provider, str) else ""))
        except EngineSettingsError as exc:
            raise ValidationError({"detail": str(exc)}) from None


class LocalModelView(APIView):
    """The optional local model add-on: GET its state, DELETE removes it and everything it installed."""

    def get(self, request):
        return Response(local_model_payload())

    def delete(self, request):
        try:
            return Response(remove_local_model())
        except EngineSettingsError as exc:
            raise ValidationError({"detail": str(exc)}) from None


class LocalOcrView(APIView):
    """The optional local OCR add-on: GET its state, DELETE removes it and everything it installed."""

    def get(self, request):
        return Response(local_ocr_payload())

    def delete(self, request):
        try:
            return Response(uninstall_local_ocr())
        except EngineSettingsError as exc:
            raise ValidationError({"detail": str(exc)}) from None


class LocalOcrInstallView(APIView):
    def post(self, request):
        try:
            return Response(start_local_ocr_install(request.user), status=202)
        except EngineSettingsError as exc:
            raise ValidationError({"detail": str(exc)}) from None


class LocalModelInstallView(APIView):
    def post(self, request):
        try:
            return Response(start_local_model_install(request.user), status=202)
        except EngineSettingsError as exc:
            raise ValidationError({"detail": str(exc)}) from None
