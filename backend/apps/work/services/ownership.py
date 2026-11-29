from django.core.exceptions import PermissionDenied
from django.contrib.auth import get_user_model


def lock_user_tasks(user_id: int) -> None:
    # Serialize graph mutations per account; NO KEY UPDATE allows FK checks.
    get_user_model().objects.select_for_update(no_key=True).get(pk=user_id)


def validate_task_ownership(task, user_id: int) -> None:
    if (
        task.user_id != user_id
        or task.evidence.exclude(raw_item__connection__user_id=user_id).exists()
        or task.time_blocks.exclude(user_id=user_id).exists()
    ):
        raise PermissionDenied("Task relationships do not belong to this account.")
