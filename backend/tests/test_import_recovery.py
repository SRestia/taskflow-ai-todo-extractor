from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.db import transaction
from rest_framework.test import APIClient

from apps.ai.models import AIRun, AIRunStatus
from apps.audit.models import AuditEvent
from apps.inbox.models import ProcessingStatus, RawItem
from apps.inbox.services.ingest import ingest_event
from apps.inbox.services.recovery import recover_pending_imports, retry_import
from apps.work.models import Task, TaskEvidence
from apps.work.services.processing import process_raw_item
from tests.test_ingest_processing import make_envelope, make_multi_task_envelope

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def raw(demo_connections):
    connection = demo_connections[0]
    item, _ = ingest_event(make_envelope(connection), user_id=connection.user_id, enqueue=False)
    return item


def test_processing_is_visible_and_failure_survives_rollback(raw):
    def fail(bundle):
        current = RawItem.objects.get(pk=raw.pk)
        assert current.processing_status == ProcessingStatus.PROCESSING
        assert current.processing_started_at is not None
        assert AIRun.objects.get(raw_item=raw).status == AIRunStatus.STARTED
        raise RuntimeError("secret input must not appear in public error")

    with patch("apps.work.services.processing.ModelRouter.extract", side_effect=fail):
        with pytest.raises(RuntimeError):
            process_raw_item(raw.pk, user_id=raw.connection.user_id)
    raw.refresh_from_db()
    assert raw.processing_status == ProcessingStatus.FAILED
    assert raw.error_stage == "extraction"
    assert raw.text
    assert "secret" not in raw.processing_error
    assert AIRun.objects.get(raw_item=raw).status == AIRunStatus.FAILED
    assert Task.objects.count() == 0


def test_partial_task_writes_roll_back_but_failure_record_stays(demo_connections):
    connection = demo_connections[0]
    raw, _ = ingest_event(make_multi_task_envelope(connection), user_id=connection.user_id, enqueue=False)
    original = TaskEvidence.objects.create
    calls = []
    def fail_second(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise RuntimeError("evidence write failed")
        return original(**kwargs)
    with patch.object(TaskEvidence.objects, "create", side_effect=fail_second):
        with pytest.raises(RuntimeError):
            process_raw_item(raw.pk, user_id=connection.user_id)
    assert Task.objects.count() == TaskEvidence.objects.count() == 0
    assert AIRun.objects.get(raw_item=raw).status == "failed"
    raw.refresh_from_db()
    assert raw.processing_status == "failed"


def test_late_duplicate_message_does_not_rerun_failed_extraction(raw):
    with patch("apps.work.services.processing.ModelRouter.extract", side_effect=RuntimeError("failure")):
        with pytest.raises(RuntimeError):
            process_raw_item(raw.pk, user_id=raw.connection.user_id)
    with patch("apps.work.services.processing.ModelRouter.extract") as extract:
        assert process_raw_item(raw.pk, user_id=raw.connection.user_id) == []
    extract.assert_not_called()
    assert AIRun.objects.filter(raw_item=raw).count() == 1


def test_failed_extraction_can_retry_same_source_once(raw):
    with patch("apps.work.services.processing.ModelRouter.extract", side_effect=RuntimeError("failure")):
        with pytest.raises(RuntimeError):
            process_raw_item(raw.pk, user_id=raw.connection.user_id)
    retried = retry_import(raw.pk, user_id=raw.connection.user_id)
    assert retried.processing_status == "processed"
    assert AIRun.objects.filter(raw_item=raw).count() == 2
    assert RawItem.objects.count() == Task.objects.count() == 1
    process_raw_item(raw.pk, user_id=raw.connection.user_id)
    assert Task.objects.count() == 1
    assert AIRun.objects.filter(raw_item=raw).count() == 2


def test_queue_failure_saves_source_and_recovers(demo_connections):
    connection = demo_connections[0]
    with patch("apps.inbox.tasks.process_raw_item_task.delay", side_effect=ConnectionError("broker offline")):
        raw, created = ingest_event(make_envelope(connection), user_id=connection.user_id)
    assert created
    assert raw.processing_status == "failed"
    assert raw.error_stage == "queue"
    assert raw.queue_pending and raw.next_dispatch_at
    assert raw.dispatch_attempts == 1
    assert recover_pending_imports() == 0
    failures = AuditEvent.objects.filter(entity_id=str(raw.pk), action="import_queue_failed")
    assert failures.count() == 1
    assert failures.get().metadata["exception"] == "ConnectionError"
    RawItem.objects.filter(pk=raw.pk).update(next_dispatch_at=timezone.now() - timedelta(seconds=1))
    assert recover_pending_imports() == 1
    raw.refresh_from_db()
    assert raw.processing_status == "processed"
    assert raw.dispatch_attempts == 2
    assert AuditEvent.objects.filter(entity_id=str(raw.pk), action="import_queue_failed").count() == 1
    assert AuditEvent.objects.filter(entity_id=str(raw.pk), action="import_queue_sent").count() == 1
    assert not raw.queue_pending
    assert Task.objects.count() == 1
    assert recover_pending_imports() == 0


@pytest.mark.parametrize("status", ["queued", "processing"])
def test_stale_deliveries_recover_without_duplicate_tasks(raw, status):
    past = timezone.now() - timedelta(hours=1)
    RawItem.objects.filter(pk=raw.pk).update(processing_status=status, updated_at=past, processing_started_at=past)
    assert recover_pending_imports() == 1
    raw.refresh_from_db()
    assert raw.processing_status == "processed"
    assert Task.objects.count() == 1


def test_concurrent_delivery_does_not_extract_again(raw):
    RawItem.objects.filter(pk=raw.pk).update(processing_status="processing", processing_started_at=timezone.now(), processing_token=uuid4())
    with patch("apps.work.services.processing.ModelRouter.extract") as extract:
        assert process_raw_item(raw.pk, user_id=raw.connection.user_id) == []
        extract.assert_not_called()


def test_old_attempt_cannot_overwrite_newer_state(raw):
    from apps.ai.router import ModelRouter
    original = ModelRouter.extract
    token = uuid4()
    def supersede(router, bundle):
        RawItem.objects.filter(pk=raw.pk).update(processing_token=token, processing_status="processing")
        return original(router, bundle)
    with patch.object(ModelRouter, "extract", supersede):
        assert process_raw_item(raw.pk, user_id=raw.connection.user_id) == []
    raw.refresh_from_db()
    assert raw.processing_token == token
    assert raw.processing_status == "processing"
    assert Task.objects.count() == 0
    assert AIRun.objects.get(raw_item=raw).status == "failed"


def test_no_task_is_terminal_and_does_not_repeat_extraction(raw):
    from apps.ai.schemas import ExtractionResult
    with patch("apps.work.services.processing.ModelRouter.extract", return_value=(ExtractionResult(False, [], "No action"), "mock", "mock", "test")) as extract:
        process_raw_item(raw.pk, user_id=raw.connection.user_id)
        process_raw_item(raw.pk, user_id=raw.connection.user_id)
        assert extract.call_count == 1
    raw.refresh_from_db()
    assert raw.processing_status == "ignored"
    assert AIRun.objects.get(raw_item=raw).status == "succeeded"


def test_import_history_failure_details_and_retry_are_owner_scoped(raw, api_client):
    RawItem.objects.filter(pk=raw.pk).update(processing_status="failed", error_stage="extraction", processing_error="Task extraction failed.")
    AIRun.objects.create(raw_item=raw, provider="mock", model="test", route="mock", status="failed", error_message="Task extraction failed.")
    assert api_client.get("/api/v1/imports/").data[0]["raw_item_id"] == raw.pk
    detail = api_client.get(f"/api/v1/imports/{raw.pk}/").data
    assert detail["can_retry"] and detail["attempts"][0]["status"] == "failed"
    assert "structured_output" not in detail["attempts"][0]
    other = get_user_model().objects.create_user(username="other-recovery-owner")
    stranger = APIClient()
    stranger.force_authenticate(other)
    assert stranger.get("/api/v1/imports/").data == []
    assert stranger.get(f"/api/v1/imports/{raw.pk}/").status_code == 404
    assert stranger.post(f"/api/v1/imports/{raw.pk}/retry/").status_code == 404
    anonymous = APIClient()
    assert anonymous.get("/api/v1/imports/").status_code == 401
    assert anonymous.post(f"/api/v1/imports/{raw.pk}/retry/").status_code == 401
    assert api_client.post(f"/api/v1/imports/{raw.pk}/retry/").status_code == 200
    assert api_client.post(f"/api/v1/imports/{raw.pk}/retry/").status_code == 409


def test_busy_import_cannot_be_retried(raw, api_client):
    RawItem.objects.filter(pk=raw.pk).update(processing_status="processing", processing_started_at=timezone.now())
    assert api_client.post(f"/api/v1/imports/{raw.pk}/retry/").status_code == 409


def test_network_retry_is_idempotent_and_key_cannot_change_content(api_client):
    payload = {"source_type": "email", "content": "Please send the budget by 2026-10-09T14:00:00+11:00.", "request_id": str(uuid4())}
    first = api_client.post("/api/v1/import/text/", payload, format="json")
    second = api_client.post("/api/v1/import/text/", payload, format="json")
    assert first.status_code == 201 and second.status_code == 200
    assert first.data["raw_item_id"] == second.data["raw_item_id"]
    assert RawItem.objects.count() == Task.objects.count() == 1
    payload["content"] = "Different source"
    assert api_client.post("/api/v1/import/text/", payload, format="json").status_code == 409


def test_import_queue_error_is_queryable_not_http_500(api_client):
    with patch("apps.inbox.tasks.process_raw_item_task.delay", side_effect=ConnectionError("offline")):
        result = api_client.post("/api/v1/import/text/", {"content": "Please send the budget.", "source_type": "email"}, format="json")
    assert result.status_code == 201
    assert result.data["processing_status"] == "failed"
    assert result.data["error_stage"] == "queue" and result.data["can_retry"]
    assert api_client.get(f"/api/v1/imports/{result.data['raw_item_id']}/").data["processing_error"]


def test_deleted_tasks_do_not_appear_in_import_result(raw, api_client):
    task = process_raw_item(raw.pk, user_id=raw.connection.user_id)[0]
    task.status = "dismissed"
    task.save()
    result = api_client.get(f"/api/v1/imports/{raw.pk}/").data
    assert result["tasks"] == []
    assert result["processing_status"] == "processed"


def test_inactive_accounts_are_not_recovered(raw):
    RawItem.objects.filter(pk=raw.pk).update(queue_pending=True)
    owner = raw.connection.user
    owner.is_active = False
    owner.save()
    assert recover_pending_imports() == 0
    assert Task.objects.count() == 0


def test_queue_publish_waits_for_outer_transaction_commit(settings, demo_connections):
    settings.CELERY_TASK_ALWAYS_EAGER = False
    connection = demo_connections[0]
    with patch("apps.inbox.tasks.process_raw_item_task.delay") as delay:
        with transaction.atomic():
            raw, _ = ingest_event(make_envelope(connection), user_id=connection.user_id)
            delay.assert_not_called()
            assert raw.queue_pending
        delay.assert_called_once_with(raw.pk, connection.user_id)
    raw.refresh_from_db()
    assert raw.processing_status == "queued"
    assert not raw.queue_pending


def test_rollback_never_publishes_a_nonexistent_source(settings, demo_connections):
    settings.CELERY_TASK_ALWAYS_EAGER = False
    connection = demo_connections[0]
    with patch("apps.inbox.tasks.process_raw_item_task.delay") as delay:
        with pytest.raises(RuntimeError):
            with transaction.atomic():
                ingest_event(make_envelope(connection), user_id=connection.user_id)
                raise RuntimeError("rollback")
        delay.assert_not_called()
    assert RawItem.objects.count() == 0
