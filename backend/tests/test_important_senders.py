from datetime import datetime, timedelta, timezone

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.accounts.models import ImportantSender
from apps.inbox.models import RawItem
from apps.integrations.models import SourceConnection
from apps.work.models import Task, TaskEvidence
from apps.work.serializers import TaskSerializer
from apps.work.services.important import important_sender_patterns, match_important_sender, task_sender_values

INSTANT = datetime(2026, 10, 4, 2, tzinfo=timezone.utc)


def make_sender_task(user, name, email, title="Report", status="todo"):
    source = SourceConnection.objects.create(
        user=user, provider="gmail", identity_kind="provider", account_namespace="google",
        provider_account_id=f"account-{user.id}-{title}", display_name=email,
    )
    raw = RawItem.objects.create(
        connection=source, event_id=f"evt-{user.id}-{title}", external_id=f"ext-{user.id}-{title}",
        event_type="email", subject=title, text="Please prepare the report.", author={"name": name, "email": email},
        occurred_at=INSTANT, content_hash=f"hash-{user.id}-{title}",
    )
    task = Task.objects.create(user=user, title=title, status=status)
    TaskEvidence.objects.create(task=task, raw_item=raw, excerpt="Please prepare the report.", source_label="Gmail")
    return task


def test_important_sender_crud_is_isolated_between_users(db, django_user_model):
    alice = django_user_model.objects.create_user("alice")
    bob = django_user_model.objects.create_user("bob")
    alice_client = APIClient(); alice_client.force_authenticate(alice)
    bob_client = APIClient(); bob_client.force_authenticate(bob)

    created = alice_client.post("/api/v1/preferences/important-senders/", {"pattern": " lisa ", "label": " Boss "}, format="json")
    assert created.status_code == 201
    assert created.json()["pattern"] == "lisa" and created.json()["label"] == "Boss"
    sender_id = created.json()["id"]

    assert bob_client.get("/api/v1/preferences/important-senders/").json() == []
    assert [s["pattern"] for s in alice_client.get("/api/v1/preferences/important-senders/").json()] == ["lisa"]

    # The unique constraint is case-insensitive.
    assert alice_client.post("/api/v1/preferences/important-senders/", {"pattern": "LISA"}, format="json").status_code == 400

    assert bob_client.delete(f"/api/v1/preferences/important-senders/{sender_id}/").status_code == 404
    assert alice_client.delete(f"/api/v1/preferences/important-senders/{sender_id}/").status_code == 204
    assert ImportantSender.objects.count() == 0


@pytest.mark.parametrize("pattern", ["", "   ", "x" * 121, "a\x00b", "line\nbreak"])
def test_important_sender_pattern_validation(api_client, pattern):
    response = api_client.post("/api/v1/preferences/important-senders/", {"pattern": pattern}, format="json")
    assert response.status_code == 400


def test_important_sender_limit_is_fifty(api_client):
    for i in range(50):
        assert api_client.post("/api/v1/preferences/important-senders/", {"pattern": f"p{i}"}, format="json").status_code == 201
    response = api_client.post("/api/v1/preferences/important-senders/", {"pattern": "one-more"}, format="json")
    assert response.status_code == 400
    assert ImportantSender.objects.count() == 50


def test_matching_is_case_insensitive_substring_of_name_or_email():
    patterns = [("lisa", "Boss"), ("@contoso.com", "Client"), ("老板", "组长")]
    assert match_important_sender(["Lisa Chen", "lisa@example.test"], patterns) == {"label": "Boss", "pattern": "lisa"}
    assert match_important_sender(["a@Contoso.com"], patterns) == {"label": "Client", "pattern": "@contoso.com"}
    assert match_important_sender(["老板 张"], patterns) == {"label": "组长", "pattern": "老板"}
    assert match_important_sender(["Nobody"], patterns) is None


def test_task_serializer_reports_important_sender(demo_user, api_client):
    ImportantSender.objects.create(user=demo_user, pattern="lisa", label="Boss")
    task = make_sender_task(demo_user, "Lisa Chen", "lisa@example.test")
    payload = api_client.get(f"/api/v1/tasks/{task.id}/").json()
    assert payload["important_sender"] == {"label": "Boss", "pattern": "lisa"}


def test_important_sender_patterns_are_one_query(demo_user, django_assert_num_queries):
    for i in range(3):
        ImportantSender.objects.create(user=demo_user, pattern=f"p{i}")
    with django_assert_num_queries(1):
        patterns = important_sender_patterns(demo_user.id)
    assert len(patterns) == 3


def test_reminder_list_filters_seen_completed_and_dismissed(demo_user, api_client):
    ImportantSender.objects.create(user=demo_user, pattern="lisa", label="Boss")
    first = make_sender_task(demo_user, "Lisa Chen", "lisa@example.test", "First")
    second = make_sender_task(demo_user, "Lisa Chen", "lisa@example.test", "Second")
    make_sender_task(demo_user, "Lisa Chen", "lisa@example.test", "Done", status="completed")
    make_sender_task(demo_user, "Lisa Chen", "lisa@example.test", "Gone", status="dismissed")
    Task.objects.filter(pk=first.pk).update(created_at=INSTANT - timedelta(days=1))
    Task.objects.filter(pk=second.pk).update(created_at=INSTANT)

    payload = api_client.get("/api/v1/tasks/important-reminders/").json()
    assert [item["id"] for item in payload] == [second.id, first.id]
    assert all(item["important_sender"] == {"label": "Boss", "pattern": "lisa"} for item in payload)


def test_seen_hides_the_reminder_without_changing_the_task(demo_user, api_client):
    ImportantSender.objects.create(user=demo_user, pattern="lisa", label="Boss")
    task = make_sender_task(demo_user, "Lisa Chen", "lisa@example.test", "Report")
    assert [item["id"] for item in api_client.get("/api/v1/tasks/important-reminders/").json()] == [task.id]

    response = api_client.patch(f"/api/v1/tasks/{task.id}/", {"important_reminder_seen": True}, format="json")
    assert response.status_code == 200
    assert response.json()["important_reminder_seen_at"] is not None
    assert api_client.get("/api/v1/tasks/important-reminders/").json() == []
    task.refresh_from_db()
    assert task.status == "todo" and task.title == "Report"


def test_reminders_require_auth_and_are_user_scoped(demo_user, api_client, django_user_model):
    other = django_user_model.objects.create_user("other")
    ImportantSender.objects.create(user=other, pattern="lisa", label="Boss")
    make_sender_task(other, "Lisa Chen", "lisa@example.test", "Other task")
    assert APIClient().get("/api/v1/tasks/important-reminders/").status_code == 401
    assert api_client.get("/api/v1/tasks/important-reminders/").json() == []


def test_task_sender_values_reads_name_and_email_without_other_queries(demo_user, django_assert_num_queries):
    task = make_sender_task(demo_user, "Lisa Chen", "lisa@example.test")
    task = Task.objects.prefetch_related("evidence__raw_item__connection").get(pk=task.pk)
    with django_assert_num_queries(0):
        senders = task_sender_values(task)
    assert set(senders) == {"Lisa Chen", "lisa@example.test"}


def test_serializer_queries_patterns_once_per_batch(demo_user, monkeypatch):
    for i in range(3):
        make_sender_task(demo_user, "Lisa Chen", "lisa@example.test", f"Task {i}")
    tasks = list(Task.objects.filter(user=demo_user).prefetch_related("evidence__raw_item__connection", "time_blocks"))

    from apps.work import serializers as work_serializers

    calls = []
    monkeypatch.setattr(work_serializers, "important_sender_patterns", lambda user_id: calls.append(user_id) or [("lisa", "Boss")])
    payload = TaskSerializer(tasks, many=True).data
    assert len(calls) == 1
    assert all(item["important_sender"] == {"label": "Boss", "pattern": "lisa"} for item in payload)
