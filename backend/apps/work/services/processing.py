import time
from datetime import timedelta
from uuid import uuid4
from django.db import transaction
from django.utils import timezone

from apps.ai.models import AIRun, AIRunStatus
from apps.ai.engine import engine_for_user, server_engine, use_engine
from apps.ai.providers import engine_status
from apps.ai.providers.llm_common import LlmApiError, LlmRefusalError
from apps.ai.providers.qwen_text import QwenError, QwenUnavailableError
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle
from apps.ai.transcripts import TranscriptLimitError
from apps.accounts.services import get_planning_timezone
from apps.inbox.models import ProcessingStatus, RawItem
from apps.inbox.services.recovery import expire_attempts, is_stale
from apps.work.models import Task, TaskEvidence, TimeBlock
from apps.work.services.protected_time import sync_task_rest_conflict
from apps.work.services.duplicates import detect_duplicate_candidates
from apps.work.services.ownership import lock_user_tasks
from django.core.exceptions import PermissionDenied


# Automatic retries after an engine outage, empty balance or network error, then manual only.
AUTO_RETRY_DELAYS = (timedelta(minutes=2), timedelta(minutes=10), timedelta(minutes=30), timedelta(hours=1), timedelta(hours=3), timedelta(hours=6))
GENERIC_FAILURE = "Task extraction failed. Your source is saved; retry processing."


def failure_message(exc, retrying):
    """A cause the user can act on. API engine messages are written by us and never contain the key or content."""
    if isinstance(exc, (TranscriptLimitError, LlmRefusalError)):
        return str(exc)
    if isinstance(exc, LlmApiError):
        return f"{exc} Your source is saved; {'TaskFlow will retry automatically' if retrying else 'retry processing'}."
    if isinstance(exc, QwenError):
        return f"{exc} Your source is saved; {'TaskFlow will retry automatically' if retrying else 'retry processing'}."
    if retrying:
        return "Task extraction failed because the extraction engine could not be reached. Your source is saved; TaskFlow will retry automatically."
    return GENERIC_FAILURE


def is_transient(exc):
    # Engine and network failures can succeed later; content errors (transcript limits, invalid calendars) cannot.
    return isinstance(exc, (LlmApiError, QwenUnavailableError, OSError)) and not isinstance(exc, TranscriptLimitError)


def process_raw_item(raw_item_id: int, *, user_id: int) -> list[Task]:
    with transaction.atomic():
        raw_item = owned_item(raw_item_id, user_id)
        if raw_item.task_evidence.exclude(task__user_id=user_id).exists():
            raise PermissionDenied("Source evidence belongs to another account.")
        if raw_item.processing_status in {ProcessingStatus.PROCESSED, ProcessingStatus.IGNORED}:
            return [e.task for e in raw_item.task_evidence.select_related("task")]
        if raw_item.processing_status == ProcessingStatus.FAILED:
            return []  # A late duplicate message must not bypass the user-driven retry.
        if raw_item.processing_status == ProcessingStatus.PROCESSING and not is_stale(raw_item):
            return []
        expire_attempts(raw_item)
        token = uuid4()
        raw_item.processing_token = token
        raw_item.processing_started_at = timezone.now()
        raw_item.processing_status = ProcessingStatus.PROCESSING
        raw_item.processing_error = ""
        raw_item.error_stage = ""
        raw_item.queue_pending = False
        raw_item.next_dispatch_at = None
        raw_item.save()
        ai_run = AIRun.objects.create(
            raw_item=raw_item, provider="pending", model="pending", route="mock",
            input_summary=f"chars={len(raw_item.text)} attachments={raw_item.attachments.count()}",
        )
    started = time.perf_counter()
    engine = server_engine()
    try:
        engine = engine_for_user(user_id)
        with use_engine(engine):
            return extract_and_store(raw_item, ai_run, token, started, user_id)
    except Exception as exc:
        # Task writes have rolled back; save the failed attempt independently.
        with transaction.atomic():
            current = RawItem.objects.select_for_update().filter(
                pk=raw_item_id, connection__user_id=user_id,
            ).first()
            attempt = max(current.dispatch_attempts, 1) if current else len(AUTO_RETRY_DELAYS) + 1
            retry_at = timezone.now() + AUTO_RETRY_DELAYS[attempt - 1] if is_transient(exc) and attempt <= len(AUTO_RETRY_DELAYS) else None
            message = failure_message(exc, retry_at is not None)
            status = engine_status(engine)["text"]
            # Record the engine so usage statistics count failed extractions.
            AIRun.objects.filter(pk=ai_run.pk).update(
                status=AIRunStatus.FAILED, error_message=message, provider=status["provider"], model=status["model"] or "unknown",
                latency_ms=int((time.perf_counter() - started) * 1000), finished_at=timezone.now(),
            )
            if current and current.processing_token == token:
                current.processing_status = ProcessingStatus.FAILED
                current.processing_error = message
                current.error_stage = "extraction"
                current.processing_token = None
                current.processing_started_at = None
                # Import recovery (beat, every 30 s) dispatches the item again once retry_at passes.
                current.queue_pending = retry_at is not None
                current.next_dispatch_at = retry_at
                current.save()
        raise


def owned_item(raw_item_id, user_id):
    return RawItem.objects.select_for_update().select_related("connection", "connection__user").get(
        id=raw_item_id, connection__user_id=user_id, connection__user__is_active=True,
    )


def bundle_for(raw_item):
    attachments = list(raw_item.attachments.values(
        "external_id", "filename", "mime_type", "size_bytes", "checksum", "local_path", "metadata",
    ))
    return ContentBundle(
        subject=raw_item.subject, text=raw_item.text, attachments=attachments,
        source_label=raw_item.connection.get_provider_display(),
        planning_timezone=raw_item.raw_payload.get("planning_timezone") or get_planning_timezone(raw_item.connection.user),
        event_type=raw_item.event_type, structured_payload=raw_item.raw_payload,
        reference_at=raw_item.occurred_at,
    )


def extract_and_store(raw_item, ai_run, token, started, user_id):
    result, route, provider, model = ModelRouter().extract(bundle_for(raw_item))
    with transaction.atomic():
        current = owned_item(raw_item.id, user_id)
        if current.processing_token != token:
            AIRun.objects.filter(pk=ai_run.pk).update(
                status=AIRunStatus.FAILED, error_message="Attempt superseded by recovery.", finished_at=timezone.now(),
            )
            return []
        if current.task_evidence.exclude(task__user_id=user_id).exists():
            raise PermissionDenied("Source evidence belongs to another account.")
        tasks = store_tasks(current, result)
        ai_run.provider, ai_run.model, ai_run.route = provider, model, route
        ai_run.structured_output = result.to_dict()
        ai_run.status = AIRunStatus.SUCCEEDED
        ai_run.latency_ms = int((time.perf_counter() - started) * 1000)
        ai_run.finished_at = timezone.now()
        ai_run.save()
        current.processing_status = ProcessingStatus.PROCESSED if tasks else ProcessingStatus.IGNORED
        current.processing_token = None
        current.processing_started_at = None
        current.save()
        return tasks


@transaction.atomic
def store_tasks(raw_item, result):
    lock_user_tasks(raw_item.connection.user_id)
    existing = list(raw_item.task_evidence.select_related("task"))
    if existing:
        return [e.task for e in existing]
    if not result.is_actionable:
        return []
    tasks = []
    for candidate in result.tasks:
        task = Task.objects.create(
            user=raw_item.connection.user, title=candidate.title[:255], description=candidate.description,
            priority=candidate.priority, ai_importance=candidate.ai_importance or ("urgent" if candidate.priority == "urgent" else ""), due_at=candidate.due_at, due_date=candidate.due_date,
            review_reasons=list(candidate.review_reasons), time_interpretation=candidate.time_interpretation or {},
            status="needs_review" if candidate.review_reasons else "todo", assignee=candidate.assignee[:160],
            confidence=candidate.confidence, created_by_ai=True,
        )
        TaskEvidence.objects.create(
            task=task, raw_item=raw_item, excerpt=candidate.evidence_excerpt,
            source_label=raw_item.connection.get_provider_display(),
        )
        if candidate.starts_at and candidate.ends_at:
            block = TimeBlock.objects.create(
                task=task, user=task.user, starts_at=candidate.starts_at, ends_at=candidate.ends_at,
            )
            sync_task_rest_conflict(task, block.starts_at, block.ends_at)
        detect_duplicate_candidates(task)
        tasks.append(task)
    return tasks
