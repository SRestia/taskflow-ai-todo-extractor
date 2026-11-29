from django.utils import timezone

from apps.inbox.models import RawItem
from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.ingest import ingest_event
from apps.integrations.models import Provider
from apps.work.models import Task, TaskEvidence


def make_envelope(connection):
    return EventEnvelope(
        event_id="evt-fixed",
        provider=connection.provider,
        connection_id=connection.id,
        event_type="message",
        external_id="external-fixed",
        conversation_id="conversation-fixed",
        occurred_at=timezone.now(),
        author={"email": "lead@example.local"},
        recipients=[{"email": "demo@example.local"}],
        subject="Urgent budget follow-up due 2026-09-01T10:00:00+00:00",
        text="Please prepare the budget follow-up by 2026-09-01T10:00:00+00:00. This is urgent.",
        attachments=[],
        permalink="https://example.local/msg",
        raw_payload={"fixture": True},
    )


def make_multi_task_envelope(connection):
    return EventEnvelope(
        event_id="evt-multi",
        provider=connection.provider,
        connection_id=connection.id,
        event_type="message",
        external_id="external-multi",
        conversation_id="conversation-multi",
        occurred_at=timezone.now(),
        author={"email": "lead@example.local"},
        recipients=[{"email": "demo@example.local"}],
        subject="Meeting follow-ups",
        text=(
            "- Please prepare the budget summary by 2026-09-01T10:00:00+00:00.\n"
            "- Please send the launch notes by 2026-09-02T10:00:00+00:00."
        ),
        attachments=[],
        permalink="https://example.local/multi",
        raw_payload={"fixture": True},
    )


def test_ingest_is_idempotent_and_creates_one_task(settings, demo_connections):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    connection = next(item for item in demo_connections if item.provider == Provider.GMAIL)
    envelope = make_envelope(connection)

    first, first_created = ingest_event(envelope, user_id=connection.user_id)
    second, second_created = ingest_event(envelope, user_id=connection.user_id)

    assert first.id == second.id
    assert first_created is True
    assert second_created is False
    assert RawItem.objects.count() == 1
    assert Task.objects.count() == 1
    assert TaskEvidence.objects.get().raw_item_id == first.id


def test_same_content_with_different_event_ids_is_not_deduped(settings, demo_connections):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    connection = next(item for item in demo_connections if item.provider == Provider.GMAIL)
    first = make_envelope(connection)
    second = make_envelope(connection)
    second = EventEnvelope(
        **{
            **first.__dict__,
            "event_id": "evt-fixed-2",
            "external_id": "external-fixed-2",
            "occurred_at": timezone.now(),
        }
    )

    ingest_event(first, user_id=connection.user_id)
    ingest_event(second, user_id=connection.user_id)

    assert RawItem.objects.count() == 2
    assert Task.objects.count() == 2


def test_one_raw_item_can_create_multiple_tasks(settings, demo_connections):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    connection = next(item for item in demo_connections if item.provider == Provider.GMAIL)

    raw_item, created = ingest_event(make_multi_task_envelope(connection), user_id=connection.user_id)

    assert created is True
    assert RawItem.objects.count() == 1
    assert Task.objects.count() == 2
    assert raw_item.task_evidence.count() == 2


def test_mock_extractor_result_is_deterministic(settings, demo_connections):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    connection = next(item for item in demo_connections if item.provider == Provider.GMAIL)
    raw_item, _ = ingest_event(make_envelope(connection), user_id=connection.user_id)
    task = raw_item.task_evidence.get().task

    assert task.priority == "urgent"
    assert task.due_at.isoformat().startswith("2026-09-01T10:00:00")
    assert task.confidence > 0.8
