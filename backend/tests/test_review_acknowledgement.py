from datetime import datetime
from zoneinfo import ZoneInfo

from apps.work.models import ProtectedTimeRule, Task

ZONE = ZoneInfo("Australia/Sydney")


def lunch_meeting(demo_user, api_client):
    ProtectedTimeRule.objects.all().delete()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=0, start_time="12:00", end_time="13:00", label="Lunch break")
    response = api_client.post("/api/v1/tasks/", {
        "title": "Lunch meeting",
        "starts_at": datetime(2026, 9, 14, 12, 0, tzinfo=ZONE).isoformat(),
        "ends_at": datetime(2026, 9, 14, 12, 30, tzinfo=ZONE).isoformat(),
    }, format="json")
    assert response.json()["review_reasons"] == ["rest_time_conflict"]
    return response.json()["id"]


def test_keep_anyway_clears_a_rest_conflict_and_survives_rechecks(demo_user, api_client):
    task_id = lunch_meeting(demo_user, api_client)
    response = api_client.post(f"/api/v1/tasks/{task_id}/acknowledge-review/")
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["review_reasons"]) == ("todo", [])

    # Choosing "Todo" or editing the title no longer brings the reminder back.
    assert api_client.patch(f"/api/v1/tasks/{task_id}/", {"status": "todo"}, format="json").json()["status"] == "todo"
    assert api_client.patch(f"/api/v1/tasks/{task_id}/", {"title": "Lunch meeting with Alex"}, format="json").json()["status"] == "todo"
    # Editing a rest rule re-checks conflicts; the accepted meeting stays accepted.
    rule = ProtectedTimeRule.objects.get(user=demo_user)
    api_client.patch(f"/api/v1/preferences/protected-time/{rule.id}/", {"label": "Lunch"}, format="json")
    assert Task.objects.get(pk=task_id).status == "todo"


def test_moving_the_meeting_reviews_the_rest_conflict_again(demo_user, api_client):
    task_id = lunch_meeting(demo_user, api_client)
    api_client.post(f"/api/v1/tasks/{task_id}/acknowledge-review/")
    moved = api_client.patch(f"/api/v1/tasks/{task_id}/", {
        "starts_at": datetime(2026, 9, 14, 12, 15, tzinfo=ZONE).isoformat(),
        "ends_at": datetime(2026, 9, 14, 12, 45, tzinfo=ZONE).isoformat(),
    }, format="json").json()
    assert (moved["status"], moved["review_reasons"]) == ("needs_review", ["rest_time_conflict"])


def test_only_acceptable_reminders_can_be_kept(demo_user, api_client):
    task = Task.objects.create(user=demo_user, title="Meeting", status="needs_review", review_reasons=["missing_meeting_end"])
    assert api_client.post(f"/api/v1/tasks/{task.id}/acknowledge-review/").status_code == 400
    mixed = Task.objects.create(user=demo_user, title="Weekly standup", status="needs_review",
                                review_reasons=["recurring_calendar_requires_review", "ambiguous_clock"])
    kept = api_client.post(f"/api/v1/tasks/{mixed.id}/acknowledge-review/").json()
    # The recurring reminder is accepted; the time still has to be confirmed.
    assert (kept["status"], kept["review_reasons"]) == ("needs_review", ["ambiguous_clock"])


def test_another_users_task_cannot_be_kept(demo_user, api_client, django_user_model):
    other = django_user_model.objects.create_user("other-ack", password="unused-test-password")
    task = Task.objects.create(user=other, title="Theirs", status="needs_review", review_reasons=["rest_time_conflict"])
    assert api_client.post(f"/api/v1/tasks/{task.id}/acknowledge-review/").status_code == 404
