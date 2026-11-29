"""Task deletion: short-lived undo receipts, and the Bin that lists what the user deleted."""
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.audit.models import AuditEvent
from apps.work.models import Task, TaskStatus
from apps.work.services.duplicates import detect_duplicate_candidates, owned_matches, refresh_review
from apps.work.services.ownership import lock_user_tasks, validate_task_ownership


SALT = "taskflow.undo-task-deletion.v1"
# The UI offers eight active seconds. Allow paused notifications and network retries
# without turning a client timer into a server-side race at the eight-second mark.
RECEIPT_MAX_AGE = 24 * 60 * 60


class DeletionConflict(APIException):
    status_code = 409
    default_detail = "This task changed after deletion. Refresh before trying again."


@transaction.atomic
def delete_task(*, task_id: int, user_id: int):
    from apps.work.serializers import TaskPatchSerializer

    lock_user_tasks(user_id)
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id, user_id=user_id)
    validate_task_ownership(task, user_id)
    if task.status == TaskStatus.DISMISSED or task.merged_into_id:
        raise DeletionConflict("This task is already deleted or merged.")
    before = {
        "status": task.status,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "updated_at": task.updated_at.isoformat(),
        "user_modified": task.user_modified,
        "review_reasons": task.review_reasons,
    }
    serializer = TaskPatchSerializer(task, data={"status": TaskStatus.DISMISSED}, partial=True)
    serializer.is_valid(raise_exception=True)
    task = serializer.save()
    matches = list(owned_matches(user_id).filter(
        Q(task=task) | Q(candidate_task=task), status="superseded", resolved_target__isnull=True,
    ))
    event = AuditEvent.objects.create(
        user_id=user_id, action="task_deleted", entity_type="task", entity_id=str(task.pk),
        metadata={
            "before": before, "deleted_version": task.updated_at.isoformat(), "restored": False,
            "matches": [{"id": match.pk, "resolved_at": match.resolved_at.isoformat() if match.resolved_at else None} for match in matches],
        },
    )
    receipt = signing.dumps({"event": event.pk, "task": task.pk, "user": user_id}, salt=SALT)
    return task, receipt


@transaction.atomic
def undo_task_deletion(*, task_id: int, user_id: int, receipt: str):
    if not isinstance(receipt, str) or len(receipt) > 2048:
        raise ValidationError({"undo_token": "A valid undo receipt is required."})
    try:
        payload = signing.loads(receipt, salt=SALT, max_age=RECEIPT_MAX_AGE)
    except signing.BadSignature:
        raise ValidationError({"undo_token": "This undo receipt is invalid or has expired."}) from None
    if not isinstance(payload, dict) or payload.get("task") != task_id or payload.get("user") != user_id:
        raise NotFound()
    lock_user_tasks(user_id)
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id, user_id=user_id)
    validate_task_ownership(task, user_id)
    event = get_object_or_404(
        AuditEvent.objects.select_for_update(), pk=payload.get("event"), user_id=user_id,
        action="task_deleted", entity_type="task", entity_id=str(task_id),
    )
    if task.merged_into_id:
        raise DeletionConflict()
    # A lost successful response may be retried. Never replay it over a later deletion.
    if event.metadata["restored"]:
        if task.status == TaskStatus.DISMISSED:
            raise DeletionConflict()
        return task
    return _restore(task, event, user_id)


def _deletion_events(user_id):
    return AuditEvent.objects.filter(user_id=user_id, action="task_deleted", entity_type="task")


def deleted_tasks(user_id, limit=200):
    """The user's own deletions that can still be restored, newest first.

    Tasks dismissed by filters or merged into another task never had a user deletion
    event, so they are not listed. A task edited after deletion cannot be restored
    without overwriting that edit, so it is left out too.
    """
    latest = {}
    for event in _deletion_events(user_id).order_by("-created_at", "-pk")[: limit * 4]:
        latest.setdefault(event.entity_id, event)
    ids = [int(entity) for entity in latest if entity.isdigit()]
    tasks = {task.pk: task for task in Task.objects.filter(
        pk__in=ids, user_id=user_id, status=TaskStatus.DISMISSED, merged_into__isnull=True,
    ).prefetch_related("evidence__raw_item__connection", "time_blocks")}
    rows = []
    for entity, event in latest.items():
        task = tasks.get(int(entity)) if entity.isdigit() else None
        if task and not event.metadata.get("restored") and task.updated_at.isoformat() == event.metadata.get("deleted_version"):
            rows.append((task, event.created_at))
    return rows[:limit]


@transaction.atomic
def restore_deleted_task(*, task_id: int, user_id: int):
    """Restore from the Bin: the same state recovery as undo, for the latest deletion."""
    lock_user_tasks(user_id)
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id, user_id=user_id)
    validate_task_ownership(task, user_id)
    event = _deletion_events(user_id).select_for_update().filter(entity_id=str(task_id)).order_by("-created_at", "-pk").first()
    if event is None or event.metadata.get("restored") or task.merged_into_id:
        raise DeletionConflict()
    return _restore(task, event, user_id)


def _restore(task, event, user_id):
    task_id = task.pk
    if task.status != TaskStatus.DISMISSED or task.updated_at.isoformat() != event.metadata["deleted_version"]:
        raise DeletionConflict()
    before = event.metadata["before"]
    task.status = before["status"]
    task.completed_at = parse_datetime(before["completed_at"]) if before["completed_at"] else None
    task.user_modified = before["user_modified"]
    task.review_reasons = before["review_reasons"]
    task.save(update_fields=["status", "completed_at", "user_modified", "review_reasons", "updated_at"])
    # Keep known pairs outside the normal 200-task discovery window. Only reopen
    # an unresolved pair whose deletion-era revision has not been changed since.
    revisions = {item["id"]: item["resolved_at"] for item in event.metadata.get("matches", [])}
    affected = set()
    for match in owned_matches(user_id).filter(pk__in=revisions, status="superseded", resolved_target__isnull=True).select_related("task", "candidate_task"):
        revision = match.resolved_at.isoformat() if match.resolved_at else None
        other = match.candidate_task if match.task_id == task_id else match.task
        if revision != revisions[match.pk] or other.status == TaskStatus.DISMISSED or other.merged_into_id:
            continue
        match.status, match.resolved_at = "pending", None
        match.save(update_fields=["status", "resolved_at"])
        affected.add(other.pk)
    # Deletion retires duplicate questions. Re-evaluate them against current tasks
    # without changing the saved time review state; restoring is not a schedule edit.
    detect_duplicate_candidates(task, recompute_rest=False)
    for other in Task.objects.filter(pk__in=affected, user_id=user_id):
        refresh_review(other, recompute_rest=False)
    if before["status"] == TaskStatus.NEEDS_REVIEW and not before["review_reasons"] and not task.review_reasons:
        # A manually chosen review status has no generated reason to recompute.
        task.status = TaskStatus.NEEDS_REVIEW
        task.save(update_fields=["status", "updated_at"])
    if task.status == TaskStatus.COMPLETED and task.completed_at is None:
        # Legacy completed tasks freeze priority at updated_at, not completed_at.
        Task.objects.filter(pk=task.pk).update(updated_at=parse_datetime(before["updated_at"]))
        task.refresh_from_db()
    event.metadata = {**event.metadata, "restored": True}
    event.save(update_fields=["metadata"])
    AuditEvent.objects.create(
        user_id=user_id, action="task_delete_undone", entity_type="task", entity_id=str(task_id),
        metadata={"deletion_event": event.pk},
    )
    return task
