from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.integrations.models import Provider, SourceConnection
from apps.work.models import CalendarEvent, ProtectedTimeRule, Task, TimeBlock


def test_health_checks_database(db):
    response = APIClient().get("/api/health/")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_connections_api_includes_zoom_placeholder(demo_connections, api_client):
    response = api_client.get("/api/v1/connections/")
    assert response.status_code == 200
    providers = {item["provider"] for item in response.json()}
    assert {"gmail", "outlook", "teams", "slack", "zoom"}.issubset(providers)


def test_oauth_start_reports_missing_provider_settings(demo_connections, api_client):
    gmail = next(item for item in demo_connections if item.provider == Provider.GMAIL)
    response = api_client.post(f"/api/v1/connections/{gmail.id}/oauth/start/", {}, format="json")

    assert response.status_code == 400
    assert response.json()["configured"] is False
    assert "GOOGLE_OAUTH_CLIENT_ID" in response.json()["missing_settings"]
    gmail.refresh_from_db()
    assert gmail.status == "error"


def test_oauth_start_returns_authorization_url_when_configured(settings, demo_connections, api_client):
    from cryptography.fernet import Fernet
    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.SOURCE_OAUTH_REDIRECT_URI = "https://testserver/api/v1/oauth/gmail/callback/"
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-id"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "client-secret"
    gmail = next(item for item in demo_connections if item.provider == Provider.GMAIL)

    response = api_client.post(f"/api/v1/connections/{gmail.id}/oauth/start/", {}, format="json")

    assert response.status_code == 200
    payload = response.json()
    assert payload["configured"] is True
    assert payload["authorization_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "client_id=client-id" in payload["authorization_url"]


def test_zoom_placeholder_cannot_mock_sync_or_connect(demo_connections, api_client):
    zoom = next(item for item in demo_connections if item.provider == Provider.ZOOM)
    client = api_client

    connect_response = client.post(f"/api/v1/connections/{zoom.id}/mock-connect/", {}, format="json")
    sync_response = client.post(f"/api/v1/connections/{zoom.id}/mock-sync/", {}, format="json")

    assert connect_response.status_code == 400
    assert sync_response.status_code == 400


def test_tasks_filter_by_priority(settings, demo_connections, api_client):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    connection = next(item for item in demo_connections if item.provider == Provider.OUTLOOK)
    response = api_client.post(f"/api/v1/connections/{connection.id}/mock-sync/", {}, format="json")
    assert response.status_code == 200

    # High is computed from time remaining, not the demo's stored importance.
    Task.objects.filter(user=connection.user).update(priority="normal", due_at=timezone.now() + timedelta(hours=48), due_date=None)

    tasks_response = api_client.get("/api/v1/tasks/?priority=high")
    assert tasks_response.status_code == 200
    assert len(tasks_response.json()) == 1


def test_calendar_api_returns_events_and_time_blocks(settings, demo_user, demo_connections, api_client):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    connection = next(item for item in demo_connections if item.provider == Provider.GMAIL)
    api_client.post(f"/api/v1/connections/{connection.id}/mock-sync/", {}, format="json")
    starts_at = timezone.now() + timedelta(hours=2)
    CalendarEvent.objects.create(user=demo_user, title="Demo meeting", starts_at=starts_at, ends_at=starts_at + timedelta(hours=1))
    scheduled_task = Task.objects.create(user=demo_user, title="Visible scheduled task")
    TimeBlock.objects.create(user=demo_user, task=scheduled_task, starts_at=starts_at, ends_at=starts_at + timedelta(hours=1))
    dismissed_task = Task.objects.create(user=demo_user, title="Hidden dismissed task", status="dismissed", due_at=starts_at)
    TimeBlock.objects.create(user=demo_user, task=dismissed_task, starts_at=starts_at, ends_at=starts_at + timedelta(hours=1))

    response = api_client.get("/api/v1/calendar/")
    assert response.status_code == 200
    assert response.json()["events"]
    assert response.json()["time_blocks"]
    assert "Hidden dismissed task" not in {item["title"] for item in response.json()["time_blocks"]}

    task_payload = next(item for item in api_client.get("/api/v1/tasks/").json() if item["id"] == scheduled_task.id)
    assert task_payload["starts_at"] == starts_at.isoformat().replace("+00:00", "Z")
    assert task_payload["ends_at"] == (starts_at + timedelta(hours=1)).isoformat().replace("+00:00", "Z")


def test_today_tasks_api_groups_selected_day_work(demo_user, api_client, monkeypatch):
    now = datetime(2026, 10, 6, 12, 0, tzinfo=ZoneInfo("UTC"))
    monkeypatch.setattr(timezone, "now", lambda: now)
    scheduled_task = Task.objects.create(user=demo_user, title="Scheduled task", due_at=now + timedelta(hours=3))
    due_today_task = Task.objects.create(user=demo_user, title="Due today task", due_at=now + timedelta(hours=4))
    floating_task = Task.objects.create(user=demo_user, title="Floating task")
    overdue_task = Task.objects.create(user=demo_user, title="Overdue task", due_at=now - timedelta(hours=1))
    older_task = Task.objects.create(user=demo_user, title="Older unfinished task", due_at=now - timedelta(days=1))
    review_task = Task.objects.create(user=demo_user, title="Review unclear task", status="needs_review")
    done_task = Task.objects.create(user=demo_user, title="Done task", status="completed", due_at=now, completed_at=now)
    Task.objects.create(user=demo_user, title="Dismissed task", status="dismissed", due_at=now)
    TimeBlock.objects.create(
        user=demo_user,
        task=scheduled_task,
        starts_at=now + timedelta(hours=2),
        ends_at=now + timedelta(hours=3),
    )

    response = api_client.get(f"/api/v1/tasks/today/?date={now.date().isoformat()}&timezone=UTC")

    assert response.status_code == 200
    payload = response.json()
    assert payload["date"] == now.date().isoformat()
    assert [item["title"] for item in payload["scheduled"]] == [scheduled_task.title]
    assert [item["title"] for item in payload["overdue"]] == [overdue_task.title]
    assert [item["title"] for item in payload["needs_review"]] == [review_task.title]
    assert [item["title"] for item in payload["unscheduled"]] == [due_today_task.title, floating_task.title]
    assert [item["title"] for item in payload["completed"]] == [done_task.title]
    assert older_task.title not in {item["title"] for group in payload.values() if isinstance(group, list) for item in group}


def test_completed_task_stays_on_its_due_day_not_completion_day(demo_user, api_client):
    local_zone = ZoneInfo("Australia/Sydney")
    due_at = datetime(2026, 9, 12, 10, 0, tzinfo=local_zone)
    completed_at = datetime(2026, 9, 13, 14, 0, tzinfo=local_zone)
    task = Task.objects.create(
        user=demo_user,
        title="Completed on a later day",
        status="completed",
        due_at=due_at,
        completed_at=completed_at,
    )

    completion_day = api_client.get("/api/v1/tasks/today/?date=2026-09-13&timezone=Australia%2FSydney").json()
    due_day = api_client.get("/api/v1/tasks/today/?date=2026-09-12&timezone=Australia%2FSydney").json()

    assert task.id not in {item["id"] for item in completion_day["completed"]}
    assert task.id in {item["id"] for item in due_day["completed"]}


def test_completed_scheduled_task_stays_on_its_time_block_day(demo_user, api_client):
    local_zone = ZoneInfo("Australia/Sydney")
    starts_at = datetime(2026, 9, 12, 10, 0, tzinfo=local_zone)
    task = Task.objects.create(user=demo_user, title="Completed scheduled task", status="completed", completed_at=timezone.now())
    block = TimeBlock.objects.create(user=demo_user, task=task, starts_at=starts_at, ends_at=starts_at + timedelta(hours=1))

    payload = api_client.get("/api/v1/tasks/today/?date=2026-09-12&timezone=Australia%2FSydney").json()

    assert block.id in {item["id"] for item in payload["scheduled"]}
    assert task.id not in {item["id"] for item in payload["completed"]}


def test_task_status_can_toggle_completed_back_to_todo(demo_user, api_client):
    task = Task.objects.create(user=demo_user, title="Toggle me")
    client = api_client

    completed_response = client.patch(f"/api/v1/tasks/{task.id}/", {"status": "completed"}, format="json")
    assert completed_response.status_code == 200
    assert completed_response.json()["status"] == "completed"
    assert completed_response.json()["completed_at"] is not None

    todo_response = client.patch(f"/api/v1/tasks/{task.id}/", {"status": "todo"}, format="json")
    assert todo_response.status_code == 200
    assert todo_response.json()["status"] == "todo"
    assert todo_response.json()["completed_at"] is None


def test_resending_completed_keeps_original_completion_time(demo_user, api_client):
    finished = timezone.now() - timedelta(days=3)
    task = Task.objects.create(user=demo_user, title="Finished", status="completed", completed_at=finished)
    response = api_client.patch(f"/api/v1/tasks/{task.id}/", {"status": "completed", "title": "Finished report"}, format="json")
    assert response.status_code == 200
    task.refresh_from_db()
    assert task.completed_at == finished


def test_reading_protected_time_does_not_touch_tasks(demo_user, api_client):
    start = timezone.now().replace(hour=12, minute=15, second=0, microsecond=0)
    task = Task.objects.create(user=demo_user, title="Dismissed lunch call", status="dismissed")
    TimeBlock.objects.create(user=demo_user, task=task, starts_at=start, ends_at=start + timedelta(minutes=30))
    before = Task.objects.get(pk=task.pk).updated_at
    assert api_client.get("/api/v1/preferences/protected-time/").status_code == 200
    assert Task.objects.get(pk=task.pk).updated_at == before


def test_task_api_can_create_manual_deadline_without_time_block(demo_user, api_client):
    due_at = timezone.now() + timedelta(hours=2)
    response = api_client.post(
        "/api/v1/tasks/",
        {
            "title": "Manual task",
            "description": "Created from the day list",
            "priority": "high",
            "due_at": due_at.isoformat(),
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["title"] == "Manual task"
    assert payload["created_by_ai"] is False

    calendar_response = api_client.get(
        "/api/v1/calendar/",
        {"start": (due_at - timedelta(days=1)).isoformat(), "end": (due_at + timedelta(days=1)).isoformat()},
    )
    calendar_payload = calendar_response.json()
    assert "Manual task" in {item["title"] for item in calendar_payload["due_tasks"]}
    assert "Manual task" not in {item["title"] for item in calendar_payload["time_blocks"]}


def test_task_api_uses_explicit_time_block_without_inventing_due_time(demo_user, api_client):
    starts_at = timezone.now() + timedelta(hours=2)
    ends_at = starts_at + timedelta(minutes=45)
    response = api_client.post(
        "/api/v1/tasks/",
        {
            "title": "Scheduled meeting",
            "starts_at": starts_at.isoformat(),
            "ends_at": ends_at.isoformat(),
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["due_at"] is None
    block = TimeBlock.objects.get(task__title="Scheduled meeting")
    assert block.starts_at == starts_at
    assert block.ends_at == ends_at


def test_protected_time_api_returns_weekly_defaults(demo_user, api_client):
    response = api_client.get("/api/v1/preferences/protected-time/")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 8
    assert any(item["weekday"] == 0 and item["start_time"].startswith("22:00") and item["end_time"].startswith("08:00") for item in payload)
    assert any(item["weekday"] == 6 and item["all_day"] for item in payload)


def test_task_in_protected_time_is_created_for_review(demo_user, api_client):
    ProtectedTimeRule.objects.all().delete()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=0, start_time="12:00", end_time="13:00", label="Lunch break")
    local_zone = ZoneInfo("Australia/Sydney")
    starts_at = datetime(2026, 9, 14, 12, 0, tzinfo=local_zone)
    ends_at = datetime(2026, 9, 14, 12, 30, tzinfo=local_zone)

    response = api_client.post(
        "/api/v1/tasks/",
        {"title": "Lunch meeting", "starts_at": starts_at.isoformat(), "ends_at": ends_at.isoformat()},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["status"] == "needs_review"
    assert response.json()["review_reasons"] == ["rest_time_conflict"]
    block = api_client.get(
        "/api/v1/calendar/",
        {
            "start": datetime(2026, 9, 14, 0, 0, tzinfo=local_zone).isoformat(),
            "end": datetime(2026, 9, 15, 0, 0, tzinfo=local_zone).isoformat(),
            "timezone": "Australia/Sydney",
        },
    ).json()["time_blocks"][0]
    assert block["rest_conflict"] is True
    assert block["rest_conflict_labels"] == ["Lunch break"]


def test_overnight_protected_time_covers_next_morning(demo_user, api_client):
    ProtectedTimeRule.objects.all().delete()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=0, start_time="22:00", end_time="08:00", label="Sleep")
    local_zone = ZoneInfo("Australia/Sydney")
    starts_at = datetime(2026, 9, 15, 7, 0, tzinfo=local_zone)
    ends_at = datetime(2026, 9, 15, 7, 30, tzinfo=local_zone)

    response = api_client.post(
        "/api/v1/tasks/",
        {"title": "Early meeting", "starts_at": starts_at.isoformat(), "ends_at": ends_at.isoformat()},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["status"] == "needs_review"
    assert response.json()["review_reasons"] == ["rest_time_conflict"]


def test_text_import_api_creates_tasks(settings, demo_user, api_client):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    meeting_url = "https://uni-sydney.zoom.us/j/88950008563"
    response = api_client.post(
        "/api/v1/import/text/",
        {
            "source_type": "email",
            "subject": "Budget follow-up",
            "content": f"Please send the revised budget by 2026-09-01T10:00:00+00:00. This is urgent. Meeting link: {meeting_url}",
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["processing_status"] == "processed"
    assert len(payload["tasks"]) == 1
    assert payload["tasks"][0]["title"] == "Budget follow-up"
    assert payload["tasks"][0]["priority"] == "urgent"
    assert payload["tasks"][0]["source"]["provider"] == "gmail"
    assert payload["tasks"][0]["meeting_url"] == meeting_url

    detail_response = api_client.get(f"/api/v1/imports/{payload['raw_item_id']}/")
    assert detail_response.status_code == 200
    assert detail_response.json()["tasks"][0]["title"] == "Budget follow-up"
    assert detail_response.json()["tasks"][0]["meeting_url"] == meeting_url

    calendar_response = api_client.get(
        "/api/v1/calendar/",
        {"start": "2026-08-31T00:00:00+00:00", "end": "2026-09-02T00:00:00+00:00"},
    )
    calendar_payload = calendar_response.json()
    assert meeting_url in {item["meeting_url"] for item in calendar_payload["due_tasks"]}
    assert calendar_payload["time_blocks"] == []


def test_text_import_uses_explicit_meeting_range(settings, demo_user, api_client):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    response = api_client.post(
        "/api/v1/import/text/",
        {
            "source_type": "meeting",
            "subject": "Planning meeting",
            "content": (
                "Please attend the meeting from 2026-09-21T13:00:00+10:00 "
                "to 2026-09-21T14:30:00+10:00."
            ),
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["tasks"][0]["due_at"] is None
    block = TimeBlock.objects.get(task_id=payload["tasks"][0]["id"])
    assert block.starts_at == datetime(2026, 9, 21, 13, 0, tzinfo=ZoneInfo("Australia/Sydney"))
    assert block.ends_at == datetime(2026, 9, 21, 14, 30, tzinfo=ZoneInfo("Australia/Sydney"))


def test_text_import_api_queues_processing_when_celery_is_async(settings, transactional_db, demo_user, monkeypatch, api_client):
    settings.CELERY_TASK_ALWAYS_EAGER = False
    queued_ids = []

    def fake_delay(raw_item_id, user_id):
        queued_ids.append((raw_item_id, user_id))

    monkeypatch.setattr("apps.inbox.tasks.process_raw_item_task.delay", fake_delay)

    response = api_client.post(
        "/api/v1/import/text/",
        {
            "source_type": "chat",
            "subject": "Launch follow-up",
            "content": "Please prepare the launch checklist by 2026-09-02T11:00:00+00:00.",
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["processing_status"] == "queued"
    assert payload["tasks"] == []
    assert queued_ids == [(payload["raw_item_id"], demo_user.id)]

    detail_response = api_client.get(f"/api/v1/imports/{payload['raw_item_id']}/")
    assert detail_response.status_code == 200
    assert detail_response.json()["processing_status"] == "queued"


def test_seed_demo_is_idempotent(settings, db):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    call_command("seed_demo")
    call_command("seed_demo")

    assert SourceConnection.objects.count() == 5
    assert Task.objects.count() == 10
    assert Task.objects.filter(status="completed").count() == 2


def test_editing_title_does_not_clear_timezone_warning(demo_user, api_client):
    task = Task.objects.create(
        user=demo_user,
        title="Client meeting",
        status="needs_review",
        review_reasons=["ambiguous_timezone"],
        created_by_ai=True,
    )

    response = api_client.patch(
        f"/api/v1/tasks/{task.id}/",
        {
            "title": "Updated client meeting",
        },
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "needs_review"
    assert response.json()["review_reasons"] == ["ambiguous_timezone"]
    assert response.json()["user_modified"] is True


def test_editing_due_time_clears_timezone_warning(demo_user, api_client):
    task = Task.objects.create(
        user=demo_user,
        title="Client meeting",
        status="needs_review",
        review_reasons=["ambiguous_timezone"],
        created_by_ai=True,
    )

    response = api_client.patch(
        f"/api/v1/tasks/{task.id}/",
        {
            "due_at": "2026-10-06T10:00:00+11:00",
        },
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "todo"
    assert response.json()["review_reasons"] == []
    assert response.json()["user_modified"] is True
