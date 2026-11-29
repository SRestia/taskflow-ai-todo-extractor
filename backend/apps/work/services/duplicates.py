import re
from difflib import SequenceMatcher
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q, prefetch_related_objects
from django.utils import timezone
from django.core.exceptions import PermissionDenied
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.models import AuditEvent
from apps.accounts.services import get_planning_timezone
from apps.work.models import DuplicateCandidate, DuplicateCandidateStatus, Task, TaskEvidence, TaskStatus, TimeBlock
from apps.work.services.ownership import lock_user_tasks, validate_task_ownership
from apps.work.services.protected_time import REST_TIME_CONFLICT, protected_time_conflicts
from apps.work.services.review import is_acknowledged
from apps.work.services.review import TEMPORAL_REASONS

DUPLICATE_REVIEW_REASON = "possible_duplicate"
WORD_PATTERN = re.compile(r"[^\w]+", re.UNICODE)
URL_PATTERN = re.compile(r"https?://[^\s<>()\"']+", re.IGNORECASE)
MEETING_HOSTS = ("zoom.us", "zoom.com", "teams.microsoft.com", "teams.live.com", "meet.google.com", "webex.com")


def is_meeting_url(url: str) -> bool:
    """Accept only links whose real host is a meeting provider.

    A provider name in the path, query, user info or a look-alike domain
    (``https://evil.example/zoom.us``, ``https://zoom.us@evil.example``,
    ``https://zoom.us.evil.example``) must not count as a meeting link.
    """
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if parts.scheme.lower() not in {"http", "https"} or parts.username or parts.password or not host:
        return False
    return any(host == domain or host.endswith("." + domain) for domain in MEETING_HOSTS)


def extract_meeting_url(*values: str) -> str:
    for value in values:
        if not value:
            continue
        for match in URL_PATTERN.finditer(value):
            url = match.group(0).rstrip(".,;]")
            if is_meeting_url(url):
                return url
    return ""


def normalize_title(value: str) -> str:
    return " ".join(WORD_PATTERN.sub(" ", value.lower()).split())


def owned_evidence(task):
    return [item for item in task.evidence.all() if item.raw_item.connection.user_id == task.user_id]


def task_meeting_url(task: Task) -> str:
    evidence = next(iter(owned_evidence(task)), None)
    if not evidence:
        return extract_meeting_url(task.description)
    return extract_meeting_url(task.description, evidence.excerpt, evidence.raw_item.text, evidence.raw_item.permalink)


def score_duplicate(task: Task, candidate: Task) -> tuple[float, list[str]]:
    reasons: list[str] = []
    score = 0.0
    left_title = normalize_title(task.title)
    right_title = normalize_title(candidate.title)
    title_similarity = SequenceMatcher(None, left_title, right_title).ratio() if left_title and right_title else 0.0
    if left_title == right_title and left_title:
        score += 0.55
        reasons.append("same_title")
    elif title_similarity >= 0.82:
        score += 0.45 * title_similarity
        reasons.append("similar_title")

    left_url = task_meeting_url(task)
    right_url = task_meeting_url(candidate)
    if left_url and right_url and left_url == right_url:
        score += 0.60
        reasons.append("same_meeting_link")

    left_block = task.first_time_block()
    right_block = candidate.first_time_block()
    if left_block and right_block:
        if left_block.starts_at < right_block.ends_at and right_block.starts_at < left_block.ends_at:
            score += 0.35
            reasons.append("overlapping_meeting_time")
        elif abs((left_block.starts_at - right_block.starts_at).total_seconds()) <= 15 * 60:
            score += 0.35
            reasons.append("near_matching_meeting_time")
        elif timezone.localtime(left_block.starts_at, ZoneInfo(get_planning_timezone(task.user))).date() == timezone.localtime(right_block.starts_at, ZoneInfo(get_planning_timezone(task.user))).date():
            score += 0.20
            reasons.append("same_meeting_date")
            if title_similarity >= 0.82 or (left_url and left_url == right_url):
                reasons.append("possible_reschedule")
    elif task.due_at and candidate.due_at and abs((task.due_at - candidate.due_at).total_seconds()) <= 5 * 60:
        score += 0.25
        reasons.append("same_due_time")
    elif task.due_date and candidate.due_date and task.due_date == candidate.due_date:
        score += 0.18
        reasons.append("same_due_date")

    return min(score, 1.0), reasons


def pair_query(left, right):
    return Q(task_id=left, candidate_task_id=right) | Q(task_id=right, candidate_task_id=left)


def owned_matches(user_id):
    return DuplicateCandidate.objects.filter(user_id=user_id, task__user_id=user_id, candidate_task__user_id=user_id)


def refresh_review(task, *, recompute_rest=True):
    removed = {DUPLICATE_REVIEW_REASON, REST_TIME_CONFLICT} if recompute_rest else {DUPLICATE_REVIEW_REASON}
    reasons = [r for r in task.review_reasons if r not in removed]
    if task.status != TaskStatus.DISMISSED:
        if owned_matches(task.user_id).filter(Q(task=task) | Q(candidate_task=task), status="pending").exclude(task__status="dismissed").exclude(candidate_task__status="dismissed").exists():
            reasons.append(DUPLICATE_REVIEW_REASON)
        if (recompute_rest and any(protected_time_conflicts(task.user, block.starts_at, block.ends_at) for block in task.time_blocks.all())
                and not is_acknowledged(task, REST_TIME_CONFLICT)):
            reasons.append(REST_TIME_CONFLICT)
    reasons = list(dict.fromkeys(reasons))
    status = task.status
    if task.status not in {TaskStatus.COMPLETED, TaskStatus.DISMISSED}:
        status = TaskStatus.NEEDS_REVIEW if reasons else TaskStatus.TODO
    # updated_at is the frozen priority reference for finished tasks; only real changes move it.
    if reasons != task.review_reasons or status != task.status:
        task.review_reasons, task.status = reasons, status
        task.save(update_fields=["review_reasons", "status", "updated_at"])


SCORING_PREFETCH = ("evidence__raw_item__connection", "time_blocks")


@transaction.atomic
def detect_duplicate_candidates(task: Task, *, recompute_rest=True) -> list[DuplicateCandidate]:
    lock_user_tasks(task.user_id)
    task.refresh_from_db()  # Callers serialize this same instance afterwards.
    prefetch_related_objects([task], *SCORING_PREFETCH)
    validate_task_ownership(task, task.user_id)
    if task.status == TaskStatus.DISMISSED or task.merged_into_id:
        return []

    # Re-check existing questions after edits, including pairs outside the scan cap.
    pending_matches = owned_matches(task.user_id).filter(Q(task=task) | Q(candidate_task=task), status="pending").select_related("task", "candidate_task")
    for pending in pending_matches.prefetch_related(*(f"{side}__{path}" for side in ("task", "candidate_task") for path in SCORING_PREFETCH)):
        other = pending.candidate_task if pending.task_id == task.id else pending.task
        validate_task_ownership(other, task.user_id)
        if other.status == TaskStatus.DISMISSED or score_duplicate(task, other)[0] < 0.70:
            pending.status = DuplicateCandidateStatus.SUPERSEDED
            pending.resolved_at = timezone.now()
            pending.save(update_fields=["status", "resolved_at"])
            refresh_review(other, recompute_rest=recompute_rest)

    raw_item_ids = {item.raw_item_id for item in task.evidence.all()}
    candidates = list(
        Task.objects.filter(user=task.user)
        .exclude(pk=task.pk)
        .exclude(status=TaskStatus.DISMISSED)
        .prefetch_related(*SCORING_PREFETCH)
        .order_by("-created_at")[:200]
    )
    # One ownership check for the whole scan instead of two queries per candidate.
    ids = [candidate.id for candidate in candidates]
    if (TaskEvidence.objects.filter(task_id__in=ids).exclude(raw_item__connection__user_id=task.user_id).exists()
            or TimeBlock.objects.filter(task_id__in=ids).exclude(user_id=task.user_id).exists()):
        raise PermissionDenied("Task relationships do not belong to this account.")
    matches = []
    for candidate in candidates:
        if any(item.raw_item_id in raw_item_ids for item in candidate.evidence.all()):
            continue
        score, reasons = score_duplicate(task, candidate)
        if score < 0.70:
            continue
        match = owned_matches(task.user_id).filter(pair_query(task.id, candidate.id)).first()
        if match and match.status not in {DuplicateCandidateStatus.PENDING, DuplicateCandidateStatus.SUPERSEDED}:
            continue
        if match:
            match.score, match.reasons = score, reasons
            match.status = DuplicateCandidateStatus.PENDING
            match.resolved_at = None
            match.resolved_target = None
            match.save(update_fields=["score", "reasons", "status", "resolved_at", "resolved_target"])
        else:
            match = DuplicateCandidate.objects.create(task=task, candidate_task=candidate, user=task.user, score=score, reasons=reasons)
        matches.append(match)
        refresh_review(candidate, recompute_rest=recompute_rest)

    refresh_review(task, recompute_rest=recompute_rest)
    return matches


def move_evidence(source: Task, target: Task) -> None:
    for evidence in source.evidence.all():
        existing = target.evidence.filter(raw_item=evidence.raw_item).first()
        if existing:
            if evidence.excerpt and evidence.excerpt != existing.excerpt:
                existing.excerpt = "\n\n".join(filter(None, [existing.excerpt, evidence.excerpt]))
                existing.save(update_fields=["excerpt"])
            evidence.delete()
        else:
            evidence.task = target
            evidence.save(update_fields=["task"])


class DuplicateConflict(APIException):
    status_code = 409
    default_detail = "This duplicate decision is no longer available. Refresh and review the remaining tasks."


def snapshot(task):
    return {
        "id": task.id, "title": task.title, "description": task.description, "status": task.status,
        "priority": task.priority, "ai_importance": task.ai_importance, "assignee": task.assignee, "confidence": str(task.confidence),
        "user_modified": task.user_modified, "is_starred": task.is_starred,
        "review_reasons": task.review_reasons, "time_interpretation": task.time_interpretation,
        "due_at": task.due_at.isoformat() if task.due_at else None,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "blocks": [{"id": b.id, "starts_at": b.starts_at.isoformat(), "ends_at": b.ends_at.isoformat()} for b in task.time_blocks.all()],
        "evidence": list(task.evidence.values("id", "raw_item_id", "excerpt", "source_label")),
    }


def retire_matches(source, target=None, *, excluding=None):
    affected = {source.id}
    for pending in owned_matches(source.user_id).filter(Q(task=source) | Q(candidate_task=source), status="pending").exclude(pk=excluding):
        other_id = pending.candidate_task_id if pending.task_id == source.id else pending.task_id
        affected.add(other_id)
        if target and other_id != target.id and not Task.objects.filter(pk=other_id, status="dismissed").exists():
            # Transfer the unresolved question, not the previous decision.
            existing = owned_matches(source.user_id).filter(pair_query(target.id, other_id)).first()
            if not existing:
                DuplicateCandidate.objects.create(user_id=source.user_id, task=target, candidate_task_id=other_id, score=pending.score, reasons=list(dict.fromkeys([*pending.reasons, "related_after_merge"])))
            elif existing.status == DuplicateCandidateStatus.SUPERSEDED and existing.resolved_target_id is None:
                existing.status = DuplicateCandidateStatus.PENDING
                existing.score = pending.score
                existing.reasons = list(dict.fromkeys([*existing.reasons, *pending.reasons, "related_after_merge"]))
                existing.resolved_at = None
                existing.save(update_fields=["status", "score", "reasons", "resolved_at"])
        pending.status = DuplicateCandidateStatus.SUPERSEDED
        pending.resolved_target = target
        pending.resolved_at = timezone.now()
        pending.save(update_fields=["status", "resolved_target", "resolved_at"])
    return affected


@transaction.atomic
def resolve_duplicate(match: DuplicateCandidate, action: str, *, user_id: int, target_task_id=None) -> Task:
    if action not in {"merge", "keep_both", "use_as_update"}:
        raise ValidationError({"action": "Unknown duplicate resolution action."})
    lock_user_tasks(user_id)
    match = DuplicateCandidate.objects.select_for_update().get(pk=match.pk)
    tasks = {task.id: task for task in Task.objects.select_for_update().filter(pk__in=[match.task_id, match.candidate_task_id]).order_by("id")}
    if match.user_id != user_id or any(task.user_id != user_id for task in tasks.values()):
        raise PermissionDenied("Duplicate candidates belong to another account.")
    if target_task_id is None:
        target_task_id = match.task_id if action == "keep_both" else match.candidate_task_id
    if type(target_task_id) is not int or target_task_id not in tasks:
        raise ValidationError({"target_task_id": "Choose one of this candidate's two tasks."})
    target = tasks[target_task_id]
    source = next(task for task in tasks.values() if task.id != target.id)
    validate_task_ownership(source, user_id)
    validate_task_ownership(target, user_id)
    expected_status = {"keep_both": "kept_separate", "merge": "merged", "use_as_update": "used_as_update"}[action]
    if match.status != DuplicateCandidateStatus.PENDING:
        if match.status == expected_status and match.resolved_target_id == target.id and not target.merged_into_id and target.status != "dismissed":
            return target
        raise DuplicateConflict()
    if source.status == "dismissed" or target.status == "dismissed" or source.merged_into_id or target.merged_into_id:
        raise DuplicateConflict()
    before = {"source": snapshot(source), "target": snapshot(target)}
    affected = {source.id, target.id}
    if action == "keep_both":
        match.status = DuplicateCandidateStatus.KEPT_SEPARATE
    elif action in {"merge", "use_as_update"}:
        target.is_starred = target.is_starred or source.is_starred
        adopt_time = action == "use_as_update" or (target.due_at is None and target.due_date is None and not target.time_blocks.exists())
        if action == "use_as_update":
            for field in ["title", "description", "priority", "ai_importance", "due_at", "due_date", "assignee", "confidence", "time_interpretation"]:
                setattr(target, field, getattr(source, field))
            target.user_modified = True
            target.time_blocks.all().delete()
            match.status = DuplicateCandidateStatus.USED_AS_UPDATE
        else:
            if not target.description and source.description:
                target.description = source.description
            if adopt_time:
                target.due_at = source.due_at
                target.due_date = source.due_date
            match.status = DuplicateCandidateStatus.MERGED
        if adopt_time:
            target.time_interpretation = source.time_interpretation
            source.time_blocks.update(task=target)
        else:
            source.time_blocks.all().delete()
        time_reasons = [r for r in (source.review_reasons if adopt_time else target.review_reasons) if r in TEMPORAL_REASONS]
        semantic_reasons = source.review_reasons if action == "use_as_update" else target.review_reasons
        target.review_reasons = [r for r in semantic_reasons if r not in TEMPORAL_REASONS | {DUPLICATE_REVIEW_REASON, REST_TIME_CONFLICT}]
        target.review_reasons += time_reasons
        target.user_modified = True
        target.save()
        move_evidence(source, target)
        source.status = TaskStatus.DISMISSED
        source.merged_into = target
        source.review_reasons = []
        source.save(update_fields=["status", "merged_into", "review_reasons", "updated_at"])
        affected |= retire_matches(source, target, excluding=match.pk)

    match.resolved_target = target
    match.resolved_at = timezone.now()
    match.save(update_fields=["status", "resolved_target", "resolved_at"])
    for task in Task.objects.filter(pk__in=affected, user_id=user_id):
        refresh_review(task)
    target.refresh_from_db()
    AuditEvent.objects.create(user_id=user_id, action="duplicate_resolved", entity_type="DuplicateCandidate", entity_id=str(match.id), metadata={"action": action, "source_task_id": source.id, "target_task_id": target.id, "before": before, "after": snapshot(target)})
    return target
