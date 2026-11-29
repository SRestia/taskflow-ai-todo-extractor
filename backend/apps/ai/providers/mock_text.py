import re

from apps.ai.schemas import ContentBundle, ExtractionResult, TaskCandidate
from apps.ai.time_extraction import parse_time_signal
from apps.ai.items import ACTION, clean_item, item_context, item_spans
from apps.ai.importance import explicit_importance, priority_from_text


class MockTextExtractor:
    provider = "mock"
    model = "mock-text-extractor-v1"

    def extract(self, bundle: ContentBundle) -> ExtractionResult:
        text = " ".join((bundle.subject, bundle.text)).strip()
        is_actionable = bool(ACTION.search(text))
        candidates = self._candidates(bundle, text) if is_actionable else []
        return ExtractionResult(
            is_actionable=is_actionable,
            tasks=candidates,
            reasoning_summary="Deterministic mock extractor matched action verbs and recognized date expressions.",
        )

    def _candidates(self, bundle: ContentBundle, text: str) -> list[TaskCandidate]:
        fragments = [clean_item(fragment) for _, _, fragment in item_spans(bundle.text) if ACTION.search(fragment)] or [text]
        candidates = []
        for index, fragment in enumerate(fragments):
            context = item_context(bundle.subject, fragment) if len(fragments) == 1 else fragment
            signal = parse_time_signal(context, bundle.planning_timezone, reference_at=bundle.reference_at)
            candidates.append(
                TaskCandidate(
                    title=self._title(bundle.subject if index == 0 else "", fragment),
                    description=fragment[:1000],
                    assignee="",
                    due_at=signal.due_at,
                    due_date=signal.due_date,
                    starts_at=signal.starts_at,
                    ends_at=signal.ends_at,
                    review_reasons=signal.review_reasons,
                    time_interpretation=signal.interpretation,
                    priority=priority_from_text(fragment),
                    ai_importance=explicit_importance(context),
                    confidence=0.87,
                    evidence_excerpt=fragment[:280],
                )
            )
        return candidates

    def _title(self, subject: str, text: str) -> str:
        if subject:
            cleaned = re.sub(r"\s+", " ", subject).strip()
            return cleaned[:255]
        sentence = re.split(r"[.!?]", text)[0].strip()
        return sentence[:255] or "Untitled task"
