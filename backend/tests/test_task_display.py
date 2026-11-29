from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model

from apps.inbox.models import RawItem
from apps.integrations.models import SourceConnection
from apps.work.models import Task, TaskEvidence, TimeBlock
from apps.work.serializers import TaskEvidenceSerializer, TaskSerializer


def connection(user, email="work@example.test", account_id="account-1"):
    return SourceConnection.objects.create(user=user, provider="gmail", identity_kind="provider", account_namespace="google", provider_account_id=account_id, display_name=email)


def attach(task, source, author=None, permalink="https://mail.google.com/mail/u/0/?authuser=wrong@example.test#all/message"):
    raw = RawItem.objects.create(connection=source, event_id=f"mail-{task.id}", external_id="message", event_type="email", subject="Invitation", text="Please attend", author=author or {}, occurred_at=datetime(2026, 10, 5, tzinfo=timezone.utc), content_hash="x", permalink=permalink)
    return TaskEvidence.objects.create(task=task, raw_item=raw, source_label="Gmail", excerpt="Please attend")


def test_task_and_calendar_expose_owned_provenance_and_review_metadata(demo_user, api_client):
    source = connection(demo_user)
    task = Task.objects.create(user=demo_user, title="Meeting", status="needs_review", review_reasons=["possible_duplicate"], time_interpretation={"source_timezone": "Europe/London", "timezone_basis": "explicit"})
    attach(task, source, {"name": "Alex", "email": "alex@example.test"})
    start = datetime(2026, 10, 8, 3, tzinfo=timezone.utc)
    TimeBlock.objects.create(user=demo_user, task=task, starts_at=start, ends_at=start + timedelta(hours=1))
    payload = api_client.get(f"/api/v1/tasks/{task.id}/").json()
    evidence = payload["evidence"][0]
    assert evidence["sender"] == {"name": "Alex", "email": "alex@example.test", "is_self": False}
    assert evidence["account"] == {"id": source.id, "label": "work@example.test", "email": "work@example.test"}
    url = urlsplit(evidence["permalink"])
    assert url.path == "/mail/" and parse_qs(url.query)["authuser"] == ["work@example.test"]
    assert url.fragment == "all/message"
    block = api_client.get("/api/v1/calendar/?start=2026-10-08T00:00:00Z&end=2026-10-09T00:00:00Z").json()["time_blocks"][0]
    assert block["task_evidence"] == payload["evidence"]
    assert block["task_review_reasons"] == ["possible_duplicate"]
    assert block["task_time_interpretation"] == payload["time_interpretation"]
    assert "raw_payload" not in evidence


def test_sender_self_matches_own_connected_accounts_not_another_users(demo_user):
    source = connection(demo_user)
    connection(demo_user, "personal@example.test", "account-2")
    other = get_user_model().objects.create_user(username="other")
    connection(other, "other@example.test")
    task = Task.objects.create(user=demo_user, title="Self")
    evidence = attach(task, source, {"email": "PERSONAL@example.test"})
    assert TaskEvidenceSerializer(evidence).data["sender"]["is_self"] is True
    evidence.raw_item.author = {"email": "other@example.test"}
    evidence.raw_item.save()
    assert TaskEvidenceSerializer(evidence).data["sender"]["is_self"] is False


def test_cross_user_evidence_is_not_exposed_in_display_metadata(demo_user):
    other = get_user_model().objects.create_user(username="other")
    task = Task.objects.create(user=demo_user, title="Owned task")
    attach(task, connection(other), {"name": "Private", "email": "private@example.test"})
    assert TaskSerializer(task).data["evidence"] == []
    assert TaskSerializer(task).data["source"] is None


def test_unknown_mailbox_and_unsafe_links_use_evidence_fallback(demo_user):
    source = connection(demo_user, "Not an email")
    task = Task.objects.create(user=demo_user, title="Unknown source")
    evidence = attach(task, source)
    assert TaskEvidenceSerializer(evidence).data["account"]["email"] == ""
    assert TaskEvidenceSerializer(evidence).data["permalink"] == ""
    evidence.raw_item.permalink = "javascript:alert(1)"
    assert TaskEvidenceSerializer(evidence).data["permalink"] == ""


def test_sender_queries_are_shared_within_serializer_batch(demo_user, django_assert_num_queries):
    source = connection(demo_user)
    for i in range(3):
        attach(Task.objects.create(user=demo_user, title=f"Meeting {i}"), source, {"email": "work@example.test"})
    evidence = list(TaskEvidence.objects.select_related("raw_item__connection"))
    with django_assert_num_queries(1):
        payload = TaskEvidenceSerializer(evidence, many=True).data
    assert all(item["sender"]["is_self"] for item in payload)
