from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone
from django.db import transaction

from apps.work.models import ProtectedTimeRule, TaskStatus, TimeBlock
from apps.timezones import rest_boundary
from apps.work.services.ownership import lock_user_tasks
from apps.work.services.review import is_acknowledged

REST_TIME_CONFLICT = "rest_time_conflict"


def ensure_default_protected_time_rules(user):
    if ProtectedTimeRule.objects.filter(user=user).exists():
        return

    defaults = [
        {"weekday": 0, "start_time": "12:00", "end_time": "13:00", "label": "Lunch break"},
        {"weekday": 0, "start_time": "22:00", "end_time": "08:00", "label": "Sleep"},
        *[
            {"weekday": weekday, "start_time": "12:00", "end_time": "13:00", "label": "Lunch break"}
            for weekday in range(1, 6)
        ],
        {"weekday": 6, "all_day": True, "label": "Protected day"},
    ]
    ProtectedTimeRule.objects.bulk_create([ProtectedTimeRule(user=user, **values) for values in defaults])


def active_rules(user_id):
    return list(ProtectedTimeRule.objects.filter(user_id=user_id, enabled=True, archived_at__isnull=True))


def protected_time_conflicts(user, starts_at, ends_at, rules=None):
    if not starts_at or not ends_at or starts_at >= ends_at:
        return []

    conflicts = []
    rules = active_rules(user.id) if rules is None else rules
    start_utc = starts_at.astimezone(ZoneInfo("UTC"))
    end_utc = ends_at.astimezone(ZoneInfo("UTC"))
    for rule in rules:
        try:
            local_zone = ZoneInfo(rule.timezone)
        except ZoneInfoNotFoundError:
            continue

        local_start = timezone.localtime(starts_at, local_zone)
        local_end = timezone.localtime(ends_at, local_zone)
        candidate_date = local_start.date() - timedelta(days=1)
        final_date = local_end.date()

        while candidate_date <= final_date:
            if candidate_date.weekday() == rule.weekday:
                if rule.all_day:
                    rule_start = datetime.combine(candidate_date, datetime.min.time())
                    rule_end = datetime.combine(candidate_date + timedelta(days=1), datetime.min.time())
                elif rule.start_time is not None and rule.end_time is not None:
                    rule_start = datetime.combine(candidate_date, rule.start_time)
                    rule_end = datetime.combine(candidate_date, rule.end_time)
                    if rule.end_time <= rule.start_time:
                        rule_end += timedelta(days=1)
                else:
                    candidate_date += timedelta(days=1)
                    continue

                rule_start_utc = rest_boundary(rule_start, local_zone, end=False)
                rule_end_utc = rest_boundary(rule_end, local_zone, end=True)
                if start_utc < rule_end_utc and rule_start_utc < end_utc:
                    conflicts.append(rule)
                    break
            candidate_date += timedelta(days=1)

    return conflicts


@transaction.atomic
def sync_task_rest_conflict(task, starts_at, ends_at):
    lock_user_tasks(task.user_id)
    task.refresh_from_db()
    reasons = list(task.review_reasons or [])
    previously_conflicted = REST_TIME_CONFLICT in reasons
    # Read the persisted schedule after acquiring the graph lock, not stale input.
    is_conflicted = task.status not in {TaskStatus.COMPLETED, TaskStatus.DISMISSED} and any(
        protected_time_conflicts(task.user, block.starts_at, block.ends_at)
        for block in task.time_blocks.filter(user_id=task.user_id)
    ) and not is_acknowledged(task, REST_TIME_CONFLICT)

    if is_conflicted and not previously_conflicted:
        reasons.append(REST_TIME_CONFLICT)
    elif not is_conflicted and previously_conflicted:
        reasons.remove(REST_TIME_CONFLICT)

    status = task.status
    if is_conflicted and task.status not in {TaskStatus.COMPLETED, TaskStatus.DISMISSED}:
        status = TaskStatus.NEEDS_REVIEW
    elif previously_conflicted and not is_conflicted and not reasons and task.status == TaskStatus.NEEDS_REVIEW:
        status = TaskStatus.TODO
    if reasons != task.review_reasons or status != task.status:
        task.review_reasons, task.status = reasons, status
        task.save(update_fields=["review_reasons", "status", "updated_at"])
    return is_conflicted


@transaction.atomic
def refresh_user_rest_conflicts(user):
    lock_user_tasks(user.id)
    blocks = TimeBlock.objects.filter(user=user, task__user=user).select_related("task")
    for block in blocks:
        sync_task_rest_conflict(block.task, block.starts_at, block.ends_at)
