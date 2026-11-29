from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from icalendar import Calendar

from apps.ai.schemas import ExtractionResult, TaskCandidate
from apps.ai.importance import explicit_importance
from apps.ai.time_extraction import normalized_zone_name
from apps.timezones import possible_instants


def extract_calendar(content: str, default_zone: str) -> ExtractionResult:
    calendar = Calendar.from_ical(content)
    entries = [entry for entry in calendar.walk() if entry.name in {"VEVENT", "VTODO"}]
    if not entries or len(entries) > 100:
        raise ValueError("Calendar must contain between 1 and 100 events or tasks.")
    candidates = []
    for entry in entries:
        reasons = []
        if entry.errors:
            raise ValueError("Invalid calendar properties.")
        is_todo = entry.name == "VTODO"
        start, zone, basis, start_reasons = _value(entry.get("DUE") if is_todo else entry.get("DTSTART"), default_zone)
        reasons.extend(start_reasons)
        end = None
        if not is_todo:
            end, _, _, end_reasons = _value(entry.get("DTEND"), default_zone)
            reasons.extend(end_reasons)
            duration = entry.get("DURATION")
            if duration and end is None and start is not None:
                # DURATION is elapsed time for timed events, even through a DST change.
                end = start + duration.dt
        metadata = {
            "source_text": "iCalendar invitation", "source_timezone": zone,
            "planning_timezone": default_zone, "timezone_basis": basis,
            "uid": str(entry.get("UID", "")), "sequence": int(entry.get("SEQUENCE", 0)),
            "recurrence_id": str(entry.get("RECURRENCE-ID", "")),
            "method": str(calendar.get("METHOD", "")), "calendar_status": str(entry.get("STATUS", "")),
            "precision": "instant" if isinstance(start, datetime) else "date" if start else "unknown",
        }
        if entry.get("RRULE") or entry.get("RDATE") or entry.get("EXDATE") or entry.get("RECURRENCE-ID"):
            reasons.append("recurring_calendar_requires_review")
        if metadata["method"].upper() == "CANCEL" or metadata["calendar_status"].upper() == "CANCELLED" or metadata["sequence"] > 0:
            reasons.append("calendar_update_requires_review")
        due_at, due_date, starts_at, ends_at = None, None, None, None
        if isinstance(start, datetime):
            if is_todo:
                due_at = start
            elif isinstance(end, datetime) and end > start:
                starts_at, ends_at = start, end
                metadata["precision"] = "range"
            else:
                reasons.append("invalid_meeting_range" if end is not None else "missing_meeting_end")
        elif isinstance(start, date):
            due_date = start
            metadata["date_end_exclusive"] = end.isoformat() if type(end) is date else None
            if not is_todo and end is not None and (isinstance(end, datetime) or end <= start):
                reasons.append("invalid_meeting_range")
            if not is_todo and type(end) is date and end > start + timedelta(days=1):
                reasons.append("multi_day_calendar_requires_review")
        else:
            reasons.append("missing_due_date" if is_todo else "missing_meeting_time")
        if reasons:
            if isinstance(start, datetime):
                due_date = start.astimezone(ZoneInfo(default_zone)).date()
            due_at, starts_at, ends_at = None, None, None
        description = str(entry.get("DESCRIPTION", ""))
        location, url = str(entry.get("LOCATION", "")), str(entry.get("URL", ""))
        description = "\n".join(value for value in (description, location, url) if value)
        candidates.append(TaskCandidate(
            title=str(entry.get("SUMMARY", "Calendar task" if is_todo else "Calendar event"))[:255],
            description=description[:1000], assignee="", priority="normal", confidence=0.99 if not reasons else 0.5,
            ai_importance=explicit_importance(str(entry.get("SUMMARY", "")) + "\n" + description),
            due_at=due_at, due_date=due_date, starts_at=starts_at, ends_at=ends_at,
            review_reasons=tuple(dict.fromkeys(reasons)), time_interpretation=metadata,
            evidence_excerpt=description[:280],
        ))
    return ExtractionResult(True, candidates, "Read iCalendar fields without model inference; no version updates or recurrence expansion.")


def _value(prop, default_zone):
    if prop is None:
        return None, default_zone, "default", []
    value = getattr(prop, "dt", None)
    if isinstance(value, date) and not isinstance(value, datetime):
        return value, None, "structured", []
    if not isinstance(value, datetime):
        return None, None, "structured", ["invalid_calendar_time"]
    tzid = str(prop.params.get("TZID", ""))
    if tzid:
        zone = _tzid_zone(tzid, value.tzinfo)
        if zone is None:
            return value.date(), None, "ambiguous", ["ambiguous_timezone"]
        possible = possible_instants(value.replace(tzinfo=None), zone)
        if len(possible) != 1:
            return value.date(), zone.key, "structured", ["ambiguous_local_time" if possible else "nonexistent_local_time"]
        return possible[0], zone.key, "structured", []
    if value.tzinfo:
        return value.astimezone(timezone.utc), str(value.tzinfo), "structured", []
    possible = possible_instants(value, ZoneInfo(default_zone))
    if len(possible) != 1:
        return value.date(), default_zone, "default", ["ambiguous_local_time" if possible else "nonexistent_local_time"]
    return possible[0], default_zone, "default", []


def _tzid_zone(tzid, parsed_zone):
    # Outlook/Exchange invitations use Windows names such as "AUS Eastern Standard Time".
    try:
        return ZoneInfo(normalized_zone_name(tzid) or "")
    except (ZoneInfoNotFoundError, ValueError):
        return parsed_zone if isinstance(parsed_zone, ZoneInfo) else None
