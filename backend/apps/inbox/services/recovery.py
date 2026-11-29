import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.inbox.models import ProcessingStatus, RawItem
from apps.ai.models import AIRun, AIRunStatus
from apps.audit.models import AuditEvent

logger = logging.getLogger(__name__)


def is_stale(item, now=None):
    now = now or timezone.now()
    if item.processing_status == ProcessingStatus.PROCESSING:
        started = item.processing_started_at or item.updated_at
        return started <= now - timedelta(seconds=settings.IMPORT_PROCESSING_LEASE_SECONDS)
    return item.updated_at <= now - timedelta(seconds=settings.IMPORT_QUEUE_STALE_SECONDS)


def can_retry(item):
    return item.processing_status == ProcessingStatus.FAILED or (
        item.processing_status in {ProcessingStatus.RECEIVED, ProcessingStatus.QUEUED, ProcessingStatus.RETRYING, ProcessingStatus.PROCESSING}
        and is_stale(item)
    )


def dispatch_import(raw_item_id, *, user_id, force=False):
    from apps.inbox.tasks import process_raw_item_task

    if transaction.get_connection().in_atomic_block and not settings.CELERY_TASK_ALWAYS_EAGER:
        # Never publish a source that another connection cannot read yet.
        def after_commit():
            try:
                dispatch_import(raw_item_id, user_id=user_id, force=force)
            except RawItem.DoesNotExist:
                pass
        transaction.on_commit(after_commit)
        return False

    # The database row is the durable delivery intent. A fast worker must wait
    # for this short publish transaction before claiming the same row.
    with transaction.atomic():
        item = RawItem.objects.select_for_update().get(
            pk=raw_item_id, connection__user_id=user_id, connection__user__is_active=True,
        )
        now = timezone.now()
        if item.processing_status in {ProcessingStatus.PROCESSED, ProcessingStatus.IGNORED}:
            return False
        if not item.queue_pending or (not force and item.next_dispatch_at and item.next_dispatch_at > now):
            return False
        item.processing_status = ProcessingStatus.QUEUED
        item.processing_error = ""
        item.error_stage = ""
        item.dispatch_attempts += 1
        item.last_dispatched_at = now
        item.save()
        try:
            process_raw_item_task.delay(item.id, user_id)
        except Exception as exc:
            item.refresh_from_db()
            # Eager execution in tests can raise an extraction error after the
            # processor has already persisted its own failure record.
            if item.error_stage != "extraction":
                item.processing_status = ProcessingStatus.FAILED
                item.error_stage = "queue"
                item.processing_error = "Queue unavailable. Your source is saved; retry processing when the queue is available."
                item.queue_pending = True
                item.next_dispatch_at = now + timedelta(seconds=min(300, 5 * 2 ** min(item.dispatch_attempts, 6)))
                item.save()
                AuditEvent.objects.create(
                    user_id=user_id, action="import_queue_failed", entity_type="raw_item", entity_id=str(item.id),
                    metadata={"attempt": item.dispatch_attempts, "exception": type(exc).__name__, "message": item.processing_error},
                )
            logger.warning("Import delivery failed: raw_item=%s exception=%s", item.id, type(exc).__name__)
            return False
        item.refresh_from_db()
        item.queue_pending = False
        item.next_dispatch_at = None
        item.save(update_fields=["queue_pending", "next_dispatch_at"])
        AuditEvent.objects.create(
            user_id=user_id, action="import_queue_sent", entity_type="raw_item", entity_id=str(item.id),
            metadata={"attempt": item.dispatch_attempts},
        )
        return True


def retry_import(raw_item_id, *, user_id):
    from rest_framework.exceptions import APIException

    with transaction.atomic():
        item = RawItem.objects.select_for_update().get(
            pk=raw_item_id, connection__user_id=user_id, connection__user__is_active=True,
        )
        if not can_retry(item):
            error = APIException("This import is already complete or is still being processed. Refresh its status first.")
            error.status_code = 409
            raise error
        expire_attempts(item)
        item.processing_status = ProcessingStatus.RETRYING
        item.processing_token = None
        item.processing_started_at = None
        item.queue_pending = True
        item.next_dispatch_at = None
        item.processing_error = ""
        item.error_stage = ""
        item.save()
    dispatch_import(item.id, user_id=user_id, force=True)
    item.refresh_from_db()
    return item


def expire_attempts(item):
    AIRun.objects.filter(raw_item=item, status=AIRunStatus.STARTED).update(
        status=AIRunStatus.FAILED, finished_at=timezone.now(),
        error_message="Attempt timed out; processing can be retried.",
    )


def recover_pending_imports(limit=50):
    now = timezone.now()
    queue_cutoff = now - timedelta(seconds=settings.IMPORT_QUEUE_STALE_SECONDS)
    processing_cutoff = now - timedelta(seconds=settings.IMPORT_PROCESSING_LEASE_SECONDS)
    eligible = Q(queue_pending=True, next_dispatch_at__isnull=True) | Q(queue_pending=True, next_dispatch_at__lte=now)
    eligible |= Q(processing_status=ProcessingStatus.QUEUED, updated_at__lte=queue_cutoff)
    eligible |= Q(processing_status=ProcessingStatus.PROCESSING, processing_started_at__lte=processing_cutoff)
    eligible |= Q(processing_status=ProcessingStatus.PROCESSING, processing_started_at__isnull=True, updated_at__lte=processing_cutoff)
    ids = list(RawItem.objects.filter(eligible, connection__user__is_active=True).order_by("updated_at").values_list("id", flat=True)[:limit])
    delivered = 0
    for item_id in ids:
        with transaction.atomic():
            item = RawItem.objects.select_for_update().select_related("connection__user").filter(pk=item_id).first()
            if item is None or not item.connection.user.is_active or item.processing_status in {ProcessingStatus.PROCESSED, ProcessingStatus.IGNORED}:
                continue
            if not item.queue_pending:
                if item.processing_status not in {ProcessingStatus.QUEUED, ProcessingStatus.PROCESSING} or not is_stale(item, now):
                    continue
                item.processing_token = None
                expire_attempts(item)
                item.processing_started_at = None
                item.queue_pending = True
                item.processing_status = ProcessingStatus.RETRYING
                item.save()
            owner_id = item.connection.user_id
        try:
            delivered += int(dispatch_import(item_id, user_id=owner_id))
        except RawItem.DoesNotExist:
            continue
    return delivered
