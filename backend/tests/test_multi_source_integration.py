"""All provider HTTP is simulated; shared owner/grant/pipeline contracts."""
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet
from django.utils import timezone
from rest_framework.test import APIClient

from apps.inbox.schemas import EventEnvelope
from apps.inbox.models import RawItem
from apps.integrations.authorization import normalize_tokens
from apps.integrations.models import OAuthCredential, SourceConnection, SyncRun
from apps.integrations.providers.registry import REAL_PROVIDERS, client_for, required_scopes
from apps.integrations.providers.errors import ProviderError
from apps.integrations.security import seal
from apps.integrations.services import ensure_demo_connections, get_provider_connection
from apps.integrations.sync import queue_sync, recover_syncs
from apps.work.models import TaskEvidence


@pytest.fixture
def configured(settings):
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    for name in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "MICROSOFT_OAUTH_CLIENT_ID", "MICROSOFT_OAUTH_CLIENT_SECRET", "SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET", "ZOOM_OAUTH_CLIENT_ID"):
        setattr(settings, name, "test-only")
    for provider in REAL_PROVIDERS:
        name = "SOURCE_OAUTH_REDIRECT_URI" if provider == "gmail" else provider.upper() + "_OAUTH_REDIRECT_URI"
        setattr(settings, name, f"https://testserver/api/v1/oauth/{provider}/callback/")
    return settings


def payload(provider):
    return {"access_token": "test-access", "refresh_token": "test-refresh", "expires_in": 3600, "scope": " ".join(required_scopes(provider))}


@pytest.mark.django_db
@pytest.mark.parametrize("provider", REAL_PROVIDERS)
def test_oauth_provider_bound_state_and_owned_account(provider, configured, demo_user, api_client, monkeypatch):
    cls = type(client_for(provider))
    monkeypatch.setattr(cls, "exchange", lambda self, **kw: payload(provider))
    namespace = "workspace" if provider in {"outlook", "slack"} else ""
    monkeypatch.setattr(cls, "identity", lambda self, token: {"sub": "verified", "email": "test@example.invalid", "account_namespace": namespace})
    if provider == "gmail":
        monkeypatch.setattr(cls, "get", lambda *args, **kw: {})
    launcher = next(c for c in ensure_demo_connections(demo_user) if c.provider == provider)
    start = api_client.post(f"/api/v1/connections/{launcher.id}/oauth/start/", {}, format="json")
    assert start.status_code == 200, start.content
    state = parse_qs(urlsplit(start.json()["authorization_url"]).query)["state"][0]
    other = "zoom" if provider != "zoom" else "gmail"
    assert api_client.get(f"/api/v1/oauth/{other}/callback/", {"state": state, "code": "test", "format": "json"}).status_code == 400
    response = api_client.get(f"/api/v1/oauth/{provider}/callback/", {"state": state, "code": "test", "format": "json"})
    assert response.status_code == 200, response.content
    connection = SourceConnection.objects.get(pk=response.json()["connection"]["id"])
    assert connection.provider == provider and connection.user_id == demo_user.id
    assert connection.identity_kind == "provider" and connection.authorization_status == "authorized"
    assert "test-access" not in connection.credential.encrypted_tokens
    assert api_client.get(f"/api/v1/oauth/{provider}/callback/", {"state": state, "code": "test"}).status_code == 400


def account(user, provider):
    connection = get_provider_connection(user, provider, "verified-" + provider,
        account_namespace="workspace" if provider in {"slack", "outlook"} else "", display_name="test@example.invalid")
    connection.authorization_status = "authorized"
    connection.next_sync_at = timezone.now() - timedelta(seconds=1)
    connection.save()
    OAuthCredential.objects.create(connection=connection, encrypted_tokens=seal(payload(provider), connection=connection),
        expires_at=timezone.now() + timedelta(hours=1), scopes=list(required_scopes(provider)))
    return connection


def event(provider, connection_id):
    return EventEnvelope(event_id=provider + ":one", provider=provider, connection_id=connection_id,
        event_type="message", external_id="one", conversation_id="thread", occurred_at=timezone.now(),
        author={"name": "QA"}, recipients=[], subject=provider + " action",
        text="Please send the report by 2026-10-10T14:00:00+11:00.")


@pytest.mark.django_db
def test_four_sources_poll_together_dedupe_and_one_failure_isolated(configured, demo_user, monkeypatch):
    connections = [account(demo_user, p) for p in REAL_PROVIDERS]
    gmail = type(client_for("gmail"))
    def gmail_get(self, path, token, **kwargs):
        if path == "profile": return {"historyId": "1"}
        if path == "messages": return {"messages": [{"id": "one"}]}
        if path == "history": return {"historyId": "2", "history": [{"messagesAdded": [{"message": {"id": "one"}}]}]}
        return {"id": "one", "labelIds": ["INBOX"]}
    monkeypatch.setattr(gmail, "get", gmail_get)
    monkeypatch.setattr(gmail, "normalize", lambda self, data, cid, **kwargs: event("gmail", cid))
    for provider in ("outlook", "slack", "zoom"):
        monkeypatch.setattr(type(client_for(provider)), "fetch_page", lambda self, token, state, cid, email, p=provider, **kwargs: ([event(p, cid)], {}, False))
    recover_syncs()
    assert SyncRun.objects.filter(status="finished").count() == 4
    assert RawItem.objects.count() == 4
    assert set(TaskEvidence.objects.values_list("raw_item__connection__provider", flat=True)) == set(REAL_PROVIDERS)
    for connection in connections:
        SourceConnection.objects.filter(pk=connection.id).update(next_sync_at=timezone.now() - timedelta(seconds=1))
        queue_sync(connection.id, user_id=demo_user.id)
    assert RawItem.objects.count() == 4
    assert SyncRun.objects.filter(skipped_count=1).count() == 4
    def failed(*args, **kwargs): raise ProviderError("permissions")
    monkeypatch.setattr(type(client_for("slack")), "fetch_page", failed)
    for connection in connections:
        SourceConnection.objects.filter(pk=connection.id).update(next_sync_at=timezone.now() - timedelta(seconds=1))
        queue_sync(connection.id, user_id=demo_user.id)
    assert SourceConnection.objects.get(provider="slack").authorization_status == "reauth_required"
    assert SourceConnection.objects.exclude(provider="slack").filter(authorization_status="authorized").count() == 3
    assert SyncRun.objects.filter(status="failed").count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("provider", ("outlook", "slack", "zoom"))
def test_other_owner_cannot_sync_disconnect_or_authorize(provider, configured, demo_user):
    from django.contrib.auth import get_user_model
    connection = account(demo_user, provider)
    other = get_user_model().objects.create_user(username="other-source-owner")
    client = APIClient()
    client.force_authenticate(other)
    for action in ("api-sync", "disconnect", "oauth/start"):
        assert client.post(f"/api/v1/connections/{connection.id}/{action}/", {}, format="json").status_code == 404


def test_slack_nonexpiring_and_rotating_grants(configured):
    data = payload("slack")
    data.pop("refresh_token")
    data.pop("expires_in")
    saved, _, expires = normalize_tokens(data, provider="slack")
    assert expires > timezone.now() + timedelta(days=365)
    assert saved["refresh_token"] is None
    with pytest.raises(ProviderError):
        normalize_tokens({**payload("zoom"), "scope": "user:read:user"}, provider="zoom")
