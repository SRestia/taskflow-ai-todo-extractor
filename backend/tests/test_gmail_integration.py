import base64
import json
import logging
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock

import pytest
import requests
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.inbox.models import RawItem
from apps.integrations.authorization import access_token, disconnect, retry_revocation
from apps.integrations.logging import OAuthQueryFilter
from apps.integrations.models import OAuthAttempt, OAuthCredential, SourceConnection, SyncCursor, SyncRun
from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.google.gmail import GmailClient, GMAIL_SCOPE, checked_response
from apps.integrations.security import CredentialError, seal, unseal
from apps.integrations.serializers import SourceConnectionSerializer
from apps.integrations.services import ensure_demo_connections, get_provider_connection
from apps.integrations.sync import queue_sync, recover_syncs, run_sync
from apps.work.models import Task, TaskEvidence


@pytest.fixture
def oauth_settings(settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = "test-client-id"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "test-only-client-placeholder"
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.SOURCE_OAUTH_REDIRECT_URI = "https://testserver/api/v1/oauth/gmail/callback/"
    return settings


def tokens(**updates):
    return {"access_token": "test-access", "refresh_token": "test-refresh", "expires_in": 3600, "scope": "openid email " + GMAIL_SCOPE, **updates}


@pytest.fixture
def provider_account(oauth_settings, demo_user):
    connection = get_provider_connection(demo_user, "gmail", "verified-sub", display_name="qa@example.invalid")
    connection.authorization_status = "authorized"
    connection.status = "connected"
    connection.save()
    OAuthCredential.objects.create(connection=connection, encrypted_tokens=seal({"access_token": "test-access", "refresh_token": "test-refresh"}, connection=connection), expires_at=timezone.now() + timedelta(hours=1), scopes=[GMAIL_SCOPE])
    return connection


def start(client, connection):
    response = client.post(f"/api/v1/connections/{connection.id}/oauth/start/", {}, format="json")
    assert response.status_code == 200, response.content
    return parse_qs(urlparse(response.json()["authorization_url"]).query)


def callback(client, state, **params):
    return client.get("/api/v1/oauth/gmail/callback/", {"state": state, "code": "test-code", "format": "json", **params})


def mock_oauth(monkeypatch, sub="verified-sub", token_data=None):
    exchange = Mock(return_value=token_data if token_data is not None else tokens())
    monkeypatch.setattr(GmailClient, "exchange", exchange)
    monkeypatch.setattr(GmailClient, "identity", lambda self, token: {"sub": sub, "email": "qa@example.invalid", "email_verified": True})
    monkeypatch.setattr(GmailClient, "get", lambda self, path, token, **kwargs: {"historyId": "100"})
    return exchange


def mail(message_id="m1", text="Please send the report by 2026-10-10T14:00:00+11:00."):
    return {"id": message_id, "threadId": "thread1", "internalDate": "1790989200000", "labelIds": ["INBOX"], "payload": {
        "mimeType": "text/plain", "headers": [{"name": "From", "value": "Sender <sender@example.invalid>"}, {"name": "Subject", "value": "Report deadline"}],
        "body": {"data": base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")},
    }}


def mailbox(monkeypatch, pages=None):
    def get(self, path, token, **params):
        if path == "profile":
            return {"historyId": "100"}
        if path == "messages":
            return {"messages": [{"id": "m1"}]}
        if path == "history":
            return {"historyId": "101", "history": [{"messagesAdded": [{"message": {"id": "m1"}}]}]}
        if path.startswith("messages/"):
            return mail(path.split("/")[1])
        raise AssertionError(path)
    mock = Mock(side_effect=pages or get)
    monkeypatch.setattr(GmailClient, "get", lambda self, *args, **kwargs: mock(self, *args, **kwargs))
    return mock


def test_oauth_pkce_and_tokens_are_bound_to_verified_connection(oauth_settings, demo_user, api_client, monkeypatch):
    mock = mock_oauth(monkeypatch)
    original = ensure_demo_connections(demo_user)[0]
    query = start(api_client, original)
    assert query["code_challenge_method"] == ["S256"]
    assert "calendar.readonly" not in query["scope"][0]
    response = callback(api_client, query["state"][0])
    assert response.status_code == 200
    real = SourceConnection.objects.get(pk=response.json()["connection"]["id"])
    assert real.id != original.id and real.provider_account_id == "verified-sub"
    credential = real.credential
    assert "test-refresh" not in credential.encrypted_tokens
    assert unseal(credential.encrypted_tokens, connection=real)["refresh_token"] == "test-refresh"
    assert not OAuthCredential.objects.filter(connection=original).exists()
    original.refresh_from_db()
    assert original.status == "disconnected"
    assert callback(api_client, query["state"][0]).status_code == 400
    assert mock.call_count == 1
    with pytest.raises(CredentialError):
        unseal(credential.encrypted_tokens, connection=original)


def test_live_adapter_contract_authorization_to_raw_to_task(oauth_settings, demo_user, api_client, monkeypatch):
    mock_oauth(monkeypatch)
    mailbox(monkeypatch)
    original = ensure_demo_connections(demo_user)[0]
    response = callback(api_client, start(api_client, original)["state"][0])
    connection_id = response.json()["connection"]["id"]
    response = api_client.post(f"/api/v1/connections/{connection_id}/api-sync/", {}, format="json")
    assert response.status_code == 202
    raw = RawItem.objects.get(connection_id=connection_id)
    assert raw.event_id == "gmail:message:m1" and raw.processing_status == "processed"
    assert TaskEvidence.objects.filter(raw_item=raw, task__user=demo_user).count() == 1
    assert Task.objects.filter(user=demo_user).count() == 1
    api_client.post(f"/api/v1/connections/{connection_id}/api-sync/", {}, format="json")
    assert RawItem.objects.count() == Task.objects.count() == 1
    latest = SyncRun.objects.order_by("-id").first()
    assert latest.status == "finished" and latest.skipped_count == 1
    assert SourceConnection.objects.get(pk=connection_id).last_sync_at is not None


def test_oauth_failure_does_not_claim_connected(oauth_settings, demo_user, api_client, monkeypatch):
    exchange = mock_oauth(monkeypatch)
    exchange.side_effect = ProviderError("reauth")
    connection = ensure_demo_connections(demo_user)[0]
    state = start(api_client, connection)["state"][0]
    assert callback(api_client, state).status_code == 409
    assert not OAuthCredential.objects.exists()
    assert callback(api_client, state).status_code == 400


def test_denial_consumes_state_and_redirects_without_code(oauth_settings, demo_user, api_client):
    connection = ensure_demo_connections(demo_user)[0]
    state = start(api_client, connection)["state"][0]
    response = api_client.get("/api/v1/oauth/gmail/callback/", {"state": state, "error": "access_denied"})
    assert response.status_code == 302
    assert response["Location"] == "https://testserver/connections?authorization=failed"
    assert response["Referrer-Policy"] == "no-referrer"
    assert OAuthAttempt.objects.get().consumed_at is not None


def test_callback_other_account_session_and_expiry(oauth_settings, demo_user, api_client, monkeypatch):
    exchange = mock_oauth(monkeypatch)
    connection = ensure_demo_connections(demo_user)[0]
    state = start(api_client, connection)["state"][0]
    other = get_user_model().objects.create_user(username="other-gmail")
    second = APIClient(); second.force_authenticate(other)
    assert callback(second, state).status_code == 400
    third = APIClient(); third.force_authenticate(demo_user)
    assert callback(third, state).status_code == 400
    OAuthAttempt.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert callback(api_client, state).status_code == 400
    assert exchange.call_count == 0


@pytest.mark.parametrize("field,value", [("scope", "openid email"), ("refresh_token", ""), ("expires_in", "bad")])
def test_invalid_grant_data_is_not_saved(oauth_settings, demo_user, api_client, monkeypatch, field, value):
    mock_oauth(monkeypatch, token_data=tokens(**{field: value}))
    state = start(api_client, ensure_demo_connections(demo_user)[0])["state"][0]
    assert callback(api_client, state).status_code != 200
    assert not OAuthCredential.objects.exists()


def test_reconnect_wrong_account_does_not_overwrite_credentials(provider_account, api_client, monkeypatch):
    old = provider_account.credential.encrypted_tokens
    mock_oauth(monkeypatch, sub="other-sub")
    state = start(api_client, provider_account)["state"][0]
    assert callback(api_client, state).status_code == 502
    assert OAuthCredential.objects.get(connection=provider_account).encrypted_tokens == old


def test_serializer_never_exposes_token_fields(provider_account):
    provider_account.config = {"label": "Gmail", "access_token": "secret-plaintext", "client_secret": "secret-plaintext"}
    payload = SourceConnectionSerializer(provider_account).data
    assert "secret-plaintext" not in json.dumps(payload, default=str)
    assert "encrypted_tokens" not in payload and payload["authorization_status"] == "authorized"


def test_key_rotation_and_missing_key_fail_closed(provider_account, oauth_settings):
    credential = provider_account.credential
    old = oauth_settings.SOURCE_TOKEN_ENCRYPTION_KEYS[0]
    oauth_settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode(), old]
    assert unseal(credential.encrypted_tokens, connection=provider_account)["access_token"] == "test-access"
    oauth_settings.SOURCE_TOKEN_ENCRYPTION_KEYS = []
    with pytest.raises(CredentialError):
        unseal(credential.encrypted_tokens, connection=provider_account)


def test_expired_access_token_refreshes_and_preserves_refresh_token(provider_account, monkeypatch):
    credential = provider_account.credential
    credential.expires_at = timezone.now() - timedelta(seconds=1); credential.save()
    refresh = Mock(return_value={"access_token": "new-access", "expires_in": 3600})
    monkeypatch.setattr(GmailClient, "refresh", refresh)
    token = access_token(provider_account.id, user_id=provider_account.user_id, revision=credential.revision)
    assert token == "new-access"
    refresh.assert_called_once_with("test-refresh")
    assert access_token(provider_account.id, user_id=provider_account.user_id, revision=credential.revision) == "new-access"
    assert refresh.call_count == 1
    assert unseal(OAuthCredential.objects.get(pk=credential.pk).encrypted_tokens, connection=provider_account)["refresh_token"] == "test-refresh"


@pytest.mark.parametrize("kind,status", [("reauth", "failed"), ("rate_limit", "queued"), ("temporary", "queued")])
def test_sync_failure_records_and_backoff(provider_account, monkeypatch, kind, status):
    monkeypatch.setattr(GmailClient, "get", Mock(side_effect=ProviderError(kind, 120)))
    monkeypatch.setattr(GmailClient, "refresh", Mock(side_effect=ProviderError("reauth")))
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    provider_account.refresh_from_db()
    assert run.status == status and run.failed_count == 1
    assert provider_account.last_sync_at is None
    assert provider_account.last_error and "test-access" not in provider_account.last_error
    if kind == "reauth":
        assert provider_account.authorization_status == "reauth_required"
    else:
        assert run.next_retry_at > timezone.now()


def test_queue_outage_is_durable_and_recovers(provider_account, monkeypatch):
    from apps.integrations.tasks import sync_connection_task
    monkeypatch.setattr(sync_connection_task, "delay", Mock(side_effect=RuntimeError("test-only-sensitive-value")))
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    assert run.status == "queued" and "sensitive" not in run.error_message
    assert queue_sync(provider_account.id, user_id=provider_account.user_id).id == run.id
    mailbox(monkeypatch)
    monkeypatch.setattr(sync_connection_task, "delay", lambda run_id, owner: run_sync(run_id, user_id=owner))
    SyncRun.objects.filter(pk=run.id).update(next_retry_at=timezone.now() - timedelta(seconds=1))
    recover_syncs()
    run.refresh_from_db()
    assert run.status == "finished" and RawItem.objects.count() == 1


def test_active_sync_db_constraint(provider_account):
    SyncRun.objects.create(connection=provider_account, status="queued")
    with pytest.raises(IntegrityError), transaction.atomic():
        SyncRun.objects.create(connection=provider_account, status="started")


def test_mid_page_failure_replays_without_duplicate_imports(provider_account, monkeypatch):
    failed = {"enabled": True}
    def pages(self, path, token, **params):
        if path == "profile": return {"historyId": "100"}
        if path == "messages": return {"messages": [{"id": "m1"}, {"id": "m2"}]}
        if path == "messages/m2" and failed["enabled"]: raise ProviderError("temporary")
        if path.startswith("messages/"): return mail(path.split("/")[1])
        raise AssertionError(path)
    mailbox(monkeypatch, pages)
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    assert run.status == "queued" and RawItem.objects.count() == 1
    failed["enabled"] = False
    SyncRun.objects.filter(pk=run.id).update(next_retry_at=None)
    run_sync(run.id, user_id=provider_account.user_id)
    assert RawItem.objects.count() == 2
    assert TaskEvidence.objects.count() == 2
    assert SyncCursor.objects.get(connection=provider_account).cursor_data["history_id"] == "100"


def test_incremental_pagination_advances_cursor_only_after_last_page(provider_account, monkeypatch, oauth_settings):
    oauth_settings.SOURCE_SYNC_PAGES_PER_RUN = 1
    SyncCursor.objects.create(connection=provider_account, resource_type="gmail_messages", cursor_data={"mailbox_scope": "inbox-v1", "phase": "history", "history_id": "100", "page": ""})
    def pages(self, path, token, **params):
        assert path == "history"
        assert params["startHistoryId"] == "100"
        return {"historyId": "999", **({} if params.get("pageToken") else {"nextPageToken": "page2"})}
    mailbox(monkeypatch, pages)
    queue_sync(provider_account.id, user_id=provider_account.user_id)
    state = SyncCursor.objects.get(connection=provider_account).cursor_data
    assert state["history_id"] == "100" and state["page"] == "page2"
    queue_sync(provider_account.id, user_id=provider_account.user_id)
    assert SyncCursor.objects.get(connection=provider_account).cursor_data["history_id"] == "999"


def test_expired_history_falls_back_to_bounded_full_sync(provider_account, monkeypatch):
    SyncCursor.objects.create(connection=provider_account, resource_type="gmail_messages", cursor_data={"mailbox_scope": "inbox-v1", "phase": "history", "history_id": "1", "page": ""})
    def pages(self, path, token, **params):
        if path == "history": raise ProviderError("cursor_expired")
        if path == "profile": return {"historyId": "200"}
        if path == "messages":
            assert params["q"].startswith("after:")
            return {}
        raise AssertionError(path)
    mailbox(monkeypatch, pages)
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    assert run.status == "finished"
    assert SyncCursor.objects.get(connection=provider_account).cursor_data["history_id"] == "200"
    assert "older changes" in SourceConnectionSerializer(provider_account).data["sync_warning"]


def test_disconnect_revokes_without_deleting_user_tasks(provider_account, monkeypatch):
    mailbox(monkeypatch)
    queue_sync(provider_account.id, user_id=provider_account.user_id)
    revoke = Mock(); monkeypatch.setattr(GmailClient, "revoke", revoke)
    result = disconnect(provider_account.id, user_id=provider_account.user_id)
    assert result.authorization_status == "revoked" and result.status == "disconnected"
    assert not OAuthCredential.objects.filter(connection=provider_account).exists()
    assert Task.objects.count() == RawItem.objects.count() == 1
    revoke.assert_called_once_with("test-refresh")


def test_revocation_outage_disables_local_access_and_retains_encrypted_retry(provider_account, monkeypatch):
    monkeypatch.setattr(GmailClient, "revoke", Mock(side_effect=ProviderError("temporary")))
    result = disconnect(provider_account.id, user_id=provider_account.user_id)
    assert result.authorization_status == "revocation_pending"
    credential = OAuthCredential.objects.get(connection=provider_account)
    with pytest.raises(ProviderError):
        access_token(result.id, user_id=result.user_id, revision=credential.revision)
    monkeypatch.setattr(GmailClient, "revoke", Mock())
    result = retry_revocation(result.id, user_id=result.user_id)
    assert result.authorization_status == "revoked" and not OAuthCredential.objects.exists()


def test_disconnect_fences_inflight_network_response(provider_account, monkeypatch):
    original_revision = provider_account.credential.revision
    monkeypatch.setattr(GmailClient, "revoke", Mock())
    def pages(self, path, token, **params):
        if path == "profile": return {"historyId": "100"}
        if path == "messages": return {"messages": [{"id": "m1"}]}
        disconnect(provider_account.id, user_id=provider_account.user_id)
        return mail()
    mailbox(monkeypatch, pages)
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    assert run.status == "failed" and not RawItem.objects.exists()
    assert not OAuthCredential.objects.filter(revision=original_revision).exists()


def test_cross_user_worker_and_disconnect_rejected(provider_account, monkeypatch):
    from apps.integrations.tasks import sync_connection_task
    monkeypatch.setattr(sync_connection_task, "delay", Mock())
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    other = get_user_model().objects.create_user(username="second-owner")
    with pytest.raises(SyncRun.DoesNotExist): run_sync(run.id, user_id=other.id)
    client = APIClient(); client.force_authenticate(other)
    assert client.post(f"/api/v1/connections/{provider_account.id}/disconnect/", {}, format="json").status_code == 404
    assert client.post(f"/api/v1/connections/{provider_account.id}/api-sync/", {}, format="json").status_code == 404


def test_multipart_and_html_normalization():
    data = mail(); data["payload"]["mimeType"] = "multipart/alternative"
    data["payload"]["body"] = {}
    encode = lambda value: base64.urlsafe_b64encode(value.encode()).decode()
    data["payload"]["parts"] = [{"mimeType": "text/html", "body": {"data": encode("<p>Meeting 2pm</p><script>secret-script</script>")}}, {"mimeType": "text/plain", "body": {"data": encode("Meeting 14:00")}}]
    envelope = GmailClient().normalize(data, 1)
    assert envelope.text == "Meeting 14:00"
    data["payload"]["parts"].pop()
    envelope = GmailClient().normalize(data, 1)
    assert "Meeting 2pm" in envelope.text and "secret-script" not in envelope.text
    assert "Authorization" not in envelope.raw_payload


@pytest.mark.parametrize("status,data,kind", [(401, {}, "reauth"), (429, {}, "rate_limit"), (403, {"error": {"errors": [{"reason": "rateLimitExceeded"}]}}, "rate_limit"), (403, {}, "permissions"), (500, {}, "temporary"), (400, {"error": "invalid_grant"}, "reauth")])
def test_http_errors_are_sanitized(status, data, kind):
    response = requests.Response(); response.status_code = status
    response._content = json.dumps(data).encode()
    with pytest.raises(ProviderError) as error: checked_response(response)
    assert error.value.kind == kind


def test_oauth_code_not_logged():
    record = logging.LogRecord("django.server", logging.INFO, "", 0, 'GET /api/v1/oauth/gmail/callback/?code=%s&state=private-state HTTP/1.1', ("private-code",), None)
    OAuthQueryFilter().filter(record)
    assert "private-code" not in record.getMessage() and "private-state" not in record.getMessage()


def test_expired_token_401_refreshes_once_and_syncs(provider_account, monkeypatch):
    refresh = Mock(return_value={"access_token": "new-access", "expires_in": 3600})
    monkeypatch.setattr(GmailClient, "refresh", refresh)
    def pages(self, path, token, **params):
        if token == "test-access": raise ProviderError("reauth")
        if path == "profile": return {"historyId": "100"}
        if path == "messages": return {}
        raise AssertionError(path)
    mailbox(monkeypatch, pages)
    assert queue_sync(provider_account.id, user_id=provider_account.user_id).status == "finished"
    assert refresh.call_count == 1


def test_disconnected_stale_worker_cannot_update_status(provider_account, monkeypatch):
    from apps.integrations.sync import fail_sync
    lease = uuid.uuid4()
    run = SyncRun.objects.create(connection=provider_account, status="started", lease=lease)
    monkeypatch.setattr(GmailClient, "revoke", Mock())
    disconnect(provider_account.id, user_id=provider_account.user_id)
    fail_sync(run.id, user_id=provider_account.user_id, lease=lease, error=ProviderError("reauth"))
    provider_account.refresh_from_db()
    assert provider_account.authorization_status == "revoked" and provider_account.status == "disconnected"


@pytest.mark.django_db(transaction=True)
def test_concurrent_refresh_calls_only_refresh_once(provider_account, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import connections
    credential = provider_account.credential
    OAuthCredential.objects.filter(pk=credential.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    refresh = Mock(return_value={"access_token": "new-access", "expires_in": 3600})
    monkeypatch.setattr(GmailClient, "refresh", refresh)
    def refresh_once():
        try: return access_token(provider_account.id, user_id=provider_account.user_id, revision=credential.revision)
        finally: connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: refresh_once(), range(2))) == ["new-access", "new-access"]
    assert refresh.call_count == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_sync_delivery_only_claims_run_once(provider_account, monkeypatch, settings):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import connections
    from apps.integrations.tasks import sync_connection_task
    settings.CELERY_TASK_ALWAYS_EAGER = False
    monkeypatch.setattr(sync_connection_task, "delay", Mock())
    monkeypatch.setattr("apps.inbox.tasks.process_raw_item_task.delay", Mock())
    mock = mailbox(monkeypatch)
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    def perform():
        try: run_sync(run.id, user_id=provider_account.user_id)
        finally: connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: perform(), range(2)))
    run.refresh_from_db()
    assert run.status == "finished" and run.attempt_count == 1
    assert RawItem.objects.count() == 1
    assert sum(call.args[1] == "profile" for call in mock.call_args_list) == 1


def test_oauth_library_sends_pkce_verifier_to_fixed_https_token_endpoint(oauth_settings, monkeypatch):
    captured = []
    def respond(self, method, url, **kwargs):
        captured.append((method, url, kwargs))
        response = requests.Response()
        response.status_code = 200; response.url = url
        response.request = requests.Request(method=method, url=url, data=kwargs.get("data")).prepare()
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps({**tokens(), "token_type": "Bearer"}).encode()
        return response
    monkeypatch.setattr(requests.Session, "request", respond)
    token = GmailClient().exchange(code="test-code", redirect_uri="https://testserver/callback", verifier="test-verifier")
    assert token["access_token"] == "test-access"
    method, url, kwargs = captured[0]
    assert url == "https://oauth2.googleapis.com/token" and method == "POST"
    body = kwargs["data"]
    body = parse_qs(body) if isinstance(body, str) else body
    assert body["code_verifier"] in ("test-verifier", ["test-verifier"])
    assert kwargs["timeout"] == (5, 20) and kwargs["allow_redirects"] is False


def test_key_rotation_command_preserves_grant_revision(provider_account, oauth_settings):
    from django.core.management import call_command
    old_key = oauth_settings.SOURCE_TOKEN_ENCRYPTION_KEYS[0]
    new_key = Fernet.generate_key().decode()
    old_revision = provider_account.credential.revision
    oauth_settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [new_key, old_key]
    call_command("rotate_source_tokens")
    oauth_settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [new_key]
    credential = OAuthCredential.objects.get(connection=provider_account)
    assert unseal(credential.encrypted_tokens, connection=provider_account)["refresh_token"] == "test-refresh"
    assert credential.revision == old_revision


def test_missing_encryption_key_does_not_open_authorization(settings, demo_user, api_client):
    settings.GOOGLE_OAUTH_CLIENT_ID = "test-client"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "test-placeholder"
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = []
    response = api_client.post(f"/api/v1/connections/{ensure_demo_connections(demo_user)[0].id}/oauth/start/", {}, format="json")
    assert response.status_code == 400
    assert "SOURCE_TOKEN_ENCRYPTION_KEYS" in response.json()["missing_settings"]
    assert not OAuthAttempt.objects.exists()


def test_failed_sync_keeps_previous_success_timestamp(provider_account, monkeypatch):
    success = timezone.now() - timedelta(days=1)
    provider_account.last_sync_at = success; provider_account.save()
    monkeypatch.setattr(GmailClient, "get", Mock(side_effect=ProviderError("temporary")))
    queue_sync(provider_account.id, user_id=provider_account.user_id)
    provider_account.refresh_from_db()
    assert provider_account.last_sync_at == success


def test_lost_worker_is_recovered_and_old_lease_cannot_persist(provider_account, monkeypatch):
    from apps.integrations.tasks import sync_connection_task
    old_lease = uuid.uuid4()
    credential = provider_account.credential
    run = SyncRun.objects.create(connection=provider_account, status="started", lease=old_lease,
                                 lease_started_at=timezone.now() - timedelta(minutes=20), grant_revision=credential.revision)
    mailbox(monkeypatch)
    monkeypatch.setattr(sync_connection_task, "delay", lambda rid, owner: run_sync(rid, user_id=owner))
    recover_syncs()
    run.refresh_from_db()
    assert run.status == "finished" and RawItem.objects.count() == 1


def test_reauthorization_preserves_cursor_and_replaces_only_same_account(provider_account, api_client, monkeypatch):
    previous = provider_account.credential.revision
    cursor = SyncCursor.objects.create(connection=provider_account, resource_type="gmail_messages", cursor_data={"phase": "history", "history_id": "99", "page": ""})
    mock_oauth(monkeypatch, token_data=tokens(refresh_token=""))
    response = callback(api_client, start(api_client, provider_account)["state"][0])
    assert response.status_code == 200 and response.json()["connection"]["id"] == provider_account.id
    assert OAuthCredential.objects.get(connection=provider_account).revision != previous
    cursor.refresh_from_db(); assert cursor.cursor_data["history_id"] == "99"


def test_oauth_start_prevents_cross_host_cookie_loss(oauth_settings, demo_user, api_client):
    original = ensure_demo_connections(demo_user)[0]
    response = api_client.post(f"/api/v1/connections/{original.id}/oauth/start/", {}, format="json", HTTP_ORIGIN="https://different.example.invalid")
    assert response.status_code == 400 and "host and port" in response.json()["detail"]


def test_inbox_only_full_pages_check_current_message_labels(provider_account, monkeypatch, oauth_settings):
    oauth_settings.SOURCE_SYNC_PAGES_PER_RUN = 1
    listed = []

    def pages(self, path, token, **params):
        if path == "profile":
            return {"historyId": "500"}
        if path == "messages":
            listed.append(params)
            assert params["labelIds"] == ["INBOX"]
            if not params.get("pageToken"):
                return {"messages": [{"id": "inbox"}, {"id": "archived"}, {"id": "sent"}], "nextPageToken": "inbox-next"}
            assert params["pageToken"] == "inbox-next"
            return {"messages": [{"id": "draft"}, {"id": "spam"}, {"id": "missing-labels"}, {"id": "inbox-two"}]}
        message_id = path.split("/")[-1]
        labels = {"archived": [], "sent": ["SENT"], "draft": ["DRAFT"], "spam": ["SPAM"], "missing-labels": None}
        return {**mail(message_id), "labelIds": labels.get(message_id, ["INBOX"])}

    mailbox(monkeypatch, pages)
    queue_sync(provider_account.pk, user_id=provider_account.user_id)
    assert set(RawItem.objects.values_list("external_id", flat=True)) == {"inbox"}
    assert SyncCursor.objects.get(connection=provider_account).cursor_data["mailbox_scope"] == "inbox-v1"
    SourceConnection.objects.filter(pk=provider_account.pk).update(next_sync_at=timezone.now() - timedelta(seconds=1))
    queue_sync(provider_account.pk, user_id=provider_account.user_id)
    assert len(listed) == 2
    assert set(RawItem.objects.values_list("external_id", flat=True)) == {"inbox", "inbox-two"}


def test_inbox_history_includes_moves_in_and_skips_moves_out(provider_account, monkeypatch):
    SyncCursor.objects.create(connection=provider_account, resource_type="gmail_messages",
        cursor_data={"mailbox_scope": "inbox-v1", "phase": "history", "history_id": "100", "page": ""})
    fetched = []

    def pages(self, path, token, **params):
        if path == "history":
            assert params["labelId"] == "INBOX"
            assert params["historyTypes"] == ["messageAdded", "labelAdded"]
            return {"historyId": "200", "history": [{
                "messagesAdded": [{"message": {"id": "new"}}, {"message": {"id": "archived"}}],
                "labelsAdded": [{"message": {"id": "moved-in"}, "labelIds": ["INBOX"]},
                                {"message": {"id": "new"}, "labelIds": ["INBOX"]},
                                {"message": {"id": "not-inbox"}, "labelIds": ["STARRED"]}],
                "labelsRemoved": [{"message": {"id": "moved-out"}, "labelIds": ["INBOX"]}],
            }]}
        message_id = path.split("/")[-1]
        fetched.append(message_id)
        return {**mail(message_id), "labelIds": [] if message_id == "archived" else ["INBOX"]}

    mailbox(monkeypatch, pages)
    queue_sync(provider_account.pk, user_id=provider_account.user_id)
    assert fetched == ["new", "archived", "moved-in"]
    assert set(RawItem.objects.values_list("external_id", flat=True)) == {"new", "moved-in"}


@pytest.mark.parametrize("old", [
    {"phase": "history", "history_id": "100", "page": "all-mail-history-page"},
    {"phase": "full", "base_history": "100", "after": 1, "page": "all-mail-list-page"},
])
def test_old_all_mail_cursor_resyncs_inbox_without_deleting_or_duplicating_tasks(provider_account, monkeypatch, old):
    mailbox(monkeypatch)
    queue_sync(provider_account.pk, user_id=provider_account.user_id)
    original_item = RawItem.objects.get()
    original_task_ids = list(Task.objects.values_list("pk", flat=True))
    SyncCursor.objects.filter(connection=provider_account).update(cursor_data=old)
    calls = []

    def pages(self, path, token, **params):
        calls.append(path)
        if path == "profile":
            return {"historyId": "300"}
        if path == "messages":
            assert params["labelIds"] == ["INBOX"] and "pageToken" not in params
            return {"messages": [{"id": "m1"}]}
        return mail()

    mailbox(monkeypatch, pages)
    SourceConnection.objects.filter(pk=provider_account.pk).update(next_sync_at=timezone.now() - timedelta(seconds=1))
    run = queue_sync(provider_account.pk, user_id=provider_account.user_id)
    assert calls == ["profile", "messages", "messages/m1"]
    assert run.skipped_count == 1 and run.created_count == 0
    assert RawItem.objects.get().pk == original_item.pk
    assert list(Task.objects.values_list("pk", flat=True)) == original_task_ids
    assert SyncCursor.objects.get(connection=provider_account).cursor_data["mailbox_scope"] == "inbox-v1"
    assert not OAuthAttempt.objects.exists()


def test_authorized_row_without_credentials_cannot_sync(provider_account):
    OAuthCredential.objects.filter(connection=provider_account).delete()
    with pytest.raises(ProviderError) as error:
        queue_sync(provider_account.id, user_id=provider_account.user_id)
    assert error.value.kind == "reauth"


def test_malformed_message_is_counted_without_blocking_the_feed(provider_account, monkeypatch):
    def pages(self, path, token, **params):
        if path == "profile": return {"historyId": "100"}
        if path == "messages": return {"messages": [{"id": "bad"}, {"id": "m1"}]}
        if path == "messages/bad": return {"id": "bad", "labelIds": ["INBOX"]}  # No date: cannot be normalized.
        return mail(path.split("/")[1])
    mailbox(monkeypatch, pages)
    run = queue_sync(provider_account.id, user_id=provider_account.user_id)
    provider_account.refresh_from_db()
    assert run.status == "finished" and run.failed_count == 1 and run.created_count == 1
    assert provider_account.next_sync_at is not None


def test_unusable_grant_revocation_ends_locally_instead_of_retrying_forever(provider_account, monkeypatch):
    monkeypatch.setattr(GmailClient, "revoke", Mock(side_effect=ProviderError("reauth")))
    result = disconnect(provider_account.id, user_id=provider_account.user_id)
    assert result.authorization_status == "revoked" and not OAuthCredential.objects.exists()


def test_history_gap_warning_expires(provider_account):
    cursor = SyncCursor.objects.create(connection=provider_account, resource_type="gmail_messages",
        cursor_data={"mailbox_scope": "inbox-v1", "phase": "history", "history_id": "1", "page": "", "history_gap_at": timezone.now().isoformat()})
    assert "older changes" in SourceConnectionSerializer(provider_account).data["sync_warning"]
    cursor.cursor_data["history_gap_at"] = (timezone.now() - timedelta(days=2)).isoformat()
    cursor.save()
    assert SourceConnectionSerializer(provider_account).data["sync_warning"] == ""
