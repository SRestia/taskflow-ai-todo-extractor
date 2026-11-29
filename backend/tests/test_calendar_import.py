from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest

from apps.ai.calendar_import import extract_calendar
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle
from apps.work.models import Task, TimeBlock


def invitation(fields, component="VEVENT", method="REQUEST"):
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//TaskFlow//Synthetic tests//EN\r\nMETHOD:{method}\r\nBEGIN:{component}\r\nUID:synthetic-meeting\r\nDTSTAMP:20260901T000000Z\r\nSUMMARY:Design review\r\n{fields}\r\nEND:{component}\r\nEND:VCALENDAR\r\n"


@pytest.mark.parametrize("fields,start,end", [
    ("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z", datetime(2026,9,21,4,tzinfo=timezone.utc), datetime(2026,9,21,5,tzinfo=timezone.utc)),
    ("DTSTART;TZID=Asia/Shanghai:20260921T140000\r\nDTEND;TZID=Asia/Shanghai:20260921T150000", datetime(2026,9,21,6,tzinfo=timezone.utc), datetime(2026,9,21,7,tzinfo=timezone.utc)),
    ("DTSTART:20260921T140000\r\nDTEND:20260921T150000", datetime(2026,9,21,4,tzinfo=timezone.utc), datetime(2026,9,21,5,tzinfo=timezone.utc)),
    ("DTSTART:20260921T040000Z\r\nDURATION:PT1H", datetime(2026,9,21,4,tzinfo=timezone.utc), datetime(2026,9,21,5,tzinfo=timezone.utc)),
])
def test_calendar_times(fields, start, end):
    task = extract_calendar(invitation(fields), "Australia/Sydney").tasks[0]
    assert task.starts_at == start and task.ends_at == end
    assert task.due_at is None
    assert not task.review_reasons
    assert task.time_interpretation["uid"] == "synthetic-meeting"


def test_calendar_todo_is_deadline_not_appointment():
    task = extract_calendar(invitation("DUE:20260921T040000Z", "VTODO"), "Australia/Sydney").tasks[0]
    assert task.due_at == datetime(2026,9,21,4,tzinfo=timezone.utc)
    assert task.starts_at is None


def test_calendar_date_only_keeps_civil_date_and_exclusive_end():
    task = extract_calendar(invitation("DTSTART;VALUE=DATE:20260921\r\nDTEND;VALUE=DATE:20260922"), "America/Los_Angeles").tasks[0]
    assert task.due_date == date(2026,9,21)
    assert task.starts_at is task.due_at is None
    assert task.time_interpretation["date_end_exclusive"] == "2026-09-22"


@pytest.mark.parametrize("fields,reason", [
    ("DTSTART:20260921T040000Z", "missing_meeting_end"),
    ("DTSTART:20260921T050000Z\r\nDTEND:20260921T040000Z", "invalid_meeting_range"),
    ("DTSTART;TZID=Australia/Sydney:20261004T023000\r\nDTEND;TZID=Australia/Sydney:20261004T033000", "nonexistent_local_time"),
    ("DTSTART;TZID=Australia/Sydney:20260405T023000\r\nDTEND;TZID=Australia/Sydney:20260405T033000", "ambiguous_local_time"),
    ("DTSTART;TZID=Unknown/City:20260921T140000\r\nDTEND;TZID=Unknown/City:20260921T150000", "ambiguous_timezone"),
    ("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z\r\nRRULE:FREQ=WEEKLY", "recurring_calendar_requires_review"),
    ("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z\r\nRECURRENCE-ID:20260920T040000Z", "recurring_calendar_requires_review"),
    ("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z\r\nSEQUENCE:2", "calendar_update_requires_review"),
])
def test_unsupported_or_uncertain_invites_require_review(fields, reason):
    task = extract_calendar(invitation(fields), "Australia/Sydney").tasks[0]
    assert reason in task.review_reasons
    assert task.starts_at is task.ends_at is None


def test_cancel_is_not_applied_automatically():
    task = extract_calendar(invitation("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z", method="CANCEL"), "Australia/Sydney").tasks[0]
    assert task.review_reasons == ("calendar_update_requires_review",)
    assert task.starts_at is None


def test_folded_lines_and_multiple_events():
    text = invitation("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z\r\nDESCRIPTION:Review processing\r\n  and calendar.")
    event = "BEGIN:VTODO\r\nUID:report-2\r\nSUMMARY:Submit report\r\nDUE;VALUE=DATE:20260922\r\nEND:VTODO\r\n"
    result = extract_calendar(text.replace("END:VCALENDAR", event + "END:VCALENDAR"), "Australia/Sydney")
    assert len(result.tasks) == 2
    assert "processing and calendar" in result.tasks[0].description
    assert result.tasks[1].due_date == date(2026,9,22)


def test_calendar_router_does_not_call_model():
    text = invitation("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z")
    with patch.object(ModelRouter, "_text_extractor", side_effect=AssertionError("No model allowed")):
        result, route, provider, _ = ModelRouter().extract(ContentBundle("", text, [], "Synthetic", structured_payload={"content_format":"icalendar"}))
    assert len(result.tasks) == 1
    assert route == "calendar" and provider == "icalendar"


@pytest.mark.parametrize("text", ["not a calendar", "BEGIN:VCALENDAR\r\nEND:VCALENDAR", invitation("DTSTART:not-a-time")])
def test_invalid_calendar_fails_explicitly(text):
    with pytest.raises(ValueError):
        extract_calendar(text, "Australia/Sydney")


def test_import_api_persists_ics_and_does_not_update_existing_uid(api_client, demo_user):
    original = Task.objects.create(user=demo_user, title="Original meeting")
    text = invitation("DTSTART:20260921T040000Z\r\nDTEND:20260921T050000Z")
    response = api_client.post("/api/v1/import/text/", {"content":text, "content_format":"icalendar"}, format="json")
    assert response.status_code == 201
    assert response.json()["processing_status"] == "processed"
    assert len(response.json()["tasks"]) == 1
    changed = api_client.post("/api/v1/import/text/", {"content":text.replace("DTSTART:20260921T040000Z", "DTSTART:20260921T043000Z").replace("SUMMARY:Design review", "SUMMARY:New review\r\nSEQUENCE:1"), "content_format":"icalendar"}, format="json")
    assert changed.status_code == 201
    assert "calendar_update_requires_review" in changed.json()["tasks"][0]["review_reasons"]
    assert changed.json()["tasks"][0]["starts_at"] is None
    original.refresh_from_db()
    assert original.title == "Original meeting"
    assert TimeBlock.objects.filter(user=demo_user).count() == 1


def test_windows_tzid_maps_to_iana_zone():
    fields = "DTSTART;TZID=AUS Eastern Standard Time:20261007T150000\r\nDTEND;TZID=AUS Eastern Standard Time:20261007T160000"
    task = extract_calendar(invitation(fields), "Asia/Shanghai").tasks[0]
    assert task.starts_at == datetime(2026, 10, 7, 4, tzinfo=timezone.utc)
    assert task.ends_at == datetime(2026, 10, 7, 5, tzinfo=timezone.utc)
    assert not task.review_reasons
    assert task.time_interpretation["source_timezone"] == "Australia/Sydney"
