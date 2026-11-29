from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai.models import AIRun, AIRunStatus
from apps.ai.providers.deepseek_text import DeepSeekError
from apps.inbox.models import ProcessingStatus, RawItem
from apps.inbox.services.ingest import ingest_event
from apps.inbox.services.recovery import recover_pending_imports
from apps.inbox.services.status import import_summary
from apps.work.models import Task
from apps.work.services.processing import AUTO_RETRY_DELAYS, GENERIC_FAILURE, process_raw_item
from tests.test_ingest_processing import make_envelope

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def raw(demo_connections):
    connection = demo_connections[0]
    item, _ = ingest_event(make_envelope(connection), user_id=connection.user_id, enqueue=False)
    return item


def fail_with(raw, exc):
    with patch("apps.work.services.processing.ModelRouter.extract", side_effect=exc):
        with pytest.raises(type(exc)):
            process_raw_item(raw.pk, user_id=raw.connection.user_id)
    raw.refresh_from_db()


def test_engine_failure_shows_its_cause_and_retries_automatically(raw, settings):
    settings.AI_TEXT_PROVIDER = "deepseek"
    before = timezone.now()
    fail_with(raw, DeepSeekError("DeepSeek account balance is insufficient."))
    assert raw.processing_status == ProcessingStatus.FAILED and raw.error_stage == "extraction"
    assert raw.processing_error.startswith("DeepSeek account balance is insufficient.")
    assert "retry automatically" in raw.processing_error
    assert raw.queue_pending and before + AUTO_RETRY_DELAYS[0] <= raw.next_dispatch_at <= timezone.now() + AUTO_RETRY_DELAYS[0]
    assert import_summary(raw)["next_retry_at"] == raw.next_dispatch_at
    run = AIRun.objects.get(raw_item=raw)
    assert (run.status, run.provider) == (AIRunStatus.FAILED, "deepseek")

    assert recover_pending_imports() == 0  # not due yet
    settings.AI_TEXT_PROVIDER = "mock"  # the engine is back
    RawItem.objects.filter(pk=raw.pk).update(next_dispatch_at=timezone.now() - timedelta(seconds=1))
    assert recover_pending_imports() == 1
    raw.refresh_from_db()
    assert raw.processing_status == ProcessingStatus.PROCESSED and not raw.queue_pending and raw.processing_error == ""
    assert Task.objects.filter(evidence__raw_item=raw).count() == 1


def test_network_errors_also_retry(raw):
    fail_with(raw, ConnectionError("reset by peer"))
    assert raw.queue_pending and raw.next_dispatch_at
    assert "could not be reached" in raw.processing_error and "reset by peer" not in raw.processing_error


def test_automatic_retries_stop_after_the_last_delay(raw):
    RawItem.objects.filter(pk=raw.pk).update(dispatch_attempts=len(AUTO_RETRY_DELAYS) + 1)
    fail_with(raw, DeepSeekError("DeepSeek was unavailable or returned no usable json after 3 attempts."))
    assert not raw.queue_pending and raw.next_dispatch_at is None
    assert raw.processing_error.endswith("retry processing.")
    assert import_summary(raw)["can_retry"]


def test_content_errors_are_not_retried_and_stay_generic(raw):
    fail_with(raw, ValueError("Invalid calendar properties."))
    assert not raw.queue_pending and raw.next_dispatch_at is None
    assert raw.processing_error == GENERIC_FAILURE


def test_engine_panel_reports_the_last_failure(raw, settings):
    settings.AI_TEXT_PROVIDER = "deepseek"
    settings.DEEPSEEK_API_KEY = "test-only-key"
    fail_with(raw, DeepSeekError("DeepSeek rejected the API key."))
    client = APIClient()
    client.force_authenticate(raw.connection.user)
    usage = client.get("/api/v1/ai/status/").json()["usage"]
    assert usage["failed"] == 1
    assert usage["last_failure"]["message"].startswith("DeepSeek rejected the API key.")
    assert "test-only-key" not in str(usage)


def test_qwen_outage_uses_existing_bounded_retry_and_preserves_source(raw, settings):
    from apps.ai.providers.qwen_text import QwenUnavailableError
    settings.AI_TEXT_PROVIDER = "qwen35"
    settings.AI_QWEN_BACKEND = "llamacpp"
    original = raw.text
    fail_with(raw, QwenUnavailableError("The local Qwen service could not be reached."))
    assert raw.queue_pending and raw.next_dispatch_at
    assert "Qwen" in raw.processing_error and "retry automatically" in raw.processing_error
    assert raw.text == original and Task.objects.filter(evidence__raw_item=raw).count() == 0
    settings.AI_TEXT_PROVIDER = "mock"
    RawItem.objects.filter(pk=raw.pk).update(next_dispatch_at=timezone.now() - timedelta(seconds=1))
    assert recover_pending_imports() == 1
    raw.refresh_from_db()
    assert raw.processing_status == ProcessingStatus.PROCESSED
    assert Task.objects.filter(evidence__raw_item=raw).count() == 1
    assert AIRun.objects.filter(raw_item=raw).count() == 2


def test_invalid_qwen_output_fails_atomically_without_automatic_retry(raw, settings, monkeypatch):
    from apps.ai.providers import qwen_text
    settings.AI_TEXT_PROVIDER = "qwen35"
    settings.AI_QWEN_BACKEND = "llamacpp"
    monkeypatch.setattr(qwen_text, "_generate", lambda *_: '{"tasks":[{"title":"Budget follow-up","evidence":"Please prepare the budget follow-up by 2026-09-01T10:00:00+00:00."},{"title":"Invalid","evidence":"Not in source"}]}')
    with pytest.raises(qwen_text.QwenOutputError):
        process_raw_item(raw.pk, user_id=raw.connection.user_id)
    raw.refresh_from_db()
    assert raw.processing_status == ProcessingStatus.FAILED
    assert not raw.queue_pending and raw.next_dispatch_at is None
    assert Task.objects.filter(evidence__raw_item=raw).count() == 0
    assert import_summary(raw)["can_retry"]


def test_invalid_qwen_configuration_still_records_the_failed_attempt(raw, settings):
    settings.AI_TEXT_PROVIDER = "qwen35"
    settings.AI_QWEN_BACKEND = "unsupported"
    fail_with(raw, RuntimeError("Invalid Qwen configuration"))
    assert raw.processing_status == ProcessingStatus.FAILED
    assert AIRun.objects.get(raw_item=raw).status == AIRunStatus.FAILED
