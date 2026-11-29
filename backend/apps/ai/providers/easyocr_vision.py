from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.ai.providers import text_extractor
from apps.ai.schemas import ContentBundle, ExtractionResult

_reader = None
_reader_key: tuple[str, bool] | None = None
_lock = threading.Lock()
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


@dataclass(frozen=True)
class OcrLine:
    text: str
    score: float


class EasyOcrVisionExtractor:
    provider = "easyocr"

    def __init__(self) -> None:
        self.model = str(settings.AI_VISION_MODEL)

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
        summary = f"EasyOCR recognized {len(ocr_text)} image characters, then {text_result.reasoning_summary}"
        return ExtractionResult(
            is_actionable=text_result.is_actionable,
            tasks=text_result.tasks,
            reasoning_summary=summary,
        )


def reset_easyocr_cache() -> None:
    global _reader, _reader_key
    with _lock:
        _reader = None
        _reader_key = None


def recognize_images(attachments: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for path in image_paths(attachments):
        lines.extend(line.text for line in recognize_image(path))
    return "\n".join(lines)


def recognize_image(path: Path) -> list[OcrLine]:
    reader = _load_reader()
    threshold = float(settings.AI_EASYOCR_THRESHOLD)
    lines: list[OcrLine] = []
    for item in reader.readtext(str(path)) or []:
        text, score = _line_from_result(item)
        if text and score >= threshold:
            lines.append(OcrLine(text=text, score=score))
    return lines


def image_paths(attachments: list[dict[str, Any]]) -> list[Path]:
    return [path for _, path in image_attachments(attachments)]


def image_attachments(attachments: list[dict[str, Any]]) -> list[tuple[dict[str, Any], Path]]:
    results: list[tuple[dict[str, Any], Path]] = []
    seen: set[str] = set()
    for item in attachments:
        if not is_image_attachment(item):
            continue
        metadata = item.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        raw = str(item.get("local_path") or metadata.get("local_path") or "")
        path = Path(raw).expanduser() if raw else None
        if path is None or not path.is_file():
            continue
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        results.append((item, path))
    return results


def is_image_attachment(item: dict[str, Any]) -> bool:
    mime = str(item.get("mime_type") or "").lower()
    filename = str(item.get("filename") or "")
    return mime.startswith("image/") or Path(filename).suffix.lower() in IMAGE_SUFFIXES


def _line_from_result(item: Any) -> tuple[str, float]:
    if isinstance(item, dict):
        text = str(item.get("text") or "").strip()
        try:
            score = float(item.get("score") if item.get("score") is not None else 1.0)
        except (TypeError, ValueError):
            score = 1.0
        return text, score
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        text = str(item[1]).strip()
        try:
            score = float(item[2]) if len(item) > 2 else 1.0
        except (TypeError, ValueError):
            score = 1.0
        return text, score
    return "", 0.0


def _load_reader():
    global _reader, _reader_key
    langs = tuple(settings.AI_EASYOCR_LANGS)
    gpu = bool(settings.AI_EASYOCR_GPU)
    key = (",".join(langs), gpu)
    if _reader is not None and _reader_key == key:
        return _reader
    with _lock:
        if _reader is not None and _reader_key == key:
            return _reader
        try:
            import easyocr
        except ImportError as exc:
            raise RuntimeError(
                "EasyOCR is not installed. From backend/ run: pip install -r requirements-easyocr.txt"
            ) from exc
        _reader = easyocr.Reader(list(langs), gpu=gpu, verbose=False)
        _reader_key = key
        return _reader
