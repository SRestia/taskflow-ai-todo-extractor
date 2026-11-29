from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.ai.providers import text_extractor
from apps.ai.providers.easyocr_vision import OcrLine, image_paths
from apps.ai.schemas import ContentBundle, ExtractionResult

_engine = None
_engine_key: tuple[str, str, str, str] | None = None
_lock = threading.Lock()


class PaddleOcrVisionExtractor:
    provider = "paddleocr"

    def __init__(self) -> None:
        self.model = f"{settings.AI_PADDLEOCR_MODEL}@{settings.AI_PADDLEOCR_ENGINE}"

    def extract(self, bundle: ContentBundle) -> ExtractionResult:
        ocr_text = recognize_images(bundle.attachments)
        merged = ContentBundle(
            subject=bundle.subject,
            text="\n".join(part for part in [bundle.text.strip(), ocr_text] if part),
            attachments=bundle.attachments,
            source_label=bundle.source_label,
            planning_timezone=bundle.planning_timezone,
            event_type=bundle.event_type,
            structured_payload=bundle.structured_payload,
            reference_at=bundle.reference_at,
        )
        text_result = text_extractor().extract(merged)
        summary = f"PaddleOCR recognized {len(ocr_text)} image characters, then {text_result.reasoning_summary}"
        return ExtractionResult(
            is_actionable=text_result.is_actionable,
            tasks=text_result.tasks,
            reasoning_summary=summary,
        )


def reset_paddleocr_cache() -> None:
    global _engine, _engine_key
    with _lock:
        _engine = None
        _engine_key = None


def recognize_images(attachments: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for path in image_paths(attachments):
        lines.extend(line.text for line in recognize_image(path))
    return "\n".join(lines)


def recognize_image(path: Path) -> list[OcrLine]:
    engine = _load_engine()
    threshold = float(settings.AI_PADDLEOCR_THRESHOLD)
    lines: list[OcrLine] = []
    for result in engine.predict(str(path), text_rec_score_thresh=threshold):
        lines.extend(_lines_from_result(result, threshold))
    return lines


def _lines_from_result(result: Any, threshold: float) -> list[OcrLine]:
    texts = _result_field(result, "rec_texts")
    scores = _result_field(result, "rec_scores")
    if texts is None:
        return _legacy_lines(result, threshold)

    text_items = list(texts)
    score_items = list(scores) if scores is not None else [1.0] * len(text_items)
    lines: list[OcrLine] = []
    for index, raw_text in enumerate(text_items):
        text = str(raw_text).strip()
        try:
            score = float(score_items[index]) if index < len(score_items) else 1.0
        except (TypeError, ValueError):
            score = 1.0
        if text and score >= threshold:
            lines.append(OcrLine(text=text, score=score))
    return lines


def _result_field(result: Any, name: str) -> Any:
    candidates = [result]
    serialized = getattr(result, "json", None)
    if callable(serialized):
        serialized = serialized()
    if isinstance(serialized, str):
        try:
            serialized = json.loads(serialized)
        except json.JSONDecodeError:
            serialized = None
    if serialized is not None:
        candidates.append(serialized)

    for candidate in candidates:
        if isinstance(candidate, Mapping):
            payload = candidate.get("res", candidate)
            if isinstance(payload, Mapping) and name in payload:
                return payload[name]
        try:
            return candidate[name]
        except (KeyError, TypeError, IndexError, AttributeError):
            continue
    return None


def _legacy_lines(result: Any, threshold: float) -> list[OcrLine]:
    lines: list[OcrLine] = []
    if not isinstance(result, (list, tuple)):
        return lines
    for item in result:
        if isinstance(item, (list, tuple)) and len(item) >= 2 and isinstance(item[1], (list, tuple)):
            text = str(item[1][0]).strip() if item[1] else ""
            try:
                score = float(item[1][1]) if len(item[1]) > 1 else 1.0
            except (TypeError, ValueError):
                score = 1.0
            if text and score >= threshold:
                lines.append(OcrLine(text=text, score=score))
        else:
            lines.extend(_legacy_lines(item, threshold))
    return lines


def _load_engine():
    global _engine, _engine_key
    language = str(settings.AI_PADDLEOCR_LANG)
    model = str(settings.AI_PADDLEOCR_MODEL)
    device = str(settings.AI_PADDLEOCR_DEVICE)
    engine = str(settings.AI_PADDLEOCR_ENGINE)
    key = (language, model, device, engine)
    if _engine is not None and _engine_key == key:
        return _engine
    with _lock:
        if _engine is not None and _engine_key == key:
            return _engine
        try:
            from paddleocr import PaddleOCR
        except ImportError as exc:
            raise RuntimeError(
                "PaddleOCR is not installed. From backend/ run: pip install -r requirements-paddleocr.txt"
            ) from exc
        _engine = PaddleOCR(
            lang=language,
            ocr_version=model,
            device=device,
            engine=engine,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        _engine_key = key
        return _engine
