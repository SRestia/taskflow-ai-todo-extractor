TEMPORAL_REASONS = {
    "date_weekday_mismatch", "conflicting_time_statements",
    "ambiguous_timezone", "ambiguous_local_time", "nonexistent_local_time",
    "missing_meeting_time", "missing_meeting_date", "missing_meeting_end",
    "invalid_meeting_range", "invalid_calendar_time", "missing_due_date",
    "invalid_source_date", "ambiguous_clock", "ambiguous_relative_date",
    "missing_reference_time", "multiple_time_candidates", "shared_time_uncertain",
}

# Reminders that stay true after the time is confirmed. The user can accept them ("keep anyway");
# the acceptance holds until the task's schedule changes.
ACKNOWLEDGEABLE_REASONS = {
    "rest_time_conflict", "recurring_calendar_requires_review",
    "calendar_update_requires_review", "multi_day_calendar_requires_review",
}


def schedule_key(task):
    blocks = sorted((block.starts_at.isoformat(), block.ends_at.isoformat()) for block in task.time_blocks.all())
    return f"{blocks}|{task.due_at.isoformat() if task.due_at else ''}|{task.due_date or ''}"


def is_acknowledged(task, reason):
    accepted = task.review_acknowledgement or {}
    return reason in accepted.get("reasons", []) and accepted.get("schedule") == schedule_key(task)
