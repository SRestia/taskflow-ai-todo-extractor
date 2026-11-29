from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

import pytest

from apps.accounts.models import UserTimePreference
from apps.ai.importance import explicit_importance
from apps.ai.providers.mock_text import MockTextExtractor
from apps.ai.providers.gliner_text import GlinerTextExtractor
from apps.ai.schemas import ContentBundle
from apps.work.models import Task, TimeBlock
from apps.work.serializers import DuplicateTaskSummarySerializer, TaskSerializer, TimeBlockSerializer
from apps.work.services.priority import effective_priority

pytestmark = pytest.mark.django_db
NOW = datetime(2026, 10, 6, 0, 0, tzinfo=dt_timezone.utc)


@pytest.mark.parametrize("hours, expected", [(None, "normal"), (73, "normal"), (72.0001, "normal"), (72, "high"), (24.0001, "high"), (24, "urgent"), (0, "urgent"), (-2, "urgent")])
def test_exact_deadline_boundaries(demo_user, hours, expected):
    task = Task.objects.create(user=demo_user, title="Boundary", due_at=NOW + timedelta(hours=hours) if hours is not None else None)
    assert effective_priority(task, now=NOW) == expected


@pytest.mark.parametrize("importance,stored,hours,expected", [("urgent", "normal", 100, "urgent"), ("low", "normal", -2, "normal"), ("low", "urgent", 1, "urgent"), ("", "normal", 1, "urgent"), ("", "high", 100, "normal"), ("", "urgent", None, "urgent")])
def test_explicit_importance_and_legacy_signals(demo_user, importance, stored, hours, expected):
    task = Task.objects.create(user=demo_user, title="Importance", ai_importance=importance, priority=stored,
                               due_at=NOW + timedelta(hours=hours) if hours is not None else None)
    assert effective_priority(task, now=NOW) == expected
    task.refresh_from_db()
    assert task.priority == stored  # A read never upgrades the stored signal.


def test_time_progression_does_not_require_writes(demo_user):
    task = Task.objects.create(user=demo_user, title="Evolving", due_at=NOW + timedelta(hours=80))
    assert effective_priority(task, now=NOW) == "normal"
    assert effective_priority(task, now=NOW + timedelta(hours=8)) == "high"
    assert effective_priority(task, now=NOW + timedelta(hours=56)) == "urgent"
    task.refresh_from_db()
    assert task.priority == "normal"


@pytest.mark.parametrize("status", ["completed", "dismissed"])
def test_closed_tasks_freeze_at_completion_or_last_update(demo_user, status):
    task = Task.objects.create(user=demo_user, title="Closed", status=status, due_at=NOW + timedelta(hours=50),
                               completed_at=NOW if status == "completed" else None)
    Task.objects.filter(pk=task.pk).update(updated_at=NOW)
    task.refresh_from_db()
    assert effective_priority(task, now=NOW + timedelta(days=30)) == "high"


@pytest.mark.parametrize("zone,due,instant,expected", [
    ("Australia/Sydney", date(2026, 10, 4), datetime(2026, 10, 3, 13, tzinfo=dt_timezone.utc), "urgent"),
    ("Australia/Sydney", date(2026, 4, 5), datetime(2026, 4, 4, 13, tzinfo=dt_timezone.utc), "high"),
    ("America/New_York", date(2026, 10, 6), datetime(2026, 10, 6, 0, tzinfo=dt_timezone.utc), "high"),
    ("Asia/Shanghai", date(2026, 10, 6), NOW, "urgent"),
])
def test_date_only_uses_user_day_end_and_real_dst_hours(demo_user, zone, due, instant, expected):
    UserTimePreference.objects.update_or_create(user=demo_user, defaults={"timezone": zone})
    task = Task.objects.create(user=demo_user, title="Date only", due_date=due)
    assert effective_priority(task, now=instant) == expected


def test_schedule_start_fallback_and_deadline_precedence(demo_user):
    task = Task.objects.create(user=demo_user, title="Scheduled")
    TimeBlock.objects.create(user=demo_user, task=task, starts_at=NOW + timedelta(hours=2), ends_at=NOW + timedelta(hours=3))
    assert effective_priority(task, now=NOW) == "urgent"
    task.due_at = NOW + timedelta(hours=80)
    assert effective_priority(task, now=NOW) == "normal"


def test_task_duplicate_calendar_and_priority_filter_agree(demo_user, api_client):
    scheduled = Task.objects.create(user=demo_user, title="Scheduled", priority="normal")
    block = TimeBlock.objects.create(user=demo_user, task=scheduled, starts_at=NOW + timedelta(hours=2), ends_at=NOW + timedelta(hours=3))
    high = Task.objects.create(user=demo_user, title="High", due_at=NOW + timedelta(hours=48))
    low = Task.objects.create(user=demo_user, title="Low importance", ai_importance="low", due_at=NOW + timedelta(hours=1))
    with patch("django.utils.timezone.now", return_value=NOW):
        assert TaskSerializer(scheduled).data["priority"] == DuplicateTaskSummarySerializer(scheduled).data["priority"] == TimeBlockSerializer(block).data["priority"] == "urgent"
        for priority, expected in [("urgent", [scheduled.pk]), ("high", [high.pk]), ("normal", [low.pk])]:
            data = api_client.get(f"/api/v1/tasks/?priority={priority}").json()
            assert [item["id"] for item in data] == expected
            assert all(item["priority"] == priority for item in data)
        calendar = api_client.get("/api/v1/calendar/", {"start": NOW.isoformat(), "end": (NOW + timedelta(days=5)).isoformat()}).json()
        assert calendar["time_blocks"][0]["priority"] == "urgent"
        assert {item["id"]: item["priority"] for item in calendar["due_tasks"]} == {high.pk: "high", low.pk: "normal"}


def test_title_edit_does_not_persist_derived_urgent(demo_user, api_client):
    task = Task.objects.create(user=demo_user, title="Edit", due_at=NOW + timedelta(hours=1))
    with patch("django.utils.timezone.now", return_value=NOW):
        assert api_client.get(f"/api/v1/tasks/{task.pk}/").json()["priority"] == "urgent"
        response = api_client.patch(f"/api/v1/tasks/{task.pk}/", {"title": "Edited", "due_at": (NOW + timedelta(days=6)).isoformat()}, format="json")
    assert response.status_code == 200
    assert response.json()["priority"] == "normal"
    task.refresh_from_db()
    assert task.priority == "normal" and task.ai_importance == ""


@pytest.mark.parametrize("text, expected", [("Please review: low priority.", "low"), ("Please review, 不重要。", "low"), ("Please review, not urgent.", "low"), ("Please review urgently; urgent and low priority.", "urgent"), ("Please review.", "")])
def test_mock_extraction_distinguishes_low_from_default_normal(text, expected):
    result = MockTextExtractor().extract(ContentBundle(subject="", text=text, attachments=[], source_label="Test"))
    assert result.tasks[0].ai_importance == expected
    assert explicit_importance(text) == expected


def test_gliner_low_signal_is_not_lost(settings, monkeypatch):
    text = "Review the archive, low priority."
    monkeypatch.setattr("apps.ai.providers.gliner_text._predict_entities", lambda *args: [
        {"text": "Review the archive", "label": "task", "start": 0, "end": 18, "score": 0.9},
        {"text": "low priority", "label": "priority", "start": 20, "end": 32, "score": 0.9},
    ])
    result = GlinerTextExtractor().extract(ContentBundle(subject="", text=text, attachments=[], source_label="Test"))
    assert result.tasks[0].ai_importance == "low"
    assert result.tasks[0].priority == "normal"


@pytest.mark.parametrize("phrase,label", [("not urgent", "urgent"), ("nonurgent", "urgent"), ("noncritical", "critical"), ("不紧急", "紧急")])
def test_gliner_priority_entity_cannot_override_context_negation(phrase, label, settings, monkeypatch):
    text = f"Please review the archive, {phrase}."
    start = text.index(label)
    monkeypatch.setattr("apps.ai.providers.gliner_text._predict_entities", lambda *args: [
        {"text": "review the archive", "label": "task", "start": 7, "end": 25, "score": 0.9},
        {"text": label, "label": "priority", "start": start, "end": start + len(label), "score": 0.9},
    ])
    result = GlinerTextExtractor().extract(ContentBundle(subject="", text=text, attachments=[], source_label="Test"))
    assert result.tasks[0].ai_importance == "low"
    assert result.tasks[0].priority == "normal"
    mock = MockTextExtractor().extract(ContentBundle(subject="", text=text, attachments=[], source_label="Test"))
    assert mock.tasks[0].priority == "normal"


@pytest.mark.parametrize("signal", ["not urgent", "不紧急", "low priority"])
def test_negated_urgency_survives_ingestion_and_storage(signal, demo_connections, settings):
    from apps.inbox.schemas import EventEnvelope
    from apps.inbox.services.ingest import ingest_event
    settings.AI_TEXT_PROVIDER = "mock"
    settings.CELERY_TASK_ALWAYS_EAGER = True
    source = next(item for item in demo_connections if item.provider == "gmail")
    envelope = EventEnvelope(event_id="negated-urgency", provider="gmail", connection_id=source.id, event_type="email", external_id="negated",
        conversation_id="", occurred_at=NOW, author={"name": "QA"}, recipients=[], subject="Review task",
        text=f"Please review the report, {signal}, by 2026-10-06T01:00:00Z.")
    item, created = ingest_event(envelope, user_id=source.user_id)
    assert created and item.processing_status == "processed"
    task = Task.objects.get(evidence__raw_item=item)
    assert task.ai_importance == "low" and task.priority == "normal"
    assert effective_priority(task, now=NOW + timedelta(days=10)) == "normal"


@pytest.mark.parametrize("text", [
    "Please review the report, not urgently needed.",
    "Please review the report; it isn't urgent.",
    "Please review the report, not very urgent.",
    "Please review the report, no longer urgent.",
    "请审核报告，不太紧急。",
    "请审核报告，不是很紧急。",
])
def test_broader_negated_urgency_is_never_urgent(text):
    assert explicit_importance(text) == "low"
    assert MockTextExtractor().extract(ContentBundle(subject="", text=text, attachments=[], source_label="Test")).tasks[0].priority == "normal"


@pytest.mark.parametrize("text", ["Please reply whenever you can.", "Please review the critical path analysis."])
def test_incidental_words_do_not_pin_importance(text):
    assert explicit_importance(text) == ""
