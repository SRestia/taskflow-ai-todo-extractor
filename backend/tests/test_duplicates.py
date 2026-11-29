from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from rest_framework.test import APIClient

from apps.work.models import DuplicateCandidate, Task, TimeBlock


def create_existing_meeting(user, title="Design review", start_hour=10):
    starts_at = datetime(2026, 9, 23, start_hour, 0, tzinfo=ZoneInfo("Australia/Sydney"))
    task = Task.objects.create(user=user, title=title, description="Original meeting")
    TimeBlock.objects.create(user=user, task=task, starts_at=starts_at, ends_at=starts_at + timedelta(hours=1))
    return task, starts_at


def test_similar_meeting_is_flagged_but_not_automatically_merged(demo_user, api_client):
    existing, starts_at = create_existing_meeting(demo_user)

    response = api_client.post(
        "/api/v1/tasks/",
        {
            "title": "Design review",
            "description": "Follow-up invitation",
            "starts_at": starts_at.isoformat(),
            "ends_at": (starts_at + timedelta(hours=1)).isoformat(),
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "needs_review"
    assert "possible_duplicate" in payload["review_reasons"]
    assert payload["duplicate_candidates"][0]["other_task"]["id"] == existing.id
    assert Task.objects.filter(title="Design review").count() == 2


def test_same_due_time_with_different_titles_is_not_flagged(demo_user, api_client):
    due_at = datetime(2026, 9, 23, 10, 0, tzinfo=ZoneInfo("Australia/Sydney"))
    Task.objects.create(user=demo_user, title="Submit finance report", due_at=due_at)

    response = api_client.post(
        "/api/v1/tasks/",
        {"title": "Send client proposal", "due_at": due_at.isoformat()},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["duplicate_candidates"] == []
    assert response.json()["status"] == "todo"


def test_keep_both_resolves_warning_without_deleting_either_task(demo_user, api_client):
    existing, starts_at = create_existing_meeting(demo_user)
    created = api_client.post(
        "/api/v1/tasks/",
        {"title": "Design review", "starts_at": starts_at.isoformat(), "ends_at": (starts_at + timedelta(hours=1)).isoformat()},
        format="json",
    ).json()
    match_id = created["duplicate_candidates"][0]["id"]

    response = api_client.post(
        f"/api/v1/duplicate-candidates/{match_id}/resolve/",
        {"action": "keep_both"},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["target_task"]["id"] == created["id"]
    assert Task.objects.filter(id__in=[existing.id, created["id"]]).count() == 2
    assert DuplicateCandidate.objects.get(id=match_id).status == "kept_separate"
    assert response.json()["target_task"]["status"] == "todo"


def test_use_as_update_keeps_existing_identity_and_dismisses_new_item(demo_user, api_client):
    existing, starts_at = create_existing_meeting(demo_user)
    new_start = starts_at + timedelta(hours=2)
    created = api_client.post(
        "/api/v1/tasks/",
        {
            "title": "Design review",
            "description": "The meeting was moved",
            "starts_at": new_start.isoformat(),
            "ends_at": (new_start + timedelta(hours=1)).isoformat(),
        },
        format="json",
    ).json()
    match_id = created["duplicate_candidates"][0]["id"]

    response = api_client.post(
        f"/api/v1/duplicate-candidates/{match_id}/resolve/",
        {"action": "use_as_update"},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["target_task"]["id"] == existing.id
    existing.refresh_from_db()
    assert existing.description == "The meeting was moved"
    assert existing.time_blocks.get().starts_at == new_start
    assert Task.objects.get(id=created["id"]).status == "dismissed"


def test_merge_keeps_existing_schedule_and_soft_deletes_new_item(demo_user, api_client):
    existing, starts_at = create_existing_meeting(demo_user)
    created = api_client.post(
        "/api/v1/tasks/",
        {
            "title": "Design review",
            "description": "Another invitation",
            "starts_at": starts_at.isoformat(),
            "ends_at": (starts_at + timedelta(hours=1)).isoformat(),
        },
        format="json",
    ).json()

    response = api_client.post(
        f"/api/v1/duplicate-candidates/{created['duplicate_candidates'][0]['id']}/resolve/",
        {"action": "merge"},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["target_task"]["id"] == existing.id
    existing.refresh_from_db()
    assert existing.description == "Original meeting"
    assert existing.time_blocks.get().starts_at == starts_at
    assert Task.objects.get(id=created["id"]).status == "dismissed"
