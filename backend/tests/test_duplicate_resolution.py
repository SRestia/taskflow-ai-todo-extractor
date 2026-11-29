from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, connections, transaction

from apps.audit.models import AuditEvent
from apps.inbox.models import RawItem
from apps.integrations.services import get_provider_connection
from apps.work.models import DuplicateCandidate, ProtectedTimeRule, Task, TaskEvidence, TimeBlock
from apps.work.services.duplicates import DuplicateConflict, detect_duplicate_candidates, resolve_duplicate
from apps.work.services.protected_time import refresh_user_rest_conflicts, sync_task_rest_conflict
from apps.work.serializers import TaskPatchSerializer


def meeting(user, hour=10, **kwargs):
    task = Task.objects.create(user=user, title="Design review", **kwargs)
    start = datetime(2026, 10, 7, hour, tzinfo=ZoneInfo("Australia/Sydney"))
    TimeBlock.objects.create(user=user, task=task, starts_at=start, ends_at=start + timedelta(hours=1))
    return task


def match(source, target):
    return DuplicateCandidate.objects.create(user=source.user, task=source, candidate_task=target, score="0.9", reasons=["same_title"])


def decide(pair, user, action="merge", target=None):
    return resolve_duplicate(pair, action, user_id=user.id, target_task_id=target.id if target else None)


def test_merge_does_not_inherit_discarded_time_uncertainty(demo_user):
    target = meeting(demo_user)
    source = meeting(demo_user, 12, review_reasons=["ambiguous_clock", "rest_time_conflict"])
    result = decide(match(source, target), demo_user)
    assert result.review_reasons == []
    assert result.status == "todo"
    assert result.time_blocks.get().starts_at.hour == 23  # UTC, previous day


def test_merge_keeps_target_time_uncertainty(demo_user):
    target = meeting(demo_user, review_reasons=["ambiguous_clock"])
    result = decide(match(meeting(demo_user, 12), target), demo_user)
    assert result.review_reasons == ["ambiguous_clock"]
    assert result.status == "needs_review"


def test_merge_preserves_completed_target_status(demo_user):
    target = meeting(demo_user, status="completed")
    result = decide(match(meeting(demo_user), target), demo_user)
    assert result.status == "completed"


def test_merge_adopts_time_and_review_only_when_target_has_no_schedule(demo_user):
    target = Task.objects.create(user=demo_user, title="Design review")
    source = meeting(demo_user, review_reasons=["ambiguous_clock"], time_interpretation={"timezone_basis": "ambiguous"})
    result = decide(match(source, target), demo_user)
    assert result.time_blocks.count() == 1
    assert result.review_reasons == ["ambiguous_clock"]
    assert result.time_interpretation["timezone_basis"] == "ambiguous"


@pytest.mark.parametrize("new_hour,conflicted", [(10, False), (12, True)])
def test_update_recomputes_rest_for_retained_schedule(demo_user, new_hour, conflicted):
    ProtectedTimeRule.objects.create(user=demo_user, weekday=2, start_time="12:00", end_time="13:00", timezone="Australia/Sydney")
    target = meeting(demo_user, 12, review_reasons=["rest_time_conflict", "missing_meeting_end"])
    source = meeting(demo_user, new_hour)
    result = decide(match(source, target), demo_user, "use_as_update")
    assert ("rest_time_conflict" in result.review_reasons) == conflicted
    assert "missing_meeting_end" not in result.review_reasons
    assert result.status == ("needs_review" if conflicted else "todo")


def test_due_only_update_does_not_retain_rest_conflict(demo_user):
    target = meeting(demo_user, review_reasons=["rest_time_conflict"])
    source = Task.objects.create(user=demo_user, title="Submit report", due_at=target.time_blocks.get().starts_at)
    result = decide(match(source, target), demo_user, "use_as_update")
    assert not result.time_blocks.exists()
    assert result.review_reasons == []


def test_multicandidate_merge_transfers_unanswered_question(demo_user):
    a, b, c = [meeting(demo_user) for _ in range(3)]
    chosen, remaining = match(a, b), match(a, c)
    result = decide(chosen, demo_user)
    remaining.refresh_from_db()
    assert remaining.status == "superseded"
    pending = DuplicateCandidate.objects.get(status="pending")
    assert {pending.task_id, pending.candidate_task_id} == {b.id, c.id}
    assert "possible_duplicate" in result.review_reasons
    with pytest.raises(DuplicateConflict):
        decide(remaining, demo_user)
    decide(pending, demo_user, "keep_both")
    for task in (b, c):
        task.refresh_from_db()
        assert task.review_reasons == []
        assert task.status == "todo"


def test_existing_keep_both_decision_is_not_reopened(demo_user):
    a, b = meeting(demo_user), meeting(demo_user)
    decide(match(a, b), demo_user, "keep_both")
    assert detect_duplicate_candidates(a) == []
    assert detect_duplicate_candidates(b) == []
    assert DuplicateCandidate.objects.count() == 1


def test_kept_separate_third_pair_is_not_overwritten_by_merge(demo_user):
    a, b, c = [meeting(demo_user) for _ in range(3)]
    keep = match(b, c)
    decide(keep, demo_user, "keep_both")
    chosen = match(a, b)
    match(a, c)
    decide(chosen, demo_user)
    keep.refresh_from_db()
    assert keep.status == "kept_separate"
    assert not DuplicateCandidate.objects.filter(status="pending").exists()


def test_transfer_reopens_automatically_retired_pair_not_a_human_decision(demo_user):
    a, b, c = [meeting(demo_user) for _ in range(3)]
    prior = match(b, c)
    prior.status = "superseded"
    prior.save(update_fields=["status"])
    chosen = match(a, b)
    match(a, c)
    decide(chosen, demo_user)
    prior.refresh_from_db()
    assert prior.status == "pending"
    assert "related_after_merge" in prior.reasons


def test_direction_is_explicit_even_from_original_endpoint(demo_user, api_client):
    source, target = meeting(demo_user, description="New content"), meeting(demo_user, description="Old content")
    pair = match(source, target)
    response = api_client.post(f"/api/v1/duplicate-candidates/{pair.id}/resolve/", {"action": "use_as_update", "target_task_id": source.id}, format="json")
    assert response.status_code == 200
    assert response.json()["target_task"]["id"] == source.id
    source.refresh_from_db()
    target.refresh_from_db()
    assert source.description == "Old content"
    assert target.merged_into_id == source.id


@pytest.mark.parametrize("bad_id", [True, "1", 999999])
def test_target_must_be_integer_endpoint(demo_user, api_client, bad_id):
    pair = match(meeting(demo_user), meeting(demo_user))
    response = api_client.post(f"/api/v1/duplicate-candidates/{pair.id}/resolve/", {"action": "merge", "target_task_id": bad_id}, format="json")
    assert response.status_code == 400
    assert Task.objects.filter(status="dismissed").count() == 0


def test_cross_user_target_id_rejected(demo_user, api_client):
    other = get_user_model().objects.create_user(username="other")
    foreign = meeting(other)
    pair = match(meeting(demo_user), meeting(demo_user))
    response = api_client.post(f"/api/v1/duplicate-candidates/{pair.id}/resolve/", {"action": "merge", "target_task_id": foreign.id}, format="json")
    assert response.status_code == 400
    foreign.refresh_from_db()
    assert foreign.status == "todo"


def test_same_raw_item_preserves_both_excerpts_and_audit(demo_user):
    connection = get_provider_connection(demo_user, "gmail", "provider-opaque-id")
    raw = RawItem.objects.create(connection=connection, event_id="email", external_id="email", occurred_at=datetime.now(ZoneInfo("UTC")), event_type="email", text="Original", subject="Invitation")
    source, target = meeting(demo_user), meeting(demo_user)
    for task, excerpt in [(source, "Updated details"), (target, "Original details")]:
        TaskEvidence.objects.create(task=task, raw_item=raw, excerpt=excerpt, source_label="Gmail")
    pair = match(source, target)
    decide(pair, demo_user)
    evidence = target.evidence.get()
    assert "Original details" in evidence.excerpt and "Updated details" in evidence.excerpt
    assert RawItem.objects.filter(pk=raw.id).exists()
    audit = AuditEvent.objects.get(action="duplicate_resolved")
    assert audit.metadata["source_task_id"] == source.id
    assert audit.metadata["target_task_id"] == target.id
    assert audit.metadata["before"]["source"]["evidence"][0]["raw_item_id"] == raw.id
    assert audit.metadata["before"]["source"]["evidence"][0]["excerpt"] == "Updated details"


def test_same_action_replay_is_idempotent_conflicting_action_returns_409(demo_user, api_client):
    source, target = meeting(demo_user), meeting(demo_user)
    pair = match(source, target)
    first = decide(pair, demo_user)
    assert decide(pair, demo_user).id == first.id
    assert AuditEvent.objects.filter(action="duplicate_resolved").count() == 1
    response = api_client.post(f"/api/v1/duplicate-candidates/{pair.id}/resolve/", {"action": "keep_both"}, format="json")
    assert response.status_code == 409


def test_merged_task_cannot_be_revived_by_stale_patch(demo_user, api_client):
    source, target = meeting(demo_user), meeting(demo_user)
    decide(match(source, target), demo_user)
    response = api_client.patch(f"/api/v1/tasks/{source.id}/", {"status": "todo"}, format="json")
    assert response.status_code == 409
    source.refresh_from_db()
    assert source.status == "dismissed"


def test_stale_rest_refresh_cannot_revive_archived_source(demo_user):
    source, target = meeting(demo_user, 12), meeting(demo_user, 12)
    stale = Task.objects.get(pk=source.id)
    old_block = source.time_blocks.get()
    ProtectedTimeRule.objects.create(user=demo_user, weekday=2, start_time="12:00", end_time="13:00", timezone="Australia/Sydney")
    decide(match(source, target), demo_user)
    sync_task_rest_conflict(stale, old_block.starts_at, old_block.ends_at)
    source.refresh_from_db()
    assert source.status == "dismissed"
    assert source.review_reasons == []


def test_dismiss_closes_pending_questions_and_clears_other_warning(demo_user, api_client):
    source, target = meeting(demo_user), meeting(demo_user)
    detect_duplicate_candidates(source)
    response = api_client.patch(f"/api/v1/tasks/{source.id}/", {"status": "dismissed"}, format="json")
    assert response.status_code == 200
    target.refresh_from_db()
    assert target.review_reasons == []
    assert not DuplicateCandidate.objects.filter(status="pending").exists()


def test_unordered_pair_constraint(demo_user):
    a, b = meeting(demo_user), meeting(demo_user)
    match(a, b)
    with pytest.raises(IntegrityError), transaction.atomic():
        match(b, a)


def test_edit_retires_stale_candidate_and_preserves_manual_review_status(demo_user, api_client):
    a, b = meeting(demo_user), meeting(demo_user)
    detect_duplicate_candidates(a)
    response = api_client.patch(f"/api/v1/tasks/{a.id}/", {"title": "Completely unrelated item"}, format="json")
    assert response.status_code == 200
    assert response.json()["duplicate_candidates"] == []
    b.refresh_from_db()
    assert b.status == "todo"
    response = api_client.patch(f"/api/v1/tasks/{a.id}/", {"status": "needs_review"}, format="json")
    assert response.json()["status"] == "needs_review"


def test_reverting_edit_can_raise_new_question_without_overriding_keep_both(demo_user, api_client):
    a, b = meeting(demo_user), meeting(demo_user)
    detect_duplicate_candidates(a)
    api_client.patch(f"/api/v1/tasks/{a.id}/", {"title": "Unrelated item"}, format="json")
    response = api_client.patch(f"/api/v1/tasks/{a.id}/", {"title": "Design review"}, format="json")
    assert len(response.json()["duplicate_candidates"]) == 1
    assert DuplicateCandidate.objects.count() == 1


def race(functions):
    barrier = Barrier(len(functions))
    def worker(function):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return function()
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        futures = [pool.submit(worker, function) for function in functions]
        return [future.result(timeout=20) for future in futures]


@pytest.mark.django_db(transaction=True)
def test_concurrent_inverse_detection_creates_one_pair():
    user = get_user_model().objects.create_user(username="race-detect")
    a, b = meeting(user), meeting(user)
    race([lambda: detect_duplicate_candidates(a), lambda: detect_duplicate_candidates(b)])
    assert DuplicateCandidate.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_manual_creation_detects_the_other_new_task():
    from apps.work.serializers import TaskCreateSerializer
    user = get_user_model().objects.create_user(username="race-create")
    def create():
        serializer = TaskCreateSerializer(data={"title": "Design review", "starts_at": "2026-10-07T10:00:00+11:00", "ends_at": "2026-10-07T11:00:00+11:00"})
        serializer.is_valid(raise_exception=True)
        return serializer.save(user=user).id
    ids = race([create, create])
    assert len(set(ids)) == 2
    assert DuplicateCandidate.objects.count() == 1
    assert Task.objects.filter(status="needs_review").count() == 2


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("opposite", [False, True])
def test_concurrent_merge_is_idempotent_or_conflicts_without_data_loss(opposite):
    user = get_user_model().objects.create_user(username="race-merge")
    a, b = meeting(user), meeting(user)
    pair = match(a, b)
    def resolve(target):
        try:
            return decide(pair, user, target=target).id
        except DuplicateConflict:
            return "conflict"
    result = race([lambda: resolve(b), lambda: resolve(a if opposite else b)])
    assert result.count("conflict") == int(opposite)
    assert Task.objects.filter(status="dismissed").count() == 1
    assert Task.objects.exclude(status="dismissed").count() == 1
    assert AuditEvent.objects.filter(action="duplicate_resolved").count() == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("shared_raw", [False, True])
def test_concurrent_updates_to_same_target_keep_all_evidence_links(shared_raw):
    user = get_user_model().objects.create_user(username="race-target")
    a, b, c = [meeting(user) for _ in range(3)]
    connection = get_provider_connection(user, "gmail", "race-account")
    shared = None
    for index, task in enumerate([a, b, c]):
        raw = shared if shared_raw and shared else RawItem.objects.create(connection=connection, event_id=str(index), external_id=str(index), event_type="email", occurred_at=datetime.now(ZoneInfo("UTC")))
        shared = raw
        TaskEvidence.objects.create(task=task, raw_item=raw, excerpt=f"Evidence {index}", source_label="Gmail")
    ab, cb = match(a, b), match(c, b)
    result = race([lambda: decide(ab, user).id, lambda: decide(cb, user).id])
    assert result == [b.id, b.id]
    assert Task.objects.filter(status="dismissed", merged_into=b).count() == 2
    assert AuditEvent.objects.filter(action="duplicate_resolved").count() == 2
    assert b.evidence.count() == (1 if shared_raw else 3)
    excerpts = "\n".join(b.evidence.values_list("excerpt", flat=True))
    assert all(f"Evidence {index}" in excerpts for index in range(3))


@pytest.mark.django_db(transaction=True)
def test_stale_patch_serializes_with_merge_and_cannot_resurrect_source():
    user = get_user_model().objects.create_user(username="race-patch")
    a, b = meeting(user), meeting(user)
    pair = match(a, b)
    def patch():
        serializer = TaskPatchSerializer(a, data={"description": "Edited"}, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            return serializer.save().id
        except DuplicateConflict:
            return "conflict"
    race([lambda: decide(pair, user).id, patch])
    a.refresh_from_db()
    assert a.status == "dismissed" and a.merged_into_id == b.id


@pytest.mark.django_db(transaction=True)
def test_concurrent_rest_refresh_and_merge_preserve_final_review_state():
    user = get_user_model().objects.create_user(username="race-rest")
    source, target = meeting(user, 12), meeting(user, 10)
    ProtectedTimeRule.objects.create(user=user, weekday=2, start_time="12:00", end_time="13:00", timezone="Australia/Sydney")
    pair = match(source, target)
    race([lambda: decide(pair, user).id, lambda: refresh_user_rest_conflicts(user)])
    source.refresh_from_db()
    target.refresh_from_db()
    assert source.status == "dismissed" and source.review_reasons == []
    assert target.status == "todo" and target.review_reasons == []
