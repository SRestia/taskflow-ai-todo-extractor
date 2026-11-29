from __future__ import annotations

import re
import threading
from dataclasses import dataclass, replace
from typing import Any

from django.conf import settings
from apps.ai.schemas import ContentBundle, ExtractionResult, TaskCandidate
from apps.ai.time_extraction import parse_time_signal
from apps.ai.items import ACTION, item_context, item_spans
from apps.ai.importance import explicit_importance, priority_from_text

TASK_LABELS = {"task", "action item", "actionable item"}
ASSIGNEE_LABELS = {"assignee", "person", "owner"}
DUE_LABELS = {"due date", "deadline", "date"}
PRIORITY_LABELS = {"priority"}
# GLiNER silently truncates past its token window; long text is read in windows.
WINDOW_CHARS = 1200

_model = None
_model_key: tuple[str, str] | None = None
_lock = threading.Lock()


@dataclass(frozen=True)
class _Entity:
    text: str
    label: str
    start: int
    end: int
    score: float


class GlinerTextExtractor:
    provider = "gliner"

    def __init__(self) -> None:
        self.model = str(settings.AI_GLINER_MODEL)

    def extract(self, bundle: ContentBundle) -> ExtractionResult:
        text = _combined_text(bundle)
        if not text:
            return ExtractionResult(is_actionable=False, tasks=[], reasoning_summary="Empty content; GLiNER skipped extraction.")

        raw_entities = _predict_entities(text, self.model)
        entities = [_normalize_entity(item) for item in raw_entities]
        entities = [item for item in entities if item is not None]
        candidates = _candidates(bundle, text, entities)
        return ExtractionResult(
            is_actionable=bool(candidates),
            tasks=candidates,
            reasoning_summary="Local GLiNER NER extracted task, assignee, due date, and priority spans.",
        )


def reset_gliner_cache() -> None:
    global _model, _model_key
    with _lock:
        _model = None
        _model_key = None


def _combined_text(bundle: ContentBundle) -> str:
    if bundle.subject.strip() and bundle.subject.strip() in bundle.text:
        return bundle.text.strip()
    parts = [bundle.subject.strip(), bundle.text.strip()]
    return "\n".join(part for part in parts if part)


def _predict_entities(text: str, model_id: str) -> list[dict[str, Any]]:
    model = _load_model(model_id)
    labels = ["task", "action item", "assignee", "person", "due date", "deadline", "priority"]
    threshold = float(settings.AI_GLINER_THRESHOLD)
    entities = []
    for offset, window in text_windows(text):
        try:
            found = model.predict_entities(window, labels, threshold=threshold)
        except TypeError:
            found = model.predict_entities(window, labels)
        for item in found or []:
            item = dict(item)
            # Spans stay relative to the whole text for item/assignee matching.
            for key in ("start", "end"):
                if isinstance(item.get(key), int):
                    item[key] += offset
            entities.append(item)
    return entities


def text_windows(text: str, limit: int = WINDOW_CHARS) -> list[tuple[int, str]]:
    """Split text into (offset, window) pieces on paragraph, line, sentence or word boundaries."""
    windows, start = [], 0
    while len(text) - start > limit:
        end = start + limit
        cut = -1
        for separator in ("\n\n", "\n", ". ", " "):
            at = text.rfind(separator, start + 1, end)
            if at != -1:
                cut = at + len(separator)
                break
        cut = cut if cut > start else end
        windows.append((start, text[start:cut]))
        start = cut
    windows.append((start, text[start:]))
    return windows


def _load_model(model_id: str):
    global _model, _model_key
    device = str(settings.AI_GLINER_DEVICE)
    key = (model_id, device)
    if _model is not None and _model_key == key:
        return _model
    with _lock:
        if _model is not None and _model_key == key:
            return _model
        try:
            from gliner import GLiNER
        except ImportError as exc:
            raise RuntimeError(
                "GLiNER is not installed. From backend/ run: pip install -r requirements-gliner.txt"
            ) from exc
        _model = GLiNER.from_pretrained(model_id, map_location=device)
        _model_key = key
        return _model


def _normalize_entity(item: dict[str, Any]) -> _Entity | None:
    text = str(item.get("text") or "").strip()
    label = str(item.get("label") or item.get("entity") or "").strip().lower()
    if not text or not label:
        return None
    try:
        start = int(item.get("start") or 0)
        end = int(item.get("end") or start + len(text))
    except (TypeError, ValueError):
        start, end = 0, len(text)
    try:
        score = float(item.get("score") if item.get("score") is not None else 0.5)
    except (TypeError, ValueError):
        score = 0.5
    return _Entity(text=text, label=label, start=start, end=end, score=max(0.0, min(score, 1.0)))


def _candidates(bundle: ContentBundle, text: str, entities: list[_Entity]) -> list[TaskCandidate]:
    tasks = [item for item in entities if item.label in TASK_LABELS and len(item.text) >= 3]
    assignees = [item for item in entities if item.label in ASSIGNEE_LABELS]
    dues = [item for item in entities if item.label in DUE_LABELS]
    priorities = [item for item in entities if item.label in PRIORITY_LABELS]

    spans = item_spans(text)
    fallback_context = False
    if not tasks:
        if not entities:
            return []
        action_spans = [span for span in spans if ACTION.search(span[2])]
        if bundle.subject and text.startswith(bundle.subject.strip() + "\n"):
            body_spans = [span for span in action_spans if span[0] > len(bundle.subject.strip())]
            action_spans = body_spans or action_spans
        if action_spans:
            tasks = [_Entity(text=span[2], label="task", start=span[0], end=span[1], score=_mean_score(entities)) for span in action_spans]
        else:
            tasks = [_Entity(text=_title(bundle.subject, text), label="task", start=0, end=len(text), score=_mean_score(entities))]
            fallback_context = True

    candidates = []
    unique_tasks = _dedupe_tasks(tasks)
    for index, task in enumerate(unique_tasks):
        span = next((span for span in spans if span[0] <= task.start < span[1]), (0, len(text), text))
        fragment = text if fallback_context else span[2]
        if len(unique_tasks) == 1 and bundle.subject and task.start >= len(bundle.subject):
            fragment = item_context(bundle.subject, fragment)
        signal = parse_time_signal(fragment, bundle.planning_timezone, reference_at=bundle.reference_at)
        if signal.found and sum(span[0] <= other.start < span[1] for other in unique_tasks) > 1:
            signal = replace(signal, review_reasons=(*signal.review_reasons, "shared_time_uncertain"))
        importance = explicit_importance(fragment, [item.text for item in priorities if span[0] <= item.start < span[1]])
        candidates.append(TaskCandidate(
            title=_title(bundle.subject if len(unique_tasks) == 1 and index == 0 else "", task.text),
            description=fragment[:1000],
            assignee=_assigned_text(task, assignees),
            due_at=signal.due_at,
            due_date=signal.due_date,
            starts_at=signal.starts_at,
            ends_at=signal.ends_at,
            review_reasons=signal.review_reasons,
            time_interpretation=signal.interpretation,
            priority=("urgent" if importance == "urgent" else "normal") if importance else _assigned_priority(task, [item for item in priorities if span[0] <= item.start < span[1]], priority_from_text(fragment)),
            ai_importance=importance,
            confidence=_confidence(task, assignees, dues, priorities),
            evidence_excerpt=task.text[:280],
        ))
    return candidates


def _dedupe_tasks(tasks: list[_Entity]) -> list[_Entity]:
    seen: set[str] = set()
    unique: list[_Entity] = []
    for task in sorted(tasks, key=lambda item: (item.start, -item.score)):
        key = re.sub(r"\s+", " ", task.text).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(task)
    return unique


def _assigned_text(task: _Entity, pool: list[_Entity]) -> str:
    match = _assign(task, pool)
    return match.text[:160] if match else ""


def _assigned_priority(task: _Entity, pool: list[_Entity], fallback: str) -> str:
    match = _assign(task, pool)
    if match:
        return priority_from_text(match.text, allow_bare_labels=True)
    return fallback


def _assign(task: _Entity, pool: list[_Entity]) -> _Entity | None:
    if not pool:
        return None
    if len(pool) == 1:
        return pool[0]
    return min(pool, key=lambda item: abs(item.start - task.start))


def _title(subject: str, text: str) -> str:
    if subject.strip():
        return re.sub(r"\s+", " ", subject).strip()[:255]
    sentence = re.split(r"[.!\n]", text)[0].strip()
    return sentence[:255] or "Untitled task"


def _confidence(task: _Entity, assignees: list[_Entity], dues: list[_Entity], priorities: list[_Entity]) -> float:
    related = [task]
    for pool in (assignees, dues, priorities):
        match = _assign(task, pool)
        if match:
            related.append(match)
    return round(_mean_score(related), 2)


def _mean_score(entities: list[_Entity]) -> float:
    if not entities:
        return 0.5
    return sum(item.score for item in entities) / len(entities)
