"""Grounded, per-task temporal claims; never use message order as a correction.

The extractor identifies which statements concern the same task. This guard
compares the dates/times it can parse and requires explicit source wording for
a claimed correction. It does not group unrelated tasks by scanning the mail.
"""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apps.ai.time_extraction import _date_matches, parse_time_signal


CONFLICT = "conflicting_time_statements"
_CORRECTION = re.compile(
    r"那不行|不对|更正|纠正|改为|改成|改到|提前到|推迟到|不是.+而是|"
    r"\b(?:instead|correction|rescheduled?|changed? (?:it |the deadline )?to|"
    r"moved? (?:it |the deadline )?to|not .+ but)\b", re.I,
)
_TENTATIVE = re.compile(
    r"[?？]|如果|能否|是否|要不要|不要改|不能改|没改|不改|"
    r"\b(?:if|could|can we|maybe|might|propose|proposed|don't|do not|not changed)\b", re.I,
)


def expanded_dates(text, reference_at, planning):
    """Anchor Chinese month/day shorthand to the sent date, never the clock."""
    if not reference_at:
        return text
    anchor = reference_at.astimezone(ZoneInfo(planning)).date()

    def expand(match):
        month = int(match.group("month") or anchor.month)
        day = int(match.group("day"))
        if not match.group("month"):
            for token, offset in (("后天", 2), ("明天", 1), ("今天", 0), ("今日", 0)):
                relative = anchor + timedelta(days=offset)
                if token in text and relative.day == day:
                    return relative.isoformat()
        try:
            return anchor.replace(month=month, day=day).isoformat()
        except ValueError:
            return match.group()

    # Full Chinese dates are already handled by the parser.
    return re.sub(r"(?<![\d年月])(?:(?P<month>\d{1,2})月)?(?P<day>\d{1,2})[号日]", expand, text)


def inspect_claims(quotes, resolution, planning, reference_at, *, meeting=False, historical_quotes=()):
    """Return (conflict, accepted correction); unknown language stays model-reviewed."""
    def reference_for(quote):
        return None if quote in historical_quotes else reference_at

    def signal(quote):
        text = expanded_dates(quote, reference_for(quote), planning)
        # Compare complete meeting alternatives as ranges, not as two deadlines.
        if meeting:
            text = "meeting " + text
        return parse_time_signal(text, planning, reference_at=reference_for(quote))

    def incompatible(signals):
        dates, instants, ranges = set(), set(), set()
        for value in signals:
            if {"multiple_time_candidates", "date_weekday_mismatch"} & set(value.review_reasons):
                return True
            instant = value.starts_at or value.due_at
            if instant:
                instants.add(instant)
                dates.add(instant.astimezone(ZoneInfo(planning)).date())
            elif value.due_date:
                dates.add(value.due_date)
            if value.ends_at:
                ranges.add((value.starts_at, value.ends_at))
        return len(dates) > 1 or len(instants) > 1 or len(ranges) > 1

    # A single quote can itself contain competing date-only deadlines. The
    # general parser permits ranges, so check this specifically for deadlines.
    explicit_conflict = not meeting and any(len({
        (value.astimezone(ZoneInfo(planning)).date() if value.tzinfo else value.date()) if isinstance(value, datetime) else value
        for _, value in _date_matches(expanded_dates(quote, reference_for(quote), planning))
    }) > 1 and "ambiguous_timezone" not in signal(quote).review_reasons for quote in quotes)
    conflict = explicit_conflict or incompatible([signal(quote) for quote in quotes])
    accepted = bool(resolution and _CORRECTION.search(resolution) and not _TENTATIVE.search(resolution))
    # Correction evidence must specify an interpretable replacement, not just "no".
    replacement = signal(resolution) if accepted else None
    accepted = bool(accepted and (replacement.due_date or replacement.due_at or replacement.starts_at) and not incompatible([replacement]))
    if accepted:
        position = next((i for i, quote in enumerate(quotes) if resolution in quote), -1)
        # Even a real correction does not settle a subsequent contradictory
        # reminder. The extractor orders claims by their message chronology.
        accepted = position >= 0 and not incompatible([replacement, *[signal(q) for q in quotes[position + 1:]]])
    return conflict and not accepted, resolution if accepted else ""


def replacement_matches(resolution, times, planning, reference_at, *, meeting=False):
    """A correction cannot justify retaining the superseded date or clock."""
    text = expanded_dates(resolution, reference_at, planning)
    signal = parse_time_signal(("meeting " if meeting else "") + text, planning, reference_at=reference_at)
    proposed = times.get("starts_at") or times.get("due_at")
    known = signal.starts_at or signal.due_at
    if known and proposed and known != proposed:
        return False
    known_date = known.astimezone(ZoneInfo(planning)).date() if known else signal.due_date
    proposed_date = proposed.astimezone(ZoneInfo(planning)).date() if proposed else times.get("due_date")
    return not (known_date and proposed_date and known_date != proposed_date)
