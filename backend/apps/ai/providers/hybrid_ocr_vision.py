from __future__ import annotations

from pathlib import Path
from typing import Any

from django.conf import settings

from apps.ai.providers import easyocr_vision, paddleocr_vision, text_extractor
from apps.ai.providers.easyocr_vision import OcrLine, image_attachments
from apps.ai.schemas import ContentBundle, ExtractionResult


class HybridOcrVisionExtractor:
    provider = "hybrid_ocr"

    def __init__(self) -> None:
        self.model = (
            f"easyocr:{','.join(settings.AI_EASYOCR_LANGS)}+"
            f"paddleocr:{settings.AI_PADDLEOCR_MODEL}@{settings.AI_PADDLEOCR_ENGINE}"
        )

    def extract(self, bundle: ContentBundle) -> ExtractionResult:
        ocr_text, engines = recognize_images(bundle.attachments)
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
        engine_summary = ", ".join(engines) if engines else "no readable images"
        summary = (
            f"Hybrid OCR recognized {len(ocr_text)} image characters using {engine_summary}, "
            f"then {text_result.reasoning_summary}"
        )
        return ExtractionResult(
            is_actionable=text_result.is_actionable,
            tasks=text_result.tasks,
            reasoning_summary=summary,
        )


def recognize_images(attachments: list[dict[str, Any]]) -> tuple[str, list[str]]:
    text_parts: list[str] = []
    engines: list[str] = []
    for attachment, path in image_attachments(attachments):
        lines, engine = recognize_attachment(attachment, path)
        if lines:
            text_parts.extend(line.text for line in lines)
        engines.append(engine)
    return "\n".join(text_parts), engines


def recognize_attachment(attachment: dict[str, Any], path: Path) -> tuple[list[OcrLine], str]:
    language = _language_hint(attachment)
    if language == "en":
        return easyocr_vision.recognize_image(path), "easyocr(en)"
    if language == "zh":
        return paddleocr_vision.recognize_image(path), "paddleocr(zh)"

    easy_lines = easyocr_vision.recognize_image(path)
    paddle_lines = paddleocr_vision.recognize_image(path)
    if _contains_cjk(paddle_lines):
        return paddle_lines, "paddleocr(auto-cjk)"
    if _average_score(easy_lines) >= float(settings.AI_HYBRID_OCR_ENGLISH_THRESHOLD):
        return easy_lines, "easyocr(auto-en)"
    if _average_score(paddle_lines) > _average_score(easy_lines):
        return paddle_lines, "paddleocr(auto-confidence)"
    return easy_lines, "easyocr(auto-confidence)"


def _language_hint(attachment: dict[str, Any]) -> str:
    metadata = attachment.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    raw = (
        attachment.get("ocr_language")
        or attachment.get("language")
        or attachment.get("lang")
        or metadata.get("ocr_language")
        or metadata.get("language")
        or metadata.get("lang")
        or ""
    )
    language = str(raw).strip().lower().replace("_", "-")
    if language.startswith("en") or language == "english":
        return "en"
    if language.startswith("zh") or language in {"ch", "cn", "chinese", "mixed", "zh-en"}:
        return "zh"
    return ""


def _contains_cjk(lines: list[OcrLine]) -> bool:
    return any("\u3400" <= character <= "\u9fff" for line in lines for character in line.text)


def _average_score(lines: list[OcrLine]) -> float:
    weights = [max(len(line.text.strip()), 1) for line in lines]
    total_weight = sum(weights)
    if not total_weight:
        return 0.0
    return sum(line.score * weight for line, weight in zip(lines, weights)) / total_weight
