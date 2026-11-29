from datetime import datetime, timedelta, timezone as dt_timezone

import pytest
from django.core import signing
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.inbox.models import RawItem
from apps.integrations.services import ensure_user_connections
from apps.work.models import DuplicateCandidate, Task, TaskEvidence, TimeBlock
from apps.work.services.duplicates import detect_duplicate_candidates, resolve_duplicate


def delete(client, task):
    response = client.post(f"/api/v1/tasks/{task.id}/delete/", {}, format="json")
    assert response.status_code == 200, response.data
    assert response.json()["task"]["status"] == "dismissed"
    return response.json()["undo_token"]


def undo(client, task, receipt):
    return client.post(f"/api/v1/tasks/{task.id}/undo-delete/", {"undo_token": receipt}, format="json")


@pytest.mark.parametrize("restore_route", ["undo", "bin"])
@pytest.mark.parametrize("status", ["todo", "needs_review", "completed"])
def test_undo_restores_original_state_evidence_schedule_and_visibility(demo_user, api_client, status, restore_route):
    # Monday at 02:00 in Sydney: deliberately inside protected rest time.
    now = datetime(2026, 10, 25, 15, tzinfo=dt_timezone.utc)
    task = Task.objects.create(
        user=demo_user, title="Submit report", description="Original description", status=status,
        is_starred=True, due_at=now + timedelta(hours=3), assignee="Alex", priority="high",
        completed_at=now - timedelta(days=5) if status == "completed" else None,
        review_reasons=["ambiguous_timezone"] if status == "needs_review" else [],
        time_interpretation={"timezone_basis": "source_explicit"},
    )
    block = TimeBlock.objects.create(user=demo_user, task=task, starts_at=now, ends_at=now + timedelta(hours=1))
    raw = RawItem.objects.create(
        connection=ensure_user_connections(demo_user)[0], event_id="undo-source", external_id="undo-source",
        event_type="message", subject="Source", text="Please submit report.", occurred_at=now, content_hash="a" * 64,
    )
    evidence = TaskEvidence.objects.create(task=task, raw_item=raw, excerpt=raw.text, source_label="Email")
    before = api_client.get(f"/api/v1/tasks/{task.id}/").json()
    receipt = delete(api_client, task)
    assert api_client.get("/api/v1/tasks/?is_starred=true").json() == []
    calendar_params = {"start": now.isoformat(), "end": (now + timedelta(days=1)).isoformat(), "timezone": "UTC"}
    assert api_client.get("/api/v1/calendar/", calendar_params).json()["time_blocks"] == []
    response = (undo(api_client, task, receipt) if restore_route == "undo"
                else api_client.post(f"/api/v1/tasks/{task.id}/restore/", {}, format="json"))
    assert response.status_code == 200
    after = response.json()
    for key in ("id", "title", "description", "status", "is_starred", "due_at", "due_date", "starts_at", "ends_at",
                "assignee", "priority", "completed_at", "review_reasons", "time_interpretation", "user_modified", "evidence"):
        assert after[key] == before[key], key
    assert TaskEvidence.objects.get(pk=evidence.pk).raw_item_id == raw.id
    assert task.time_blocks.get().pk == block.pk
    assert api_client.get("/api/v1/tasks/?is_starred=true").json()[0]["id"] == task.pk
    assert api_client.get("/api/v1/calendar/", calendar_params).json()["time_blocks"][0]["task"] == task.pk
    day = api_client.get("/api/v1/tasks/today/", {"date": now.date().isoformat(), "timezone": "UTC"}).json()
    assert day["scheduled"][0]["task"] == task.pk


def test_legacy_completed_task_keeps_its_frozen_priority_reference(demo_user, api_client):
    task = Task.objects.create(user=demo_user, title="Legacy completed", status="completed", due_at=timezone.now() + timedelta(days=10))
    Task.objects.filter(pk=task.pk).update(updated_at=timezone.now() - timedelta(days=7))
    task.refresh_from_db()
    original_updated = task.updated_at
    receipt = delete(api_client, task)
    assert undo(api_client, task, receipt).status_code == 200
    task.refresh_from_db()
    assert task.completed_at is None
    assert task.updated_at == original_updated


def test_undo_preserves_manually_selected_review_status(demo_user, api_client):
    task = Task.objects.create(user=demo_user, title="Manual review", status="needs_review")
    receipt = delete(api_client, task)
    assert undo(api_client, task, receipt).json()["status"] == "needs_review"


def test_consecutive_deletes_undo_independently_and_retry_is_idempotent(demo_user, api_client):
    first = Task.objects.create(user=demo_user, title="First action")
    second = Task.objects.create(user=demo_user, title="Different second action")
    first_receipt, second_receipt = delete(api_client, first), delete(api_client, second)
    assert undo(api_client, first, second_receipt).status_code == 404
    assert undo(api_client, second, second_receipt).status_code == 200
    assert undo(api_client, first, first_receipt).status_code == 200
    assert undo(api_client, first, first_receipt).status_code == 200
    assert AuditEvent.objects.filter(action="task_delete_undone").count() == 2
    newer_receipt = delete(api_client, first)
    assert undo(api_client, first, first_receipt).status_code == 409
    assert undo(api_client, first, newer_receipt).status_code == 200


@pytest.mark.parametrize("change", [{"title": "Edited elsewhere"}, {"is_starred": True}, {"status": "todo"}])
def test_stale_undo_cannot_overwrite_later_changes(demo_user, api_client, change):
    task = Task.objects.create(user=demo_user, title="Original")
    receipt = delete(api_client, task)
    response = api_client.patch(f"/api/v1/tasks/{task.id}/", change, format="json")
    assert response.status_code == 200
    assert undo(api_client, task, receipt).status_code == 409
    task.refresh_from_db()
    assert all(getattr(task, key) == value for key, value in change.items())


def test_undo_is_owned_authenticated_signed_and_csrf_protected(demo_user, api_client, django_user_model):
    task = Task.objects.create(user=demo_user, title="Private")
    receipt = delete(api_client, task)
    outsider = APIClient()
    outsider.force_authenticate(user=django_user_model.objects.create_user(username="other-undo-owner"))
    assert outsider.post(f"/api/v1/tasks/{task.id}/delete/").status_code == 404
    assert undo(outsider, task, receipt).status_code == 404
    assert undo(APIClient(), task, receipt).status_code == 401
    assert APIClient().post(f"/api/v1/tasks/{task.id}/delete/").status_code == 401
    assert undo(api_client, task, receipt + "tampered").status_code == 400
    assert undo(api_client, task, None).status_code == 400
    csrf_client = APIClient(enforce_csrf_checks=True)
    csrf_client.force_login(demo_user)
    assert undo(csrf_client, task, receipt).status_code == 403
    assert csrf_client.post(f"/api/v1/tasks/{task.id}/delete/").status_code == 403
    assert undo(api_client, task, receipt).status_code == 200


def test_expired_receipt_does_not_restore_task(demo_user, api_client, monkeypatch):
    task = Task.objects.create(user=demo_user, title="Expired")
    receipt = delete(api_client, task)
    with monkeypatch.context() as patch:
        patch.setattr(signing.time, "time", lambda: timezone.now().timestamp() + 86401)
        assert undo(api_client, task, receipt).status_code == 400
    task.refresh_from_db()
    assert task.status == "dismissed"


def test_duplicate_questions_return_without_undoing_a_keep_both_decision(demo_user, api_client):
    first = Task.objects.create(user=demo_user, title="Submit budget report", due_date="2026-10-25")
    second = Task.objects.create(user=demo_user, title="Submit budget report", due_date="2026-10-25")
    pair = detect_duplicate_candidates(first)[0]
    receipt = delete(api_client, first)
    second.refresh_from_db()
    assert second.status == "todo"
    assert undo(api_client, first, receipt).status_code == 200
    pair.refresh_from_db()
    second.refresh_from_db()
    assert pair.status == "pending" and "possible_duplicate" in second.review_reasons
    resolve_duplicate(pair, "keep_both", user_id=demo_user.id)
    receipt = delete(api_client, first)
    assert undo(api_client, first, receipt).status_code == 200
    pair.refresh_from_db()
    assert pair.status == "kept_separate"


@pytest.mark.parametrize("restore_order", [(0, 1), (1, 0)])
def test_two_deleted_duplicates_can_be_restored_in_either_order(demo_user, api_client, restore_order):
    tasks = [Task.objects.create(user=demo_user, title="Submit same report", due_date="2026-10-25") for _ in range(2)]
    pair = detect_duplicate_candidates(tasks[0])[0]
    receipts = [delete(api_client, task) for task in tasks]
    for index in restore_order:
        assert undo(api_client, tasks[index], receipts[index]).status_code == 200
    pair.refresh_from_db()
    assert pair.status == "pending"


def test_deleted_and_merged_tasks_cannot_start_a_new_undo(demo_user, api_client):
    target = Task.objects.create(user=demo_user, title="Retained")
    merged = Task.objects.create(user=demo_user, title="Merged", status="dismissed", merged_into=target)
    assert api_client.post(f"/api/v1/tasks/{merged.id}/delete/").status_code == 409
    receipt = delete(api_client, target)
    assert api_client.post(f"/api/v1/tasks/{target.id}/delete/").status_code == 409
    assert undo(api_client, target, receipt).status_code == 200


@pytest.mark.parametrize("due_date", [None, "2026-10-25"])
def test_undo_preserves_date_only_and_undated_tasks(demo_user, api_client, due_date):
    task = Task.objects.create(user=demo_user, title="Review notes", due_date=due_date)
    receipt = delete(api_client, task)
    response = undo(api_client, task, receipt)
    assert response.status_code == 200
    assert response.json()["due_date"] == due_date
    assert response.json()["due_at"] is None
    assert response.json()["starts_at"] is response.json()["ends_at"] is None


def test_undo_restores_known_duplicates_outside_discovery_window(demo_user, api_client):
    first, second = [Task.objects.create(user=demo_user, title="Old budget report", due_date="2026-10-25") for _ in range(2)]
    pair = detect_duplicate_candidates(first)[0]
    Task.objects.bulk_create([Task(user=demo_user, title=f"Unrelated item {index}") for index in range(205)])
    receipts = [delete(api_client, task) for task in (first, second)]
    assert undo(api_client, first, receipts[0]).status_code == 200
    assert undo(api_client, second, receipts[1]).status_code == 200
    pair.refresh_from_db()
    first.refresh_from_db()
    second.refresh_from_db()
    assert pair.status == "pending"
    assert "possible_duplicate" in first.review_reasons
    assert "possible_duplicate" in second.review_reasons


@pytest.mark.django_db(transaction=True)
def test_concurrent_undo_is_idempotent(django_user_model):
    from tests.test_duplicate_resolution import race
    from apps.work.services.deletion import delete_task, undo_task_deletion

    user = django_user_model.objects.create_user(username="concurrent-undo")
    task = Task.objects.create(user=user, title="Concurrent restore")
    _, receipt = delete_task(task_id=task.id, user_id=user.id)
    results = race([lambda: undo_task_deletion(task_id=task.id, user_id=user.id, receipt=receipt) for _ in range(2)])
    assert all(result.id == task.id and result.status == "todo" for result in results)
    assert AuditEvent.objects.filter(action="task_delete_undone", entity_id=str(task.id)).count() == 1



def test_restore_preserves_existing_time_review_reasons(demo_user, api_client):
    task = Task.objects.create(user=demo_user, title="Review saved warning", status="needs_review",
                               review_reasons=["rest_time_conflict", "ambiguous_timezone"])
    receipt = delete(api_client, task)
    restored = undo(api_client, task, receipt)
    assert restored.status_code == 200
    assert restored.json()["review_reasons"] == ["rest_time_conflict", "ambiguous_timezone"]
    assert restored.json()["status"] == "needs_review"
