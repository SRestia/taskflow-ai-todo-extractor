from urllib.parse import urlsplit

from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import ScopedRateThrottle

from apps.integrations.authorization import complete_authorization, consume_attempt, disconnect, missing_configuration, start_authorization
from apps.integrations.models import ConnectionIdentity, SourceConnection
from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.registry import REAL_PROVIDERS
from apps.integrations.security import CredentialError
from apps.integrations.serializers import SourceConnectionSerializer
from apps.integrations.sync import queue_sync


def source_error(exc):
    return Response({"detail": str(exc)}, status=400 if isinstance(exc, CredentialError) or exc.kind == "origin" else 409 if exc.kind == "reauth" else 429 if exc.kind == "rate_limit" else 502)


class OAuthStartView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "source_authorize"
    def post(self, request, pk):
        connection = get_object_or_404(SourceConnection, pk=pk, user=request.user)
        if connection.provider not in REAL_PROVIDERS:
            return Response({"detail": "This provider does not support authorization."}, status=501)
        try:
            missing = missing_configuration(connection.provider)
            if missing:
                connection.last_error = "Missing OAuth settings: " + ", ".join(missing)
                if connection.identity_kind != ConnectionIdentity.PROVIDER:
                    connection.status = "error"
                connection.save(update_fields=["last_error", "status", "updated_at"])
                return Response({"detail": connection.last_error, "configured": False, "missing_settings": missing, "connection": SourceConnectionSerializer(connection).data}, status=400)
            url = start_authorization(request, connection)
            return Response({"configured": True, "authorization_url": url, "connection": SourceConnectionSerializer(connection).data})
        except (ProviderError, CredentialError) as exc:
            return source_error(exc)


class OAuthCallbackView(APIView):
    def get(self, request, provider):
        if provider not in REAL_PROVIDERS:
            return Response({"detail": "This provider is not implemented."}, status=501)
        try:
            attempt = consume_attempt(request, request.query_params.get("state", ""), provider)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        result = "connected"
        try:
            if request.query_params.get("error") or not request.query_params.get("code"):
                raise ProviderError("reauth")
            connection = complete_authorization(attempt, request.query_params["code"])
        except (ProviderError, CredentialError) as exc:
            if request.query_params.get("format") == "json":
                return source_error(exc)
            result = "failed"
        except (ValidationError, TypeError, KeyError, ValueError):
            if request.query_params.get("format") == "json":
                return source_error(ProviderError("invalid"))
            result = "failed"
        if request.query_params.get("format") == "json":
            return Response({"detail": "Source account authorized.", "connection": SourceConnectionSerializer(connection).data})
        origin = urlsplit(attempt.redirect_uri)
        response = HttpResponseRedirect(f"{origin.scheme}://{origin.netloc}/connections?authorization={result}")
        response["Referrer-Policy"] = "no-referrer"
        return response


class ApiSyncView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "source_sync"
    def post(self, request, pk):
        connection = get_object_or_404(SourceConnection, pk=pk, user=request.user)
        if connection.provider not in REAL_PROVIDERS or connection.identity_kind != ConnectionIdentity.PROVIDER:
            return Response({"detail": "Authorize a real account before syncing."}, status=400)
        try:
            run = queue_sync(connection.id, user_id=request.user.id)
        except (ProviderError, CredentialError) as exc:
            return source_error(exc)
        return Response({"run_id": run.id, "status": run.status, "detail": "Source sync requested. Task processing is tracked in Imports."}, status=202)


class DisconnectView(APIView):
    def post(self, request, pk):
        connection = get_object_or_404(SourceConnection, pk=pk, user=request.user, identity_kind=ConnectionIdentity.PROVIDER)
        if connection.provider not in REAL_PROVIDERS:
            return Response({"detail": "This provider is not implemented."}, status=501)
        connection = disconnect(connection.id, user_id=request.user.id)
        return Response(SourceConnectionSerializer(connection).data)
