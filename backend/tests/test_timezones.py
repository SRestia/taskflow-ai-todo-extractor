from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from rest_framework.test import APIClient

from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle
from apps.ai.time_extraction import parse_structured_time, parse_time_signal
from apps.timezones import possible_instants, rest_boundary
from apps.work.models import ProtectedTimeRule, Task, TimeBlock
from apps.work.services.protected_time import sync_task_rest_conflict


def test_explicit_source_zone_overrides_planning_zone():
    result = parse_time_signal("Please submit at 北京时间2026年9月21日下午2点", "Australia/Sydney")
    assert result.due_at == datetime(2026, 9, 21, 6, tzinfo=timezone.utc)
    assert result.interpretation["source_timezone"] == "Asia/Shanghai"


def test_structured_calendar_time_overrides_message_body(settings):
    settings.AI_TEXT_PROVIDER = "mock"
    settings.AI_VISION_PROVIDER = "placeholder"
    bundle = ContentBundle(
        subject="Project sync",
        text="Meeting on 2026-09-21T17:00:00+10:00 to 2026-09-21T18:00:00+10:00.",
        attachments=[],
        source_label="Google Calendar",
        planning_timezone="Australia/Sydney",
        event_type="calendar_event",
        structured_payload={
            "calendar_event": {
                "start": {"dateTime": "2026-09-21T14:00:00", "timeZone": "Asia/Shanghai"},
                "end": {"dateTime": "2026-09-21T15:00:00", "timeZone": "Asia/Shanghai"},
            }
        },
    )

    result, _, _, _ = ModelRouter().extract(bundle)

    assert len(result.tasks) == 1
    assert result.tasks[0].starts_at == datetime(2026, 9, 21, 6, tzinfo=timezone.utc)
    assert result.tasks[0].ends_at == datetime(2026, 9, 21, 7, tzinfo=timezone.utc)
    assert result.tasks[0].time_interpretation["timezone_basis"] == "structured"


def test_structured_outlook_zone_and_invite_without_action_words(settings):
    settings.AI_TEXT_PROVIDER = "mock"
    settings.AI_VISION_PROVIDER = "placeholder"
    bundle = ContentBundle(
        subject="Design review",
        text="Quarterly design review.",
        attachments=[],
        source_label="Outlook",
        planning_timezone="Asia/Shanghai",
        event_type="calendar_event",
        structured_payload={
            "start": {"dateTime": "2026-10-05T09:30:00", "timeZone": "AUS Eastern Standard Time"},
            "end": {"dateTime": "2026-10-05T10:15:00", "timeZone": "AUS Eastern Standard Time"},
        },
    )

    result, _, _, _ = ModelRouter().extract(bundle)

    assert result.is_actionable is True
    assert result.tasks[0].starts_at == datetime(2026, 10, 4, 22, 30, tzinfo=timezone.utc)
    assert result.tasks[0].ends_at == datetime(2026, 10, 4, 23, 15, tzinfo=timezone.utc)
    assert result.tasks[0].time_interpretation["source_timezone"] == "Australia/Sydney"


def test_structured_calendar_dst_gap_requires_review():
    result = parse_structured_time(
        {
            "calendar_event": {
                "start": {"dateTime": "2026-10-04T02:30:00", "timeZone": "Australia/Sydney"},
                "end": {"dateTime": "2026-10-04T03:30:00", "timeZone": "Australia/Sydney"},
            }
        },
        "Australia/Sydney",
    )

    assert result.starts_at is None
    assert "nonexistent_local_time" in result.review_reasons


def test_unzoned_time_uses_planning_zone_without_review():
    result = parse_time_signal("Please submit by September 21, 2026 at 2pm", "Australia/Sydney")
    assert result.due_at == datetime(2026, 9, 21, 4, tzinfo=timezone.utc)
    assert result.review_reasons == ()
    assert result.interpretation["timezone_basis"] == "default"


def test_time_before_date_order_is_recognized():
    english = parse_time_signal("Please submit at 2pm on September 21, 2026", "Australia/Sydney")
    chinese = parse_time_signal("请于北京时间下午2点，2026年9月21日提交", "Australia/Sydney")
    day_first = parse_time_signal("Please submit on 21 September 2026 at 2pm", "Australia/Sydney")
    assert english.due_at == day_first.due_at == datetime(2026, 9, 21, 4, tzinfo=timezone.utc)
    assert chinese.due_at == datetime(2026, 9, 21, 6, tzinfo=timezone.utc)


def test_date_only_and_ambiguous_zone_stay_reviewable():
    plain = parse_time_signal("请在2026年9月21日前提交", "Australia/Sydney")
    ambiguous = parse_time_signal("Please submit at US time 2026-09-21T14:00", "Australia/Sydney")
    assert plain.due_date == date(2026, 9, 21)
    assert plain.due_at is None
    assert ambiguous.due_at is None
    assert ambiguous.due_date == date(2026, 9, 21)
    assert "ambiguous_timezone" in ambiguous.review_reasons


def test_meeting_link_does_not_turn_deadline_into_meeting():
    result = parse_time_signal(
        "Please send by 2026-09-21T14:00:00+10:00. Meeting link: https://zoom.us/j/123",
        "Australia/Sydney",
    )
    assert result.due_at == datetime(2026, 9, 21, 4, tzinfo=timezone.utc)
    assert "missing_meeting_end" not in result.review_reasons


def test_meeting_with_only_one_time_stays_on_its_date_for_review():
    result = parse_time_signal("Meeting on 2026-09-21T14:00", "Australia/Sydney")
    assert result.due_at is None
    assert result.due_date == date(2026, 9, 21)
    assert "missing_meeting_end" in result.review_reasons
    assert result.interpretation["proposed_starts_at"] == "2026-09-21T04:00:00+00:00"


def test_dst_gap_and_fold_are_not_silently_assigned():
    zone = ZoneInfo("Australia/Sydney")
    gap = datetime(2026, 10, 4, 2, 30)
    fold = datetime(2026, 4, 5, 2, 30)
    assert possible_instants(gap, zone) == []
    assert len(possible_instants(fold, zone)) == 2
    assert "nonexistent_local_time" in parse_time_signal("Please send by 2026-10-04T02:30", "Australia/Sydney").review_reasons
    assert "ambiguous_local_time" in parse_time_signal("Please send by 2026-04-05T02:30", "Australia/Sydney").review_reasons
    assert rest_boundary(gap, zone, end=False) == datetime(2026, 10, 3, 16, tzinfo=timezone.utc)


def test_switching_zone_preserves_instants_and_date_only_tasks(demo_user, api_client):
    client = api_client
    starts_at = datetime(2026, 9, 21, 4, tzinfo=timezone.utc)
    timed = Task.objects.create(user=demo_user, title="Sydney afternoon meeting")
    TimeBlock.objects.create(user=demo_user, task=timed, starts_at=starts_at, ends_at=starts_at + timedelta(hours=1))
    calendar_date = Task.objects.create(user=demo_user, title="Submit report", due_date=date(2026, 9, 21))

    sydney = client.get("/api/v1/tasks/today/", {"date": "2026-09-21", "timezone": "Australia/Sydney"}).json()
    assert timed.id in {block["task"] for block in sydney["scheduled"]}

    response = client.put("/api/v1/preferences/timezone/", {"timezone": "America/Los_Angeles"}, format="json")
    assert response.status_code == 200
    assert response.json()["rest_schedule_reset"] is True
    assert response.json()["rest_schedule_review_required"] is True
    assert not ProtectedTimeRule.objects.filter(user=demo_user, archived_at__isnull=True).exists()

    timed.refresh_from_db()
    assert timed.time_blocks.get().starts_at == starts_at
    calendar_date.refresh_from_db()
    assert calendar_date.due_date == date(2026, 9, 21)

    la_previous = client.get("/api/v1/tasks/today/", {"date": "2026-09-20", "timezone": "America/Los_Angeles"}).json()
    la_due = client.get("/api/v1/tasks/today/", {"date": "2026-09-21", "timezone": "America/Los_Angeles"}).json()
    assert timed.id in {block["task"] for block in la_previous["scheduled"]}
    assert calendar_date.id in {task["id"] for task in la_due["unscheduled"]}

    refreshed_preference = client.get("/api/v1/preferences/timezone/")
    assert refreshed_preference.json()["rest_schedule_review_required"] is True

    acknowledged = client.patch(
        "/api/v1/preferences/timezone/",
        {"acknowledge_rest_schedule": True},
        format="json",
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["rest_schedule_review_required"] is False
    assert client.get("/api/v1/preferences/timezone/").json()["rest_schedule_review_required"] is False


def test_automatic_timezone_is_off_by_default_and_can_be_enabled(demo_user, api_client):
    client = api_client

    initial = client.get("/api/v1/preferences/timezone/")
    assert initial.status_code == 200
    assert initial.json()["auto_timezone"] is False

    enabled = client.put(
        "/api/v1/preferences/timezone/",
        {"timezone": "Australia/Sydney", "auto_timezone": True},
        format="json",
    )
    assert enabled.status_code == 200
    assert enabled.json()["auto_timezone"] is True

    refreshed = client.get("/api/v1/preferences/timezone/")
    assert refreshed.json()["auto_timezone"] is True


def test_switching_zone_clears_archived_rest_conflict(demo_user, api_client):
    ProtectedTimeRule.objects.filter(user=demo_user).delete()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=0, start_time="12:00", end_time="13:00", label="Lunch")
    starts_at = datetime(2026, 9, 14, 12, tzinfo=ZoneInfo("Australia/Sydney"))
    task = Task.objects.create(user=demo_user, title="Meeting during lunch")
    TimeBlock.objects.create(user=demo_user, task=task, starts_at=starts_at, ends_at=starts_at + timedelta(minutes=30))
    sync_task_rest_conflict(task, starts_at, starts_at + timedelta(minutes=30))
    assert task.status == "needs_review"

    response = api_client.put("/api/v1/preferences/timezone/", {"timezone": "Asia/Shanghai"}, format="json")
    assert response.status_code == 200
    task.refresh_from_db()
    assert task.status == "todo"
    assert "rest_time_conflict" not in task.review_reasons


def test_manual_date_only_task_remains_on_calendar_date(demo_user, api_client):
    client = api_client
    created = client.post("/api/v1/tasks/", {"title": "Date-only report", "due_date": "2026-09-21"}, format="json")
    assert created.status_code == 201
    assert created.json()["due_at"] is None
    assert created.json()["due_date"] == "2026-09-21"

    start = datetime(2026, 9, 20, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
    end = datetime(2026, 9, 22, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
    calendar = client.get("/api/v1/calendar/", {"start": start.isoformat(), "end": end.isoformat(), "timezone": "America/Los_Angeles"}).json()
    assert created.json()["id"] in {task["id"] for task in calendar["due_tasks"]}


@pytest.mark.parametrize("text", [
    "Meeting Sunday, October 24, 2026 at 3pm to 4pm UTC",
    "Meeting 2026-10-24 Sunday 15:00-16:00 UTC",
    "2026年10月24日星期天开会，下午3点到4点",
    "10月24日星期天我们meeting吧",
])
def test_date_weekday_disagreement_requires_review(text):
    result = parse_time_signal(text, "Australia/Sydney", reference_at=datetime(2026, 10, 24, tzinfo=timezone.utc))
    assert "date_weekday_mismatch" in result.review_reasons
    assert result.starts_at is result.ends_at is result.due_at is None


@pytest.mark.parametrize("text", [
    "Meeting Saturday, October 24, 2026 at 3pm to 4pm UTC",
    "Meeting 2026-10-24 Saturday 15:00-16:00 UTC",
    "2026年10月24日星期六开会，下午3点到4点",
])
def test_matching_source_weekday_survives_planning_zone_rollover(text):
    result = parse_time_signal(text, "Australia/Sydney", reference_at=datetime(2026, 10, 24, tzinfo=timezone.utc))
    assert "date_weekday_mismatch" not in result.review_reasons


@pytest.mark.parametrize("source, expected_hour", [("UTC", 15), ("UTC+08:00", 7)])
def test_explicit_utc_meeting_range(source, expected_hour):
    result = parse_time_signal(f"Meeting 2026-10-24 15:00-16:00 {source}", "Australia/Sydney")
    assert result.starts_at == datetime(2026, 10, 24, expected_hour, tzinfo=timezone.utc)
    assert result.ends_at == datetime(2026, 10, 24, expected_hour + 1, tzinfo=timezone.utc)
    assert not result.review_reasons
