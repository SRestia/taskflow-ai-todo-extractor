import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone as dt_timezone
import calendar
from typing import Any
from zoneinfo import ZoneInfo
from zoneinfo import ZoneInfoNotFoundError

from dateutil import parser as date_parser
from django.utils.dateparse import parse_datetime

from apps.timezones import possible_instants


ISO_DATETIME = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?(?!\d)")
_MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
_AMPM_CLOCK = r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)"
ENGLISH_TIME_BEFORE_DATE = re.compile(rf"\b{_AMPM_CLOCK}\s+(?:on\s+)?(?P<date>{_MONTH}\s+\d{{1,2}},?\s+\d{{4}})\b", re.IGNORECASE)
ISO_TIME_BEFORE_DATE = re.compile(rf"\b{_AMPM_CLOCK}\s+(?:on\s+)?(?P<date>\d{{4}}-\d{{2}}-\d{{2}})\b", re.IGNORECASE)
ISO_DATE_AMPM = re.compile(rf"(?P<date>\d{{4}}-\d{{2}}-\d{{2}})\s+(?:at\s+)?{_AMPM_CLOCK}\b", re.IGNORECASE)
ENGLISH_DAY_FIRST = re.compile(rf"\b(?P<date>\d{{1,2}}\s+{_MONTH}\s+\d{{4}})(?:\s+(?:at\s+)?{_AMPM_CLOCK})?\b", re.IGNORECASE)
CHINESE_DATETIME = re.compile(
    r"(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日?\s*"
    r"(?P<period>上午|下午|中午|凌晨|晚上)?\s*"
    r"(?P<hour>\d{1,2})(?:[:：](?P<colon_minute>\d{2})|点(?P<point_minute>\d{1,2})?分?|时(?P<hour_minute>\d{1,2})?分?)"
)
CHINESE_TIME_BEFORE_DATE = re.compile(
    r"(?P<period>上午|下午|中午|凌晨|晚上)?\s*"
    r"(?P<hour>\d{1,2})(?:[:：](?P<colon_minute>\d{2})|点(?P<point_minute>\d{1,2})?分?|时(?P<hour_minute>\d{1,2})?分?)"
    r"\s*(?:在|于|的|，|,)?\s*"
    r"(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日?"
)
ENGLISH_DATE = re.compile(
    rf"\b{_MONTH}\s+\d{{1,2}},?\s+\d{{4}}"
    r"(?:\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm))?\b",
    re.IGNORECASE,
)
ISO_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
CHINESE_DATE = re.compile(r"(?<!\d)\d{4}年\d{1,2}月\d{1,2}日?")
ZONE_NAMES = (
    (re.compile(r"北京时间|\bBeijing\s+time\b", re.IGNORECASE), "Asia/Shanghai"),
    (re.compile(r"悉尼时间|\bSydney\s+time\b", re.IGNORECASE), "Australia/Sydney"),
    (re.compile(r"纽约时间|\bNew\s+York\s+time\b", re.IGNORECASE), "America/New_York"),
    (re.compile(r"洛杉矶时间|\bLos\s+Angeles\s+time\b", re.IGNORECASE), "America/Los_Angeles"),
    (re.compile(r"\b(?:UTC|GMT)\b", re.IGNORECASE), "UTC"),
)
AMBIGUOUS_ZONE = re.compile(
    r"美国(?:当地)?时间|\b(?:US|American|United\s+States)\s+time\b|\b(?:EST|EDT|CST|CDT|PST|PDT|AEST|AEDT)\b",
    re.IGNORECASE,
)
MEETING_WORD = re.compile(
    r"\bmeeting\b(?!\s+(?:link|url|notes?|summary|agenda|transcript|minutes|recap|recording)\b)"
    r"|\b(?:meet|call|appointment|session)\b|会议|开会",
    re.IGNORECASE,
)
OFFSET_ZONE = re.compile(r"\b(?:UTC|GMT)\s*([+-])(\d{1,2})(?::?(\d{2}))?\b", re.IGNORECASE)
IANA_ZONE = re.compile(r"\b(?:Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Europe|Indian|Pacific)/[A-Za-z_]+(?:/[A-Za-z_]+)?\b")
CLOCK = re.compile(r"(?<![\d:])(?:(?P<h12>\d{1,2})(?::(?P<m12>\d{2}))?\s*(?P<ampm>am|pm)\b|(?P<h24>\d{1,2}):(?P<m24>\d{2})(?![\d:])|(?P<period>上午|下午|中午|凌晨|晚上)?\s*(?P<zh>\d{1,2})(?:点|时)(?:(?P<zm>\d{1,2})分?|(?P<half>半))?)", re.IGNORECASE)
# A range whose meridiem appears only after the end, e.g. "3:00 - 4:00 pm".
SHARED_MERIDIEM_RANGE = re.compile(
    r"(?<![\d:/-])(?P<sh>\d{1,2})(?::(?P<sm>\d{2}))?\s*[-–]\s*(?P<eh>\d{1,2})(?::(?P<em>\d{2}))?\s*(?P<ampm>am|pm)\b",
    re.IGNORECASE,
)
WEEKDAYS = {name.lower(): index for index, name in enumerate(calendar.day_name)}
BARE_WEEKDAY = re.compile(
    r"(?<!next )(?<!this )\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b|(?<![下本这])周[一二三四五六日天]",
    re.IGNORECASE,
)
WINDOWS_ZONE_NAMES = {
    "AUS Eastern Standard Time": "Australia/Sydney",
    "China Standard Time": "Asia/Shanghai",
    "Eastern Standard Time": "America/New_York",
    "Pacific Standard Time": "America/Los_Angeles",
    "UTC": "UTC",
}


@dataclass(frozen=True)
class TimeSignal:
    due_at: datetime | None = None
    due_date: date | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    review_reasons: tuple[str, ...] = ()
    interpretation: dict = field(default_factory=dict)

    @property
    def found(self) -> bool:
        return bool(self.due_at or self.due_date or self.starts_at or self.ends_at or self.review_reasons)


def parse_structured_time(payload: dict[str, Any] | None, default_zone: str) -> TimeSignal:
    root = _structured_event_root(payload or {})
    if root is None:
        return TimeSignal()

    fallback_zone = normalized_zone_name(
        root.get("timeZone") or root.get("timezone") or root.get("time_zone") or default_zone
    )
    start, start_zone, start_reasons = _structured_value(
        root.get("start") or root.get("starts_at") or root.get("start_time"), fallback_zone
    )
    end, end_zone, end_reasons = _structured_value(
        root.get("end") or root.get("ends_at") or root.get("end_time"), start_zone or fallback_zone
    )
    reasons = list(dict.fromkeys([*start_reasons, *end_reasons]))
    source_zone = start_zone or end_zone or fallback_zone
    interpretation = {
        "source_text": "Structured calendar invitation",
        "source_timezone": source_zone,
        "timezone_basis": "structured",
        "planning_timezone": default_zone,
        "precision": "date" if isinstance(start, date) and not isinstance(start, datetime) else "instant",
    }

    if isinstance(start, date) and not isinstance(start, datetime):
        return TimeSignal(due_date=start, review_reasons=tuple(reasons), interpretation=interpretation)
    if not isinstance(start, datetime):
        return TimeSignal(review_reasons=tuple(reasons or ["missing_meeting_time"]), interpretation=interpretation)
    if not isinstance(end, datetime):
        reasons.append("missing_meeting_end")
        return TimeSignal(
            due_date=_local_date(start, default_zone),
            review_reasons=tuple(dict.fromkeys(reasons)),
            interpretation=interpretation,
        )
    if end <= start:
        reasons.append("invalid_meeting_range")
        return TimeSignal(
            due_date=_local_date(start, default_zone),
            review_reasons=tuple(dict.fromkeys(reasons)),
            interpretation=interpretation,
        )
    return TimeSignal(
        starts_at=start,
        ends_at=end,
        review_reasons=tuple(reasons),
        interpretation=interpretation,
    )


def is_meeting_text(text: str) -> bool:
    text = re.sub(r"https?://\S+", "", text)
    deadline_action = re.search(r"\b(?:submit|send|deliver|finish|complete|upload)\b.*?\b(?:by|before|due|deadline)\b|(?:提交|截止)", text, re.IGNORECASE)
    return bool(MEETING_WORD.search(text)) and not deadline_action


def parse_time_signal(text: str, default_zone: str, *, reference_at: datetime | None = None) -> TimeSignal:
    text = re.sub(r"https?://\S+", "", text)
    is_meeting = is_meeting_text(text)
    # In prose meeting ranges, "15:00-16:00" is not a negative ISO offset.
    # Preserve true ISO timestamps (with T) and their numeric offsets.
    if is_meeting:
        text = re.sub(r"(\d{4}-\d{2}-\d{2} +\d{1,2}:\d{2})-(?=\d{1,2}:\d{2}\b)", r"\1 to ", text)
    zone, source_zone, basis, reasons = source_zone_info(text, default_zone)
    matched = _date_matches(text)
    # An explicit offset names an instant; its civil date belongs to the planning zone.
    dates = list(dict.fromkeys(
        (_local_date(value, default_zone) if value.tzinfo else value.date()) if isinstance(value, datetime) else value
        for _, value in matched
    ))
    relative, relative_reasons = _relative_date(text, reference_at, zone, possessive_is_date=is_meeting)
    reasons.extend(relative_reasons)
    if date_weekday_conflict(text, default_zone, reference_at=reference_at):
        reasons.append("date_weekday_mismatch")
    if relative:
        if dates and relative not in dates:
            reasons.append("multiple_time_candidates")
        else:
            dates = dates or [relative]
    for match in ISO_DATE.finditer(text):
        try:
            date.fromisoformat(match.group())
        except ValueError:
            reasons.append("invalid_source_date")

    values = []
    occupied = [(match.start(), match.end()) for match in OFFSET_ZONE.finditer(text)]
    for match in ISO_DATETIME.finditer(text):
        occupied.append((match.start(), match.end()))
        try:
            parsed = parse_datetime(match.group())
        except ValueError:
            parsed = None
        if parsed:
            values.append((match.start(), parsed))
        else:
            reasons.append("invalid_source_date")
    clocks, clock_reasons = _clocks(text, occupied)
    reasons.extend(clock_reasons)
    if clocks:
        if len(dates) == 1:
            values.extend((position, datetime.combine(dates[0] + timedelta(days=days), clock)) for position, clock, days in clocks)
        elif not dates and not reasons:
            reasons.append("missing_meeting_date" if is_meeting else "missing_due_date")
        elif dates:
            reasons.append("multiple_time_candidates")
    if values and all(parsed.tzinfo is not None for _, parsed in values):
        reasons = [reason for reason in reasons if reason != "ambiguous_timezone"]
        source_zone, basis = str(values[0][1].tzinfo), "explicit"
    if dates:
        reasons = [reason for reason in reasons if reason != "ambiguous_relative_date"]
    if re.search(r"\bat\s+\d{1,2}\b(?!\s*(?::|am\b|pm\b))", text, re.IGNORECASE) and not values:
        reasons.append("ambiguous_clock")

    instants = []
    for _, parsed in sorted(values):
        if parsed.tzinfo is not None:
            instants.append(parsed.astimezone(dt_timezone.utc))
            # Preserve the explicit offset even when the user has another planning zone.
            if basis == "default":
                source_zone = str(parsed.tzinfo)
                basis = "explicit"
            continue
        if "ambiguous_timezone" in reasons:
            continue
        options = possible_instants(parsed, zone) if isinstance(zone, ZoneInfo) else [parsed.replace(tzinfo=zone).astimezone(dt_timezone.utc)]
        if len(options) != 1:
            reasons.append("ambiguous_local_time" if options else "nonexistent_local_time")
        else:
            instants.append(options[0])

    if not is_meeting:
        instants = list(dict.fromkeys(instants))
    unsafe = {"date_weekday_mismatch", "ambiguous_timezone", "ambiguous_local_time", "nonexistent_local_time", "multiple_time_candidates", "invalid_source_date", "ambiguous_clock", "ambiguous_relative_date", "missing_reference_time"}
    if len(instants) > (2 if is_meeting else 1):
        reasons.append("multiple_time_candidates")
    if any(reason in unsafe for reason in reasons):
        instants = []
    if is_meeting and not values and not clocks and not reasons:
        reasons.append("missing_meeting_time" if dates else "missing_meeting_date")
    if is_meeting and len(instants) == 1:
        reasons.append("missing_meeting_end")
    if is_meeting and len(instants) == 2 and instants[1] <= instants[0]:
        reasons.append("invalid_meeting_range")

    interpretation = {
        "source_text": text[:240], "source_timezone": source_zone,
        "timezone_basis": "ambiguous" if "ambiguous_timezone" in reasons else basis,
        "planning_timezone": default_zone,
        "reference_at": reference_at.isoformat() if relative and reference_at else None,
        "precision": "range" if is_meeting and len(instants) == 2 and not reasons else "instant" if instants and not is_meeting else "date" if dates else "unknown",
    }
    if is_meeting and len(instants) == 1:
        interpretation["proposed_starts_at"] = instants[0].isoformat()  # kept for the review form
    if is_meeting and len(instants) == 2 and not reasons:
        return TimeSignal(starts_at=instants[0], ends_at=instants[1], interpretation=interpretation)
    return TimeSignal(
        due_at=instants[0] if instants and not is_meeting else None,
        due_date=dates[0] if dates and (not instants or is_meeting) else None,
        review_reasons=tuple(dict.fromkeys(reasons)), interpretation=interpretation,
    )


_WEEKDAY_TOKEN = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b|(?:星期|礼拜|周)[一二三四五六日天]"
_WEEKDAY_BEFORE = re.compile(rf"(?P<weekday>{_WEEKDAY_TOKEN})[\s,，、(（)）]*$", re.IGNORECASE)
_WEEKDAY_AFTER = re.compile(rf"^[\s,，、(（)）]*(?P<weekday>{_WEEKDAY_TOKEN})", re.IGNORECASE)


def date_weekday_conflict(text, default_zone, *, reference_at=None):
    """Compare adjacent source date/weekday pairs before timezone conversion.

    Yearless Chinese dates use the message's year, never the processing clock.
    Nonadjacent weekdays may belong to another task and are not compared.
    """
    matches = _date_matches(text)
    if reference_at is not None and reference_at.tzinfo is not None:
        year = reference_at.astimezone(ZoneInfo(default_zone)).year
        for match in re.finditer(r"(?<![\d年])(?P<month>\d{1,2})月(?P<day>\d{1,2})日?", text):
            try:
                matches.append((match.group(), date(year, int(match['month']), int(match['day']))))
            except ValueError:
                pass
    for raw, value in matches:
        civil = value.date() if isinstance(value, datetime) else value
        for occurrence in re.finditer(re.escape(raw), text):
            before = _WEEKDAY_BEFORE.search(text[:occurrence.start()])
            after = _WEEKDAY_AFTER.search(text[occurrence.end():])
            for match in (before, after):
                if match is None:
                    continue
                token = match['weekday'].lower()
                weekday = ("一二三四五六日".index(token[-1].replace("天", "日"))
                           if token[-1] in "一二三四五六日天"
                           else next(index for name, index in WEEKDAYS.items() if name.startswith(token)))
                if civil.weekday() != weekday:
                    return True
    return False


def source_zone_info(text, default_zone):
    names = {name for pattern, name in ZONE_NAMES if pattern.search(text)}
    names.update(match.group() for match in IANA_ZONE.finditer(text))
    offsets = list(OFFSET_ZONE.finditer(text))
    if offsets:
        names.discard("UTC")
    ambiguous = bool(AMBIGUOUS_ZONE.search(text)) or len(names) + len(offsets) > 1
    try:
        if offsets:
            match = offsets[0]
            hours, minutes = int(match[2]), int(match[3] or 0)
            if hours > 14 or minutes > 59 or hours == 14 and minutes:
                raise ValueError("Invalid offset")
            shift = timedelta(hours=hours, minutes=minutes) * (1 if match[1] == "+" else -1)
            zone = dt_timezone(shift)
            name = str(zone)
        else:
            name = next(iter(names)) if len(names) == 1 else default_zone
            zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        zone, name, ambiguous = ZoneInfo(default_zone), None, True
    return zone, None if ambiguous else name, "explicit" if names or offsets else "default", ["ambiguous_timezone"] if ambiguous else []


def _relative_date(text, reference_at, zone, *, possessive_is_date=False):
    # "today's call" names an event, not a deadline; it can still date a meeting itself.
    possessive = "" if possessive_is_date else r"(?!['’]s\b)"
    today_word = re.search(rf"\b(today|tomorrow|day after tomorrow)\b{possessive}|后天|明天|今天|今日|月底", text, re.IGNORECASE)
    weekday = re.search(r"\b(next|this)\s+(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", text, re.IGNORECASE)
    chinese_weekday = re.search(r"(下周|本周|这周)([一二三四五六日天])", text)
    month_end = re.search(r"\bend of (?:this |the )?month\b|月底", text, re.IGNORECASE)
    bare_weekday = BARE_WEEKDAY.search(text)
    if not (today_word or weekday or chinese_weekday or month_end):
        return (None, ["ambiguous_relative_date"]) if bare_weekday else (None, [])
    if today_word and bare_weekday and not (weekday or chinese_weekday or month_end):
        # Never let "today"/"tomorrow" silently replace a weekday deadline.
        return None, ["multiple_time_candidates"]
    if reference_at is None or reference_at.tzinfo is None:
        return None, ["missing_reference_time"]
    anchor = reference_at.astimezone(zone).date()
    if month_end:
        return anchor.replace(day=calendar.monthrange(anchor.year, anchor.month)[1]), []
    if weekday or chinese_weekday:
        if weekday:
            target = WEEKDAYS[weekday[2].lower()]
            next_week = weekday[1].lower() == "next"
        else:
            target = "一二三四五六日".index(chinese_weekday[2].replace("天", "日"))
            next_week = chinese_weekday[1] == "下周"
        # "next Wednesday" means Wednesday of the next ISO week, not the nearest one.
        result = anchor - timedelta(days=anchor.weekday()) + timedelta(days=target + (7 if next_week else 0))
        return result, []
    value = today_word.group().lower()
    delta = 2 if value in {"day after tomorrow", "后天"} else 1 if value in {"tomorrow", "明天"} else 0
    return anchor + timedelta(days=delta), []


def _clocks(text, occupied):
    from datetime import time
    values, reasons = [], []
    inherited_period = None
    for match in CLOCK.finditer(text):
        if any(match.start() < end and start < match.end() for start, end in occupied):
            continue
        try:
            if match["h12"]:
                hour = int(match["h12"])
                if not 1 <= hour <= 12:
                    raise ValueError("Invalid 12-hour clock")
                hour = hour % 12 + (12 if match["ampm"].lower() == "pm" else 0)
                minute = int(match["m12"] or 0)
            elif match["h24"]:
                hour, minute = int(match["h24"]), int(match["m24"])
            else:
                hour = int(match["zh"])
                period = match["period"]
                if not period and values and re.fullmatch(r"\s*(?:到|至|[-–])\s*", text[values[-1][2]:match.start()]):
                    period = inherited_period
                if not period and hour <= 12:
                    reasons.append("ambiguous_clock")
                hour, days = _chinese_hour(period, hour)
                inherited_period = period
                minute = 30 if match["half"] else int(match["zm"] or 0)
                values.append((match.start(), time(hour, minute), match.end(), days))
                continue
            values.append((match.start(), time(hour, minute), match.end(), 0))
        except ValueError:
            reasons.append("ambiguous_clock")
    # Shared meridiem is accepted only when it forms an increasing same-day range.
    for shorthand in SHARED_MERIDIEM_RANGE.finditer(text):
        if not values or any(shorthand.start() < end and start < shorthand.end() for start, end in occupied):
            continue
        try:
            start_hour, end_hour = int(shorthand["sh"]), int(shorthand["eh"])
            if not (1 <= start_hour <= 12 and 1 <= end_hour <= 12):
                raise ValueError("Invalid 12-hour clock")
            offset = 12 if shorthand["ampm"].lower() == "pm" else 0
            end = time(end_hour % 12 + offset, int(shorthand["em"] or 0))
            start = time(start_hour % 12 + offset, int(shorthand["sm"] or 0))
            if start >= end and offset:
                # "11-12pm" and "11:30 - 1:00 pm" start before noon.
                start = start.replace(hour=start_hour % 12)
            if start >= end:
                raise ValueError("Not an increasing same-day range")
        except ValueError:
            reasons.append("ambiguous_clock")
            continue
        start_end = shorthand.end("sm") if shorthand["sm"] else shorthand.end("sh")
        # A bare "3:00" start was already read as a 24-hour clock; replace it.
        values = [value for value in values if not shorthand.start() <= value[0] < start_end]
        values.insert(0, (shorthand.start(), start, start_end, 0))
    return [(position, clock, days) for position, clock, _, days in values], reasons


def _chinese_hour(period, hour):
    """Return the 24-hour clock and day offset; 晚上12点 is that night's midnight."""
    if period == "晚上" and hour == 12:
        return 0, 1
    if period in {"下午", "晚上", "中午"} and hour < 12:
        return hour + 12, 0
    if period in {"上午", "凌晨"} and hour == 12:
        return 0, 0
    return hour, 0


def _structured_event_root(payload: dict[str, Any]) -> dict[str, Any] | None:
    candidates = [payload.get("calendar_event"), payload.get("calendarEvent"), payload.get("event"), payload]
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if any(key in candidate for key in ("start", "starts_at", "start_time")):
            return candidate
    return None


def _structured_value(value: Any, fallback_zone: str | None) -> tuple[date | datetime | None, str | None, list[str]]:
    zone_name = fallback_zone
    raw = value
    if isinstance(value, dict):
        zone_name = normalized_zone_name(
            value.get("timeZone") or value.get("timezone") or value.get("time_zone") or fallback_zone
        )
        raw = value.get("dateTime") or value.get("date_time") or value.get("datetime") or value.get("date")
    if not isinstance(raw, str) or not raw.strip():
        return None, zone_name, []

    raw = raw.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            return date.fromisoformat(raw), zone_name, []
        except ValueError:
            return None, zone_name, ["invalid_calendar_time"]
    try:
        parsed = date_parser.isoparse(raw)
    except (ValueError, OverflowError):
        return None, zone_name, ["invalid_calendar_time"]
    if parsed.tzinfo is not None:
        offset_zone = dt_timezone(parsed.utcoffset()).tzname(None)
        return parsed.astimezone(dt_timezone.utc), offset_zone, []
    try:
        zone = ZoneInfo(zone_name or "")
    except (ZoneInfoNotFoundError, ValueError):
        return parsed.date(), None, ["ambiguous_timezone"]
    possible = possible_instants(parsed, zone)
    if len(possible) == 1:
        return possible[0], zone.key, []
    return parsed.date(), zone.key, ["ambiguous_local_time" if possible else "nonexistent_local_time"]


def normalized_zone_name(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    cleaned = value.strip()
    return WINDOWS_ZONE_NAMES.get(cleaned, cleaned)


def _local_date(value: datetime, zone_name: str | None) -> date:
    if zone_name:
        try:
            return value.astimezone(ZoneInfo(zone_name)).date()
        except ZoneInfoNotFoundError:
            pass
    return value.date()


def _date_matches(text: str) -> list[tuple[str, date | datetime]]:
    found: list[tuple[int, int, str, date | datetime]] = []
    for pattern, parse in (
        (ISO_DATETIME, lambda match: parse_datetime(match.group())),
        (CHINESE_DATETIME, _parse_chinese_datetime),
        (CHINESE_TIME_BEFORE_DATE, _parse_chinese_datetime),
        (ENGLISH_TIME_BEFORE_DATE, _parse_english_clock_date),
        (ISO_TIME_BEFORE_DATE, _parse_english_clock_date),
        (ISO_DATE_AMPM, _parse_english_clock_date),
        (ENGLISH_DAY_FIRST, _parse_day_first_date),
        (ENGLISH_DATE, _parse_english_date),
        (ISO_DATE, lambda match: date.fromisoformat(match.group())),
        (CHINESE_DATE, _parse_chinese_date),
    ):
        for match in pattern.finditer(text):
            if any(match.start() < end and start < match.end() for start, end, _, _ in found):
                continue
            try:
                parsed = parse(match)
            except (ValueError, OverflowError):
                continue
            if parsed is not None:
                found.append((match.start(), match.end(), match.group(), parsed))
    return [(raw, parsed) for _, _, raw, parsed in sorted(found)]


def _parse_chinese_datetime(match: re.Match) -> datetime:
    # Only the stated civil date anchors clocks; _clocks applies 晚上12点's next-day offset.
    hour, _ = _chinese_hour(match.group("period"), int(match.group("hour")))
    minute = int(match.group("colon_minute") or match.group("point_minute") or match.group("hour_minute") or 0)
    return datetime(int(match.group("year")), int(match.group("month")), int(match.group("day")), hour, minute)


def _parse_chinese_date(match: re.Match) -> date:
    values = [int(value) for value in re.findall(r"\d+", match.group())]
    return date(*values)


def _parse_english_date(match: re.Match) -> date | datetime:
    value = re.sub(r"\bat\s+", "", match.group(), flags=re.IGNORECASE)
    parsed = date_parser.parse(value)
    return parsed if re.search(r"(?:am|pm)\b", value, re.IGNORECASE) else parsed.date()


def _parse_english_clock_date(match: re.Match) -> datetime:
    day = date_parser.parse(match.group("date")).date()
    hour = int(match.group("hour")) % 12 + (12 if match.group("ampm").lower() == "pm" else 0)
    return datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=int(match.group("minute") or 0))


def _parse_day_first_date(match: re.Match) -> date | datetime:
    day = date_parser.parse(match.group("date"), dayfirst=True).date()
    return _parse_english_clock_date(match) if match.group("ampm") else day
