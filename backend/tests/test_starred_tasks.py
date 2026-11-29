from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.work.models import DuplicateCandidate, Task, TimeBlock
from apps.work.services.duplicates import resolve_duplicate


@pytest.mark.parametrize("status", ["todo", "needs_review", "completed"])
def test_star_is_persistent_and_does_not_change_task_schedule_or_review(demo_user, api_client, status):
    now = timezone.now()
    task = Task.objects.create(
        user=demo_user, title="Personal priority", status=status, priority="normal",
        due_at=now + timedelta(days=30), review_reasons=["ambiguous_timezone"],
        completed_at=now if status == "completed" else None,
    )
    before = {key: getattr(task, key) for key in (
        "status", "priority", "due_at", "due_date", "review_reasons", "completed_at", "user_modified",
    )}
    assert api_client.get(f"/api/v1/tasks/{task.id}/").json()["is_starred"] is False
    for starred in (True, True, False):
        response = api_client.patch(f"/api/v1/tasks/{task.id}/", {"is_starred": starred}, format="json")
        assert response.status_code == 200
        task.refresh_from_db()
        assert task.is_starred is starred
        assert api_client.get(f"/api/v1/tasks/{task.id}/").json()["is_starred"] is starred
        assert {key: getattr(task, key) for key in before} == before


def test_important_list_spans_dates_and_only_returns_owned_visible_starred_tasks(demo_user, api_client):
    now = timezone.now()
    other = get_user_model().objects.create_user(username="other-star-owner")
    expected = [
        Task.objects.create(user=demo_user, title="Past", due_at=now - timedelta(days=50), is_starred=True),
        Task.objects.create(user=demo_user, title="Future", due_at=now + timedelta(days=60), is_starred=True),
        Task.objects.create(user=demo_user, title="No date", is_starred=True),
        Task.objects.create(user=demo_user, title="Completed", status="completed", is_starred=True),
    ]
    Task.objects.create(user=other, title="Private", is_starred=True)
    Task.objects.create(user=demo_user, title="Unstarred")
    Task.objects.create(user=demo_user, title="Dismissed", status="dismissed", is_starred=True)
    response = api_client.get("/api/v1/tasks/?is_starred=true")
    assert response.status_code == 200
    assert {task["id"] for task in response.json()} == {task.id for task in expected}
    assert all(task["is_starred"] for task in response.json())
    unstarred = api_client.get("/api/v1/tasks/?is_starred=false").json()
    assert {task["title"] for task in unstarred} == {"Unstarred"}
    assert api_client.get("/api/v1/tasks/?is_starred=invalid").status_code == 400


def test_star_changes_cannot_cross_accounts(demo_user, api_client):
    other = get_user_model().objects.create_user(username="private-star-owner")
    task = Task.objects.create(user=other, title="Private")
    assert api_client.patch(f"/api/v1/tasks/{task.id}/", {"is_starred": True}, format="json").status_code == 404
    assert APIClient().patch(f"/api/v1/tasks/{task.id}/", {"is_starred": True}, format="json").status_code == 401
    task.refresh_from_db()
    assert not task.is_starred


def test_star_is_shared_with_day_list_and_calendar_and_delete_removes_it(demo_user, api_client):
    starts = timezone.now() + timedelta(hours=2)
    task = Task.objects.create(user=demo_user, title="Meeting", is_starred=True)
    TimeBlock.objects.create(user=demo_user, task=task, starts_at=starts, ends_at=starts + timedelta(hours=1))
    day = timezone.localtime(starts, timezone.get_fixed_timezone(0)).date().isoformat()
    response = api_client.get("/api/v1/tasks/today/", {"date": day, "timezone": "UTC"})
    assert next(block for block in response.json()["scheduled"] if block["task"] == task.id)["task_is_starred"] is True
    calendar = api_client.get("/api/v1/calendar/", {
        "start": starts.isoformat(), "end": (starts + timedelta(days=1)).isoformat(), "timezone": "UTC",
    }).json()
    assert calendar["time_blocks"][0]["task_is_starred"] is True
    api_client.patch(f"/api/v1/tasks/{task.id}/", {"status": "dismissed"}, format="json")
    assert api_client.get("/api/v1/tasks/?is_starred=true").json() == []


@pytest.mark.parametrize("action", ["merge", "use_as_update"])
def test_duplicate_resolution_keeps_the_users_star(demo_user, action):
    source = Task.objects.create(user=demo_user, title="Starred duplicate", is_starred=True)
    target = Task.objects.create(user=demo_user, title="Retained task")
    match = DuplicateCandidate.objects.create(user=demo_user, task=source, candidate_task=target, score="0.900")
    retained = resolve_duplicate(match, action, user_id=demo_user.id, target_task_id=target.id)
    assert retained.is_starred is True
    source.refresh_from_db()
    assert source.merged_into_id == retained.id


def test_create_and_edit_can_set_star_alongside_task_content(demo_user, api_client):
    response = api_client.post("/api/v1/tasks/", {"title": "Important draft", "is_starred": True}, format="json")
    assert response.status_code == 201
    task_id = response.json()["id"]
    response = api_client.patch(f"/api/v1/tasks/{task_id}/", {"title": "Updated draft", "is_starred": False}, format="json")
    assert response.status_code == 200
    assert response.json()["title"] == "Updated draft"
    assert response.json()["is_starred"] is False
