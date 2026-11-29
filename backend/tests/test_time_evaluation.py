from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from apps.ai.evaluation.runner import load_cases, matches, normalized
from apps.ai.providers.gliner_text import GlinerTextExtractor
from apps.ai.providers.mock_text import MockTextExtractor
from apps.ai.schemas import ContentBundle
from apps.ai.time_extraction import parse_structured_time, parse_time_signal
from apps.work.models import ProtectedTimeRule, Task, TimeBlock
from apps.work.services.protected_time import protected_time_conflicts

FIXTURE = load_cases()
REFERENCE = datetime.fromisoformat(FIXTURE["reference_at"])


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=lambda case: case["id"])
def test_fixed_time_rules(case):
    bundle = ContentBundle("", case["text"], [], "Synthetic evaluation", reference_at=REFERENCE)
    values = MockTextExtractor().extract(bundle).tasks if case["category"] == "multiple" else [parse_time_signal(case["text"], bundle.planning_timezone, reference_at=REFERENCE)]
    assert len(values) == len(case["expected"])
    for value, expected in zip(values, case["expected"]):
        assert matches(normalized(value), expected), normalized(value)


def test_gliner_times_are_assigned_per_item_not_per_message(monkeypatch):
    text = "Submit report by Beijing time 2026-09-21T14:00. Team meeting on 2026-09-22 from 3pm to 4pm New York time. Prepare slides."
    phrases = ["Submit report", "Team meeting", "Prepare slides"]
    fake_model = MagicMock()
    fake_model.predict_entities.return_value = [{"text": phrase, "label": "task", "start": text.index(phrase), "end": text.index(phrase) + len(phrase), "score": 0.9} for phrase in phrases]
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _: fake_model)
    result = GlinerTextExtractor().extract(ContentBundle("", text, [], "Synthetic", reference_at=REFERENCE))
    assert len(result.tasks) == 3
    assert result.tasks[0].due_at == datetime(2026, 9, 21, 6, tzinfo=timezone.utc)
    assert result.tasks[0].starts_at is None
    assert result.tasks[1].due_at is None
    assert result.tasks[1].starts_at == datetime(2026, 9, 22, 19, tzinfo=timezone.utc)
    assert result.tasks[2].due_at is result.tasks[2].due_date is result.tasks[2].starts_at is None
    assert "slides" not in result.tasks[1].description


def test_duplicate_subject_does_not_double_count_time():
    text = "Please submit report by 2026-09-21T14:00+10:00."
    result = MockTextExtractor().extract(ContentBundle(text, text, [], "Synthetic"))
    assert result.tasks[0].due_at == datetime(2026, 9, 21, 4, tzinfo=timezone.utc)
    assert result.tasks[0].review_reasons == ()


def test_relative_date_does_not_depend_on_retry_clock():
    text = "Please send report tomorrow at 2pm."
    first = parse_time_signal(text, "Australia/Sydney", reference_at=REFERENCE)
    again = parse_time_signal(text, "Australia/Sydney", reference_at=REFERENCE)
    assert first == again
    assert first.interpretation["reference_at"] == REFERENCE.isoformat()
    assert "missing_reference_time" in parse_time_signal(text, "Australia/Sydney").review_reasons


@pytest.mark.parametrize("text", ["Meeting on 2026-09-21 at 25:00.", "Meeting on 2026-09-21 at 13pm.", "Meeting on 2026-09-21 from 11-1am."])
def test_invalid_or_ambiguous_clocks_are_not_scheduled(text):
    signal = parse_time_signal(text, "Australia/Sydney")
    assert signal.starts_at is None
    assert "ambiguous_clock" in signal.review_reasons


def test_iana_zone_and_repeated_deadline_have_correct_metadata():
    signal = parse_time_signal("Please send report by 2026-09-21 at 2pm America/New_York", "Australia/Sydney")
    assert signal.due_at == datetime(2026, 9, 21, 18, tzinfo=timezone.utc)
    assert signal.interpretation["source_timezone"] == "America/New_York"
    explicit = parse_time_signal("Please send report by 2026-09-21T14:00+08:00", "Australia/Sydney")
    assert explicit.interpretation["source_timezone"] == "UTC+08:00"


def test_deadlines_do_not_create_blocks_or_rest_conflicts(demo_user, api_client):
    ProtectedTimeRule.objects.filter(user=demo_user).delete()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=0, all_day=True, timezone="Australia/Sydney")
    for title in ("Report A", "Report B"):
        response = api_client.post("/api/v1/tasks/", {"title": title, "due_at": "2026-09-21T14:00:00+10:00"}, format="json")
        assert response.status_code == 201
        assert "rest_time_conflict" not in response.json()["review_reasons"]
    assert not TimeBlock.objects.filter(task__title__in=["Report A", "Report B"]).exists()
    day = api_client.get("/api/v1/tasks/today/", {"date": "2026-09-21"}).json()
    assert not day["scheduled"]


@pytest.mark.parametrize("value", ["2026-10-04T02:30", "2026-04-05T02:30"])
def test_manual_naive_dst_time_rejected(demo_user, api_client, value):
    response = api_client.post("/api/v1/tasks/", {"title": "DST deadline", "due_at": value}, format="json")
    assert response.status_code == 400


def test_manual_naive_time_uses_user_zone(demo_user, api_client):
    response = api_client.post("/api/v1/tasks/", {"title": "Local deadline", "due_at": "2026-09-21T14:00"}, format="json")
    assert response.status_code == 201
    assert response.json()["due_at"] == "2026-09-21T04:00:00Z"


def test_confirming_meeting_clears_time_uncertainty_but_keeps_rest_conflict(demo_user, api_client):
    ProtectedTimeRule.objects.filter(user=demo_user).delete()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=0, all_day=True, timezone="Australia/Sydney")
    task = Task.objects.create(user=demo_user, title="Meeting", status="needs_review", review_reasons=["missing_meeting_end"], time_interpretation={"source_timezone": "Australia/Sydney"})
    response = api_client.patch(f"/api/v1/tasks/{task.id}/", {"starts_at": "2026-09-21T14:00+10:00", "ends_at": "2026-09-21T15:00+10:00"}, format="json")
    assert response.status_code == 200
    assert response.json()["review_reasons"] == ["rest_time_conflict"]
    assert response.json()["time_interpretation"]["timezone_basis"] == "user_confirmed"


@pytest.mark.parametrize("start,end", [("bad", "2026-09-22T00:00Z"), ("2026-09-21", "2026-09-22"), ("2026-09-22T00:00Z", "2026-09-21T00:00Z")])
def test_invalid_calendar_range_returns_400_not_500(api_client, start, end):
    assert api_client.get("/api/v1/calendar/", {"start": start, "end": end}).status_code == 400


def test_completed_meeting_does_not_show_rest_warning(demo_user, api_client):
    ProtectedTimeRule.objects.filter(user=demo_user).delete()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=0, all_day=True, timezone="Australia/Sydney")
    task = Task.objects.create(user=demo_user, title="Done meeting", status="completed")
    TimeBlock.objects.create(user=demo_user, task=task, starts_at="2026-09-21T14:00+10:00", ends_at="2026-09-21T15:00+10:00")
    day = api_client.get("/api/v1/tasks/today/", {"date": "2026-09-21"}).json()
    assert day["scheduled"][0]["rest_conflict"] is False


def test_explicit_offset_disambiguates_us_and_dst_wording():
    signal = parse_time_signal("Meeting at US time 2026-09-21T14:00-04:00 to 2026-09-21T15:00-04:00", "Australia/Sydney")
    assert signal.starts_at == datetime(2026,9,21,18,tzinfo=timezone.utc)
    assert not signal.review_reasons
    assert signal.interpretation["source_timezone"] == "UTC-04:00"


def test_explicit_date_does_not_become_ambiguous_because_weekday_is_present():
    signal = parse_time_signal("Meeting Monday 2026-09-21 from 2pm to 3pm", "Australia/Sydney")
    assert signal.starts_at == datetime(2026,9,21,4,tzinfo=timezone.utc)
    assert not signal.review_reasons


@pytest.mark.parametrize("start,end", [("2026-04-04T15:15:00Z","2026-04-04T15:45:00Z"), ("2026-04-04T16:15:00Z","2026-04-04T16:45:00Z"), ("2026-10-03T15:45:00Z","2026-10-03T16:15:00Z")])
def test_rest_window_covers_both_fold_instants_and_gap(demo_user, start, end):
    ProtectedTimeRule.objects.filter(user=demo_user).delete()
    rule = ProtectedTimeRule.objects.create(user=demo_user, weekday=6, start_time="01:30", end_time="03:30", timezone="Australia/Sydney")
    assert rule in protected_time_conflicts(demo_user, datetime.fromisoformat(start.replace("Z","+00:00")), datetime.fromisoformat(end.replace("Z","+00:00")))


def test_overnight_rest_across_dst_gap(demo_user):
    ProtectedTimeRule.objects.filter(user=demo_user).delete()
    rule = ProtectedTimeRule.objects.create(user=demo_user, weekday=5, start_time="22:00", end_time="08:00", timezone="Australia/Sydney")
    assert rule in protected_time_conflicts(demo_user, datetime(2026,10,3,16,30,tzinfo=timezone.utc),datetime(2026,10,3,17,tzinfo=timezone.utc))


@pytest.mark.parametrize("status", ["todo", "needs_review", "completed"])
def test_future_meeting_is_not_floating_on_creation_day(demo_user, api_client, status):
    task = Task.objects.create(user=demo_user, title="Tomorrow meeting", status=status)
    Task.objects.filter(pk=task.pk).update(created_at=datetime(2026, 10, 4, 0, tzinfo=timezone.utc))
    TimeBlock.objects.create(user=demo_user, task=task, starts_at="2026-10-04T23:00:00Z", ends_at="2026-10-05T00:00:00Z")
    current = api_client.get("/api/v1/tasks/today/", {"date": "2026-10-04", "timezone": "Australia/Sydney"}).json()
    assert all(not current[key] for key in ("scheduled", "unscheduled", "overdue", "needs_review", "completed"))
    tomorrow = api_client.get("/api/v1/tasks/today/", {"date": "2026-10-05", "timezone": "Australia/Sydney"}).json()
    assert [block["task"] for block in tomorrow["scheduled"]] == [task.pk]


@pytest.mark.parametrize("subject", ["Report reminder", "Review report"])
@pytest.mark.parametrize("body,count", [
    ("Please submit the report by September 21, 2026 at 2pm.", 1),
    ("Please submit the report by September 21, 2026 at 2pm.\nPrepare slides.", 2),
])
def test_gliner_date_only_entities_do_not_drop_body_or_share_time(monkeypatch, body, count, subject):
    text = subject + "\n" + body
    phrase = "September 21, 2026 at 2pm"
    model = MagicMock()
    model.predict_entities.return_value = [{"text": phrase, "label": "due date", "start": text.index(phrase), "end": text.index(phrase) + len(phrase), "score": 0.9}]
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _: model)
    tasks = GlinerTextExtractor().extract(ContentBundle(subject, body, [], "Synthetic", reference_at=REFERENCE)).tasks
    assert len(tasks) == count
    assert tasks[0].due_at == datetime(2026, 9, 21, 4, tzinfo=timezone.utc)
    if count == 2:
        assert tasks[1].due_at is tasks[1].due_date is None


def test_structured_literal_offset_metadata_is_not_user_default_zone():
    signal = parse_structured_time({"start": {"dateTime": "2026-09-21T14:00:00-04:00"}, "end": {"dateTime": "2026-09-21T15:00:00-04:00"}}, "Australia/Sydney")
    assert signal.starts_at == datetime(2026, 9, 21, 18, tzinfo=timezone.utc)
    assert signal.interpretation["source_timezone"] == "UTC-04:00"
    assert signal.interpretation["planning_timezone"] == "Australia/Sydney"
    assert not signal.review_reasons


def test_incomplete_structured_offset_event_appears_on_planning_day():
    signal = parse_structured_time({"start": {"dateTime": "2026-09-21T14:00:00-04:00"}}, "Australia/Sydney")
    assert signal.due_date.isoformat() == "2026-09-22"
    assert signal.starts_at is None
    assert signal.review_reasons == ("missing_meeting_end",)


SYDNEY_REFERENCE = datetime(2026, 10, 6, 9, tzinfo=timezone.utc)  # Tuesday 2026-10-06 20:00 AEDT


@pytest.mark.parametrize("text,start,end", [
    ("Team meeting on October 7, 2026 from 3:00 - 4:00 pm", datetime(2026, 10, 7, 4, tzinfo=timezone.utc), datetime(2026, 10, 7, 5, tzinfo=timezone.utc)),
    ("Team meeting on October 7, 2026, 1:30-2:30pm", datetime(2026, 10, 7, 2, 30, tzinfo=timezone.utc), datetime(2026, 10, 7, 3, 30, tzinfo=timezone.utc)),
    ("Team meeting on October 7, 2026, 11-12pm", datetime(2026, 10, 7, 0, tzinfo=timezone.utc), datetime(2026, 10, 7, 1, tzinfo=timezone.utc)),
    ("Team meeting on October 7, 2026, 11:30 - 1:00 pm", datetime(2026, 10, 7, 0, 30, tzinfo=timezone.utc), datetime(2026, 10, 7, 2, tzinfo=timezone.utc)),
    ("Team meeting on October 7, 2026, 3-4pm", datetime(2026, 10, 7, 4, tzinfo=timezone.utc), datetime(2026, 10, 7, 5, tzinfo=timezone.utc)),
])
def test_trailing_meridiem_applies_to_range_start(text, start, end):
    signal = parse_time_signal(text, "Australia/Sydney")
    assert (signal.starts_at, signal.ends_at) == (start, end), signal
    assert not signal.review_reasons


def test_chinese_evening_twelve_is_midnight_not_noon():
    signal = parse_time_signal("会议于2026年10月7日晚上11点到12点。", "Australia/Sydney")
    assert signal.starts_at == datetime(2026, 10, 7, 12, tzinfo=timezone.utc)
    assert signal.ends_at == datetime(2026, 10, 7, 13, tzinfo=timezone.utc)
    deadline = parse_time_signal("请在2026年10月7日晚上12点前提交报告。", "Australia/Sydney")
    assert deadline.due_at == datetime(2026, 10, 7, 13, tzinfo=timezone.utc)


def test_possessive_today_does_not_override_weekday_deadline():
    signal = parse_time_signal("Following up on today's call, please submit the report by Friday.", "Australia/Sydney", reference_at=SYDNEY_REFERENCE)
    assert signal.due_date is None and signal.due_at is None
    assert signal.review_reasons


def test_today_and_bare_weekday_are_flagged_not_resolved_to_today():
    signal = parse_time_signal("Please submit the report by Friday. I will send my notes today.", "Australia/Sydney", reference_at=SYDNEY_REFERENCE)
    assert signal.due_date is None and signal.due_at is None
    assert "multiple_time_candidates" in signal.review_reasons
    assert parse_time_signal("Please send the report today.", "Australia/Sydney", reference_at=SYDNEY_REFERENCE).due_date.isoformat() == "2026-10-06"


def test_offset_datetime_date_uses_planning_zone():
    signal = parse_time_signal("Meeting at 2026-10-07T23:00:00Z", "Australia/Sydney")
    assert signal.due_date.isoformat() == "2026-10-08"
    assert "missing_meeting_end" in signal.review_reasons
