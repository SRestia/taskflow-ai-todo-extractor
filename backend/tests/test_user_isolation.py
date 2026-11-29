from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.accounts.models import UserTimePreference
from apps.inbox.models import RawItem
from apps.inbox.services.ingest import ingest_event
from apps.inbox.tasks import process_raw_item_task
from apps.integrations.models import SourceConnection
from apps.integrations.services import ensure_user_connections
from apps.work.models import CalendarEvent, DuplicateCandidate, ProtectedTimeRule, Task, TaskEvidence, TimeBlock
from apps.work.services.duplicates import resolve_duplicate
from apps.work.services.processing import process_raw_item
from tests.test_ingest_processing import make_envelope

INSTANT = datetime(2026, 10, 4, 2, tzinfo=timezone.utc)


@pytest.fixture
def accounts(db, django_user_model):
    return [django_user_model.objects.create_user(username=name, password="Isolated-test-Blue!2026") for name in ["alice", "bob"]]


@pytest.fixture
def data(accounts):
    alice, bob = accounts
    alice_connection = ensure_user_connections(alice)[0]
    bob_connection = ensure_user_connections(bob)[0]
    raw = RawItem.objects.create(connection=alice_connection, event_id="alice-source", external_id="alice-source",
        event_type="message", subject="Alice private source", text="Alice private evidence", occurred_at=INSTANT, content_hash="a" * 64)
    task = Task.objects.create(user=alice, title="Alice private task", due_at=INSTANT)
    other = Task.objects.create(user=alice, title="Alice private candidate", due_date=INSTANT.date())
    TaskEvidence.objects.create(task=task, raw_item=raw, excerpt=raw.text, source_label="Gmail")
    block = TimeBlock.objects.create(user=alice, task=task, starts_at=INSTANT, ends_at=INSTANT + timedelta(hours=1))
    event = CalendarEvent.objects.create(user=alice, source_connection=alice_connection, title="Alice private event",
        starts_at=INSTANT, ends_at=INSTANT + timedelta(hours=1))
    rule = ProtectedTimeRule.objects.create(user=alice, weekday=6, all_day=True, label="Alice rest")
    match = DuplicateCandidate.objects.create(user=alice, task=task, candidate_task=other, score=0.9)
    bob_task = Task.objects.create(user=bob, title="Bob report", due_date=INSTANT.date())
    UserTimePreference.objects.create(user=alice, timezone="Asia/Shanghai")
    client = APIClient()
    client.force_authenticate(user=bob)
    return locals()


@pytest.mark.parametrize("method,path", [
    ("get", "tasks/"), ("post", "tasks/"), ("get", "tasks/1/"), ("patch", "tasks/1/"), ("delete", "tasks/1/"),
    ("get", "tasks/today/"), ("get", "calendar/"), ("get", "connections/"),
    ("get", "preferences/timezone/"), ("put", "preferences/timezone/"), ("patch", "preferences/timezone/"),
    ("get", "preferences/protected-time/"), ("post", "preferences/protected-time/"),
    ("patch", "preferences/protected-time/1/"), ("delete", "preferences/protected-time/1/"),
    ("post", "import/text/"), ("get", "imports/1/"), ("post", "mock/events/"),
    ("post", "connections/1/mock-connect/"), ("post", "connections/1/mock-sync/"),
    ("post", "connections/1/oauth/start/"), ("post", "connections/1/api-sync/"),
    ("get", "oauth/gmail/callback/"), ("post", "duplicate-candidates/1/resolve/"),
])
def test_anonymous_business_requests_are_rejected(db, method, path):
    response = getattr(APIClient(), method)(f"/api/v1/{path}")
    assert response.status_code == 401


def test_lists_details_and_preferences_are_user_scoped(data):
    client = data["client"]
    assert [item["id"] for item in client.get("/api/v1/tasks/").json()] == [data["bob_task"].id]
    assert data["alice_connection"].id not in {item["id"] for item in client.get("/api/v1/connections/").json()}
    assert client.get("/api/v1/preferences/timezone/").json()["configured"] is False
    assert client.get("/api/v1/preferences/protected-time/").json() == []
    calendar = client.get("/api/v1/calendar/", {"start": "2026-10-03T00:00:00Z", "end": "2026-10-06T00:00:00Z"}).json()
    assert calendar["events"] == []
    assert calendar["time_blocks"] == []
    assert [item["id"] for item in calendar["due_tasks"]] == [data["bob_task"].id]
    today = client.get("/api/v1/tasks/today/", {"date": "2026-10-04"}).json()
    assert today["scheduled"] == []
    assert [item["id"] for item in today["unscheduled"]] == [data["bob_task"].id]


@pytest.mark.parametrize("method,kind,suffix,payload", [
    ("get", "task", "", {}), ("patch", "task", "", {"title": "Changed by Bob"}),
    ("patch", "task", "", {"status": "dismissed"}),
    ("get", "raw", "", {}),
    ("patch", "rule", "", {"enabled": False}), ("delete", "rule", "", {}),
    ("post", "alice_connection", "mock-connect/", {}), ("post", "alice_connection", "mock-sync/", {}),
    ("post", "alice_connection", "oauth/start/", {}), ("post", "alice_connection", "api-sync/", {}),
    ("post", "match", "resolve/", {"action": "merge"}),
    ("post", "match", "resolve/", {"action": "use_as_update"}),
    ("post", "match", "resolve/", {"action": "keep_both"}),
])
def test_b_cannot_use_a_object_ids(data, method, kind, suffix, payload):
    prefix = {"task": "tasks", "raw": "imports", "rule": "preferences/protected-time",
        "alice_connection": "connections", "match": "duplicate-candidates"}[kind]
    response = getattr(data["client"], method)(f"/api/v1/{prefix}/{data[kind].id}/{suffix}", payload, format="json")
    assert response.status_code == 404
    data["task"].refresh_from_db()
    data["match"].refresh_from_db()
    assert data["task"].title == "Alice private task"
    assert data["task"].status == "todo"
    assert data["match"].status == "pending"
    assert ProtectedTimeRule.objects.filter(pk=data["rule"].id).exists()


@pytest.mark.parametrize("field", ["user", "user_id", "evidence", "raw_item", "candidate_task", "time_blocks"])
def test_task_write_rejects_unexposed_relationship_fields(data, field):
    response = data["client"].post("/api/v1/tasks/", {"title": "Bob cannot inject IDs", field: data["task"].id}, format="json")
    assert response.status_code == 400
    assert not Task.objects.filter(title="Bob cannot inject IDs").exists()


def test_manual_creation_and_preference_writes_belong_to_b(data):
    client = data["client"]
    created = client.post("/api/v1/tasks/", {"title": "Bob meeting", "starts_at": INSTANT.isoformat(),
        "ends_at": (INSTANT + timedelta(hours=1)).isoformat()}, format="json")
    assert created.status_code == 201
    task = Task.objects.get(pk=created.json()["id"])
    assert task.user_id == data["bob"].id
    assert task.time_blocks.get().user_id == data["bob"].id
    assert client.put("/api/v1/preferences/timezone/", {"timezone": "Europe/London"}, format="json").status_code == 200
    assert UserTimePreference.objects.get(user=data["alice"]).timezone == "Asia/Shanghai"
    data["rule"].refresh_from_db()
    assert data["rule"].archived_at is None


def test_imports_and_processing_use_b_owner(data):
    response = data["client"].post("/api/v1/import/text/", {"subject": "Bob deadline", "content": "Please submit the report by 2026-10-05T10:00:00Z."}, format="json")
    assert response.status_code == 201
    raw = RawItem.objects.get(pk=response.json()["raw_item_id"])
    assert raw.connection.user_id == data["bob"].id
    assert response.json()["tasks"]
    assert {item.task.user_id for item in raw.task_evidence.select_related("task")} == {data["bob"].id}
    assert data["client"].get(f"/api/v1/imports/{raw.id}/").status_code == 200


def test_mock_envelope_rejects_foreign_connection_and_server_path(data):
    payload = asdict(make_envelope(data["alice_connection"]))
    response = data["client"].post("/api/v1/mock/events/", payload, format="json")
    assert response.status_code == 400
    assert not RawItem.objects.filter(event_id="evt-fixed").exists()
    payload["connection_id"] = data["bob_connection"].id
    payload["attachments"] = [{"filename": "private.png", "mime_type": "image/png", "local_path": "/app/media/another-account.png"}]
    assert data["client"].post("/api/v1/mock/events/", payload, format="json").status_code == 400


def test_ingest_service_checks_owner_even_without_view(data):
    with pytest.raises(SourceConnection.DoesNotExist):
        ingest_event(make_envelope(data["alice_connection"]), user_id=data["bob"].id)
    assert not RawItem.objects.filter(event_id="evt-fixed").exists()


@pytest.mark.parametrize("runner", [process_raw_item, process_raw_item_task.run])
def test_background_processing_rejects_foreign_raw_item(data, runner):
    with pytest.raises(RawItem.DoesNotExist):
        runner(data["raw"].id, user_id=data["bob"].id)
    data["raw"].refresh_from_db()
    assert data["raw"].processing_status == "received"


def test_inactive_owner_cannot_run_queued_work(data):
    data["alice"].is_active = False
    data["alice"].save(update_fields=["is_active"])
    with pytest.raises(RawItem.DoesNotExist):
        process_raw_item_task.run(data["raw"].id, data["alice"].id)


def test_corrupt_cross_owner_relationships_are_not_exposed_or_modified(data):
    task = data["bob_task"]
    TaskEvidence.objects.create(task=task, raw_item=data["raw"], excerpt="Alice private evidence", source_label="Gmail")
    TimeBlock.objects.create(user=data["bob"], task=data["task"], starts_at=INSTANT, ends_at=INSTANT + timedelta(hours=1))
    match = DuplicateCandidate.objects.create(user=data["bob"], task=task, candidate_task=data["task"], score=0.9)
    payload = data["client"].get(f"/api/v1/tasks/{task.id}/").json()
    assert payload["evidence"] == []
    assert payload["source"] is None
    assert payload["duplicate_candidates"] == []
    assert data["client"].patch(f"/api/v1/tasks/{task.id}/", {"title": "Forbidden"}, format="json").status_code == 403
    assert data["client"].post(f"/api/v1/duplicate-candidates/{match.id}/resolve/", {"action": "merge"}, format="json").status_code == 404
    with pytest.raises(PermissionDenied):
        resolve_duplicate(match, "merge", user_id=data["bob"].id)
    data["client"].get("/api/v1/preferences/protected-time/")
    data["task"].refresh_from_db()
    assert data["task"].status == "todo"


def test_processor_rejects_foreign_evidence(data):
    TaskEvidence.objects.create(task=data["bob_task"], raw_item=data["raw"], excerpt="bad relation", source_label="Gmail")
    with pytest.raises(PermissionDenied):
        process_raw_item(data["raw"].id, user_id=data["alice"].id)


def start_oauth(client, connection, settings):
    from cryptography.fernet import Fernet
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.SOURCE_OAUTH_REDIRECT_URI = "https://testserver/api/v1/oauth/gmail/callback/"
    settings.GOOGLE_OAUTH_CLIENT_ID = "test-client"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "test-placeholder"
    response = client.post(f"/api/v1/connections/{connection.id}/oauth/start/", {}, format="json")
    assert response.status_code == 200
    return parse_qs(urlparse(response.json()["authorization_url"]).query)["state"][0]


def test_oauth_callback_rejects_another_user_and_another_session(data, settings, monkeypatch):
    from apps.integrations.providers.google.gmail import GmailClient, GMAIL_SCOPE
    monkeypatch.setattr(GmailClient, "exchange", lambda self, **kwargs: {"access_token": "test-access", "refresh_token": "test-refresh", "expires_in": 3600, "scope": GMAIL_SCOPE})
    monkeypatch.setattr(GmailClient, "identity", lambda self, token: {"sub": "test-stable-id", "email": "test@example.invalid", "email_verified": True})
    monkeypatch.setattr(GmailClient, "get", lambda self, path, token, **kwargs: {"historyId": "100"})
    owner = APIClient()
    owner.force_authenticate(data["alice"])
    state = start_oauth(owner, data["alice_connection"], settings)
    payload = {"code": "test-code", "state": state, "format": "json"}
    assert data["client"].get("/api/v1/oauth/gmail/callback/", payload).status_code == 400
    another_session = APIClient()
    another_session.force_authenticate(data["alice"])
    assert another_session.get("/api/v1/oauth/gmail/callback/", payload).status_code == 400
    data["alice_connection"].refresh_from_db()
    assert not data["alice_connection"].config.get("oauth_authorized")
    assert owner.get("/api/v1/oauth/gmail/callback/", payload).status_code == 200
    assert owner.get("/api/v1/oauth/gmail/callback/", payload).status_code == 400
