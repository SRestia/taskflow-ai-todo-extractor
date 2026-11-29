"""One priority policy for task lists, calendars, duplicates and filtering."""
from datetime import datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.accounts.services import get_planning_timezone


def effective_priority(task, *, now=None, planning_timezone=None):
    # Stored urgent values remain explicit source/user signals, including legacy
    # tasks. A default normal/high value is never evidence of AI low importance.
    if task.ai_importance == "urgent" or task.priority == "urgent":
        return "urgent"
    if task.ai_importance == "low":
        return "normal"
    reference = now if now is not None else timezone.now()
    if task.status in {"completed", "dismissed"}:
        reference = task.completed_at or task.updated_at
    deadline = task.due_at
    if deadline is None and task.due_date is not None:
        zone = ZoneInfo(planning_timezone or get_planning_timezone(task.user))
        deadline = datetime.combine(task.due_date + timedelta(days=1), time.min, tzinfo=zone)
    if deadline is None:
        first = task.first_time_block()
        deadline = first.starts_at if first else None
    if deadline is None:
        return "normal"
    # Convert before subtraction: subtracting two datetimes with the same
    # ZoneInfo otherwise measures wall time across daylight-saving transitions.
    remaining = deadline.astimezone(dt_timezone.utc) - reference.astimezone(dt_timezone.utc)
    if remaining <= timedelta(hours=24):
        return "urgent"
    if remaining <= timedelta(hours=72):
        return "high"
    return "normal"


def priority_context(user, now=None):
    return {"priority_now": now or timezone.now(), "priority_timezones": {user.id: get_planning_timezone(user)}}


def serialized_priority(task, context):
    if "priority_now" not in context:
        context["priority_now"] = timezone.now()
    zones = context.setdefault("priority_timezones", {})
    if task.due_date is not None and task.user_id not in zones:
        zones[task.user_id] = get_planning_timezone(task.user)
    return effective_priority(task, now=context["priority_now"], planning_timezone=zones.get(task.user_id))
