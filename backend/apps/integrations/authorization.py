import hashlib
import secrets
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from apps.integrations.models import AuthorizationStatus, ConnectionIdentity, ConnectionStatus, OAuthAttempt, OAuthCredential, SourceConnection, SyncRun
from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.registry import client_for, required_scopes
from apps.integrations.security import CredentialError, cipher, seal, unseal
from apps.integrations.services import get_provider_connection


def missing_configuration(provider):
    names = {
        "gmail": ["GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"],
        "outlook": ["MICROSOFT_OAUTH_CLIENT_ID", "MICROSOFT_OAUTH_CLIENT_SECRET"],
        "slack": ["SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET"],
        "zoom": ["ZOOM_OAUTH_CLIENT_ID"] + ([] if settings.ZOOM_OAUTH_PUBLIC_CLIENT else ["ZOOM_OAUTH_CLIENT_SECRET"]),
    }
    missing = [name for name in [*names[provider], "SOURCE_TOKEN_ENCRYPTION_KEYS"] if not getattr(settings, name)]
    if not missing:
        cipher()
    return missing


def configured_callback(provider):
    return getattr(settings, "SOURCE_OAUTH_REDIRECT_URI" if provider == "gmail" else provider.upper() + "_OAUTH_REDIRECT_URI", "")


def safe_callback(value):
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    if parsed.scheme != "https" and not (settings.DEBUG and parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}):
        return None
    return parsed


def redirect_uri(request, provider):
    value = configured_callback(provider) or request.build_absolute_uri(f"/api/v1/oauth/{provider}/callback/")
    if safe_callback(value) is None:
        raise CredentialError()
    return value


def session_digest(request):
    if not request.session.session_key:
        request.session.save()
    return hashlib.sha256(request.session.session_key.encode()).hexdigest()


def start_authorization(request, connection):
    callback_uri = redirect_uri(request, connection.provider)
    parsed = urlsplit(callback_uri)
    origin = request.headers.get("Origin")
    if origin and origin != f"{parsed.scheme}://{parsed.netloc}":
        raise ProviderError("origin")
    verifier = secrets.token_urlsafe(64)
    attempt = OAuthAttempt.objects.create(
        connection=connection, session_digest=session_digest(request),
        encrypted_verifier=seal({"verifier": verifier}, connection=connection),
        redirect_uri=callback_uri, expires_at=timezone.now() + timedelta(minutes=10),
    )
    state = signing.dumps({"attempt_id": str(attempt.id)}, salt=f"{connection.provider}-oauth-v1")
    return client_for(connection.provider).authorization_url(state=state, redirect_uri=attempt.redirect_uri, verifier=verifier)


def consume_attempt(request, state, provider):
    try:
        data = signing.loads(state, salt=f"{provider}-oauth-v1", max_age=600)
        with transaction.atomic():
            attempt = OAuthAttempt.objects.select_for_update().select_related("connection").get(
                pk=data["attempt_id"], connection__user=request.user, connection__provider=provider,
                consumed_at__isnull=True, expires_at__gt=timezone.now(),
            )
            if not secrets.compare_digest(attempt.session_digest, session_digest(request)):
                raise ValueError()
            attempt.consumed_at = timezone.now()
            attempt.save(update_fields=["consumed_at"])
        return attempt
    except (signing.BadSignature, KeyError, ValueError, OAuthAttempt.DoesNotExist):
        raise ValueError("Invalid or expired OAuth state.") from None


def normalize_tokens(tokens, previous=None, *, provider):
    previous = previous or {}
    scopes = tokens.get("scope", "").split() if isinstance(tokens.get("scope", ""), str) else tokens.get("scope", [])
    if not set(required_scopes(provider)).issubset(scopes):
        raise ProviderError("permissions")
    refresh_token = tokens.get("refresh_token") or previous.get("refresh_token")
    if not tokens.get("access_token") or (provider != "slack" and not refresh_token):
        raise ProviderError("reauth")
    try:
        expires = max(1, min(int(tokens.get("expires_in", 315360000 if provider == "slack" and not refresh_token else 0)), 315360000 if provider == "slack" and not refresh_token else 86400))
    except (KeyError, TypeError, ValueError):
        raise ProviderError("invalid") from None
    return {"access_token": tokens["access_token"], "refresh_token": refresh_token}, scopes, timezone.now() + timedelta(seconds=expires)


def complete_authorization(attempt, code):
    client = client_for(attempt.connection.provider)
    verifier = unseal(attempt.encrypted_verifier, connection=attempt.connection)["verifier"]
    tokens = client.exchange(code=code, redirect_uri=attempt.redirect_uri, verifier=verifier)
    identity = client.identity(tokens.get("access_token", ""))
    original = attempt.connection
    if original.identity_kind == ConnectionIdentity.PROVIDER and (original.provider_account_id != identity["sub"] or original.account_namespace != identity.get("account_namespace", "")):
        raise ProviderError("invalid")
    with transaction.atomic():
        connection = get_provider_connection(original.user, original.provider, identity["sub"], account_namespace=identity.get("account_namespace", ""), display_name=identity.get("email") or identity.get("name") or original.get_provider_display())
        connection = SourceConnection.objects.select_for_update().get(pk=connection.id, user=original.user, user__is_active=True)
        old = OAuthCredential.objects.filter(connection=connection).first()
        try:
            previous = unseal(old.encrypted_tokens, connection=connection) if old else None
        except CredentialError:
            previous = None  # A rotated-out key must not block replacing the grant.
        saved, scopes, expires_at = normalize_tokens(tokens, previous, provider=original.provider)
        if connection.authorization_status == AuthorizationStatus.REVOCATION_PENDING:
            raise ProviderError("reauth")
        # Verify Gmail access under the same lock as revocation before saving a grant.
        if original.provider == "gmail":
            client.get("profile", saved["access_token"])
        OAuthCredential.objects.update_or_create(connection=connection, defaults={
            "encrypted_tokens": seal(saved, connection=connection), "expires_at": expires_at,
            "scopes": scopes, "revision": uuid.uuid4(),
        })
        SyncRun.objects.filter(connection=connection, status__in=["queued", "started"]).update(
            status="failed", finished_at=timezone.now(), error_message="Authorization changed. Start sync again.", lease=None,
        )
        connection.authorization_status = AuthorizationStatus.AUTHORIZED
        connection.status = ConnectionStatus.CONNECTED
        connection.display_name = (identity.get("email") or identity.get("name") or original.get_provider_display())[:128]
        connection.last_error = ""
        connection.next_sync_at = timezone.now()
        connection.save()
    return connection


def access_token(connection_id, *, user_id, revision, force_refresh=False):
    # Connection lock serializes refresh and disconnect, not the entire mailbox fetch.
    with transaction.atomic():
        connection = SourceConnection.objects.select_for_update().get(pk=connection_id, user_id=user_id, user__is_active=True)
        credential = OAuthCredential.objects.filter(connection=connection).first()
        if credential is None:
            raise ProviderError("reauth")
        if connection.authorization_status != AuthorizationStatus.AUTHORIZED or credential.revision != revision:
            raise ProviderError("reauth")
        tokens = unseal(credential.encrypted_tokens, connection=connection)
        if force_refresh or credential.expires_at <= timezone.now() + timedelta(seconds=60):
            if not tokens.get("refresh_token"):
                raise ProviderError("reauth")
            response = client_for(connection.provider).refresh(tokens["refresh_token"])
            response.setdefault("scope", " ".join(credential.scopes))
            saved, scopes, expires_at = normalize_tokens(response, tokens, provider=connection.provider)
            credential.encrypted_tokens = seal(saved, connection=connection)
            credential.expires_at = expires_at
            credential.scopes = scopes
            credential.save()
            tokens = saved
        return tokens["access_token"]


def disconnect(connection_id, *, user_id):
    with transaction.atomic():
        connection = SourceConnection.objects.select_for_update().get(pk=connection_id, user_id=user_id, user__is_active=True)
        connection.authorization_status = AuthorizationStatus.REVOCATION_PENDING if OAuthCredential.objects.filter(connection=connection).exists() else AuthorizationStatus.REVOKED
        connection.status = ConnectionStatus.DISCONNECTED
        connection.next_sync_at = None
        connection.last_error = ""
        connection.save()
        OAuthCredential.objects.filter(connection=connection).update(revision=uuid.uuid4())
        OAuthAttempt.objects.filter(connection=connection, consumed_at__isnull=True).update(consumed_at=timezone.now())
        SyncRun.objects.filter(connection=connection, status__in=["queued", "started"]).update(
            status="failed", finished_at=timezone.now(), lease=None, error_message="Connection disconnected.",
        )
    return retry_revocation(connection_id, user_id=user_id)


def retry_revocation(connection_id, *, user_id):
    with transaction.atomic():
        connection = SourceConnection.objects.select_for_update().get(pk=connection_id, user_id=user_id, user__is_active=True)
        if connection.authorization_status != AuthorizationStatus.REVOCATION_PENDING:
            return connection
        credential = OAuthCredential.objects.filter(connection=connection).first()
        try:
            if credential:
                tokens = unseal(credential.encrypted_tokens, connection=connection)
                client = client_for(connection.provider)
                if connection.provider in {"slack", "zoom"}:
                    # These revoke by access token; an expired one would be rejected forever.
                    if credential.expires_at <= timezone.now() + timedelta(seconds=60) and tokens.get("refresh_token"):
                        tokens = client.refresh(tokens["refresh_token"])
                    revoke_token = tokens["access_token"]
                else:
                    revoke_token = tokens.get("refresh_token") or tokens["access_token"]
                client.revoke(revoke_token)
        except ProviderError as exc:
            retry_after = exc.retry_after if exc.kind in {"temporary", "rate_limit"} else None
        except (CredentialError, KeyError):
            retry_after = None
        else:
            retry_after = None
        if retry_after:
            connection.last_error = "Local access is disabled. Provider revocation is pending; retrying later."
            connection.next_sync_at = timezone.now() + timedelta(seconds=retry_after)
        else:
            # Revoked, or the stored grant can no longer be used to revoke: either way
            # local access ends here and reconnecting must not stay blocked.
            OAuthCredential.objects.filter(connection=connection).delete()
            connection.authorization_status = AuthorizationStatus.REVOKED
            connection.last_error = ""
            connection.next_sync_at = None
        connection.save()
        return connection
