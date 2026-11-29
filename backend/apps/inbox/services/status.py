from apps.inbox.services.recovery import can_retry
from apps.work.models import Task
from apps.work.serializers import TaskSerializer
from apps.audit.models import AuditEvent
from apps.ai.email_filter import verified_filtering_reason


def import_summary(item):
    filtering_reason = None
    if item.processing_status == "ignored" and item.event_type == "email":
        latest_run = item.ai_runs.only("provider", "model", "status", "structured_output").order_by("-created_at", "-id").first()
        filtering_reason = verified_filtering_reason(latest_run)
    return {
        "raw_item_id": item.id, "subject": item.subject,
        "processing_status": item.processing_status, "processing_error": item.processing_error,
        "error_stage": item.error_stage, "can_retry": can_retry(item),
        "queue_pending": item.queue_pending, "dispatch_attempts": item.dispatch_attempts,
        "next_retry_at": item.next_dispatch_at if item.queue_pending else None,
        "received_at": item.received_at, "updated_at": item.updated_at,
        "filtering_reason": filtering_reason,
    }


def import_detail(item):
    transcript_summary = None
    if (item.connection.provider == "zoom" and item.event_type == "meeting_transcript"
            and item.raw_payload.get("source_kind") == "cloud_transcript"
            and item.processing_status in {"processed", "ignored"}):
        latest_run = item.ai_runs.order_by("-created_at", "-id").first()
        if latest_run and latest_run.status == "succeeded":
            summary = latest_run.structured_output.get("reasoning_summary", "")
            if isinstance(summary, str) and summary.startswith("Extractive transcript summary (not an LLM summary):"):
                transcript_summary = summary
    task_ids = item.task_evidence.values_list("task_id", flat=True)
    tasks = Task.objects.filter(id__in=task_ids, user_id=item.connection.user_id).exclude(status="dismissed").prefetch_related(
        "evidence__raw_item__connection", "time_blocks",
    )
    attempts = list(item.ai_runs.order_by("created_at", "id").values(
        "id", "status", "provider", "model", "route", "error_message", "latency_ms", "created_at", "finished_at",
    ))
    deliveries = list(AuditEvent.objects.filter(
        user_id=item.connection.user_id, entity_type="raw_item", entity_id=str(item.id),
        action__in=["import_queue_failed", "import_queue_sent"],
    ).order_by("created_at", "id").values("id", "action", "metadata", "created_at"))
    return {**import_summary(item), "tasks": TaskSerializer(tasks, many=True).data, "attempts": attempts,
            "deliveries": deliveries, "event_type": item.event_type,
            "source_provider": item.connection.provider, "transcript_summary": transcript_summary}
