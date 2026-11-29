from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.work.models import Task, TimeBlock
from tests.test_task_delete_undo import delete, undo


def test_bin_requires_login(db):
    assert APIClient().get("/api/v1/tasks/bin/").status_code in {401, 403}


def test_bin_lists_only_tasks_the_user_deleted(demo_user, api_client):
    first = Task.objects.create(user=demo_user, title="First deleted", status="todo")
    second = Task.objects.create(user=demo_user, title="Second deleted", status="completed", completed_at=timezone.now())
    Task.objects.create(user=demo_user, title="Filtered by the email rules", status="dismissed")
    Task.objects.create(user=demo_user, title="Still open", status="todo")
    other = get_user_model().objects.create_user("bin-other", password="unused-password-1")
    hidden = Task.objects.create(user=other, title="Someone else's", status="todo")
    other_client = APIClient()
    other_client.force_authenticate(other)
    delete(api_client, first)
    delete(api_client, second)
    delete(other_client, hidden)

    rows = api_client.get("/api/v1/tasks/bin/").json()
    assert [row["title"] for row in rows] == ["Second deleted", "First deleted"]
    assert all(row["deleted_at"] and row["status"] == "dismissed" for row in rows)


def test_restore_from_bin_brings_back_state_and_schedule(demo_user, api_client):
    now = timezone.now()
    task = Task.objects.create(user=demo_user, title="Plan review", status="needs_review", is_starred=True,
                               review_reasons=["ambiguous_timezone"], due_at=now + timedelta(days=1))
    TimeBlock.objects.create(user=demo_user, task=task, starts_at=now, ends_at=now + timedelta(hours=1))
    delete(api_client, task)

    response = api_client.post(f"/api/v1/tasks/{task.id}/restore/", {}, format="json")
    assert response.status_code == 200, response.data
    task.refresh_from_db()
    assert (task.status, task.is_starred, task.time_blocks.count()) == ("needs_review", True, 1)
    assert api_client.get("/api/v1/tasks/bin/").json() == []
    assert AuditEvent.objects.filter(action="task_delete_undone", entity_id=str(task.id)).exists()
    assert api_client.post(f"/api/v1/tasks/{task.id}/restore/", {}, format="json").status_code == 409


def test_bin_and_undo_cannot_both_restore(demo_user, api_client):
    task = Task.objects.create(user=demo_user, title="Once only", status="todo")
    receipt = delete(api_client, task)
    assert api_client.post(f"/api/v1/tasks/{task.id}/restore/", {}, format="json").status_code == 200
    assert undo(api_client, task, receipt).status_code == 200  # a retried undo returns the restored task
    task.refresh_from_db()
    assert task.status == "todo"


def test_restore_rejects_other_users_and_never_deleted_tasks(demo_user, api_client):
    other = get_user_model().objects.create_user("bin-owner", password="unused-password-1")
    theirs = Task.objects.create(user=other, title="Theirs", status="todo")
    other_client = APIClient()
    other_client.force_authenticate(other)
    delete(other_client, theirs)
    assert api_client.post(f"/api/v1/tasks/{theirs.id}/restore/", {}, format="json").status_code == 404
    filtered = Task.objects.create(user=demo_user, title="Filtered", status="dismissed")
    assert api_client.post(f"/api/v1/tasks/{filtered.id}/restore/", {}, format="json").status_code == 409
