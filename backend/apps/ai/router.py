from dataclasses import replace

from django.conf import settings

from apps.ai.attachments import attachment_pdf_text
from apps.ai.engine import IMAGES_OCR, IMAGES_OFF, OCR_PROVIDERS, current_engine, ocr_installed, use_engine
from apps.ai.providers import LLM_TEXT_PROVIDERS, ocr_image_texts, ocr_model, text_extractor
from apps.ai.providers.llm_common import attachment_images
from apps.ai.providers.easyocr_vision import EasyOcrVisionExtractor, is_image_attachment
from apps.ai.providers.hybrid_ocr_vision import HybridOcrVisionExtractor
from apps.ai.providers.paddleocr_vision import PaddleOcrVisionExtractor
from apps.ai.schemas import ContentBundle, ExtractionResult, TaskCandidate
from apps.ai.time_extraction import TimeSignal, parse_structured_time
from apps.ai.calendar_import import extract_calendar
from apps.ai.transcripts import extract_transcript
from apps.ai.email_filter import classify_email, filter_email_candidates, FILTER_PROVIDER, FILTER_MODEL
from apps.ai.importance import explicit_importance
from apps.ai.quoted import strip_quoted_reply


class ModelRouter:
    def extract(self, bundle: ContentBundle) -> tuple[ExtractionResult, str, str, str]:
        if bundle.event_type in {"email", "manual_text"}:
            # Current-message grounding still prevents old requests being extracted
            # again. LLMs may compare their time claims with retained reply context.
            original = bundle.text.replace("\r\n", "\n").replace("\r", "\n")
            current = strip_quoted_reply(original, bundle.subject)
            history = original[len(current):].strip() if original.startswith(current) and current != original else ""
            bundle = replace(bundle, text=current, quoted_context=history if current_engine().provider in LLM_TEXT_PROVIDERS else "")
        # Local models need the rule-based email filter; an LLM extractor decides relevance itself.
        llm_judges = current_engine().provider in LLM_TEXT_PROVIDERS
        filtered = None if llm_judges else classify_email(bundle)
        if filtered:
            return ExtractionResult(False, [], filtered.summary), "text", FILTER_PROVIDER, FILTER_MODEL
        if bundle.structured_payload.get("source_kind") == "cloud_transcript":
            extractor = self._text_extractor()
            return extract_transcript(bundle, extractor), _text_route(extractor), extractor.provider, extractor.model
        if bundle.structured_payload.get("content_format") == "icalendar":
            return extract_calendar(bundle.text, bundle.planning_timezone), "calendar", "icalendar", "icalendar-7.3.0"
        structured = parse_structured_time(bundle.structured_payload, bundle.planning_timezone)
        if structured.found:
            # Structured calendar fields win; no model reads the message body.
            return _structured_event(bundle, structured), "calendar", "structured", "calendar-fields-v1"
        # PDF text joins the message inside the content fence. Images go to the text engine
        # itself when it is an API engine, or to the user's separate image engine, which
        # transcribes them into the message; the OCR vision route stays for other engines.
        pdf_chunk, pdfs, pdf_pages = attachment_pdf_text(bundle.attachments)
        if pdf_chunk:
            bundle = replace(bundle, text="\n\n".join(part for part in [bundle.text, pdf_chunk] if part))
        image_engine = current_engine().image
        image_read, transcribed, skipped_note = {}, 0, ""
        if image_engine and any(is_image_attachment(item) for item in bundle.attachments):
            others = [item for item in bundle.attachments if not is_image_attachment(item)]
            if image_engine.provider == IMAGES_OFF:
                bundle = replace(bundle, attachments=others)
            elif image_engine.provider != IMAGES_OCR and not image_engine.api_key:
                bundle = replace(bundle, attachments=others)
                skipped_note = "Images were not read: the image engine has no API key."
            else:
                chunk, transcribed, image_read = _read_images(bundle, image_engine)
                bundle = replace(bundle, text="\n\n".join(part for part in [bundle.text, chunk] if part),
                                 image_text=chunk, attachments=others)
        llm_vision = image_engine is None and current_engine().provider in LLM_TEXT_PROVIDERS - {"qwen35"}
        if any(is_image_attachment(item) for item in bundle.attachments) and not llm_vision:
            route, extractor = "vision", self._vision_extractor()
        else:
            extractor = self._text_extractor()
            route = _text_route(extractor)

        extracted = extractor.extract(bundle)
        images = (len(attachment_images(bundle)) if llm_vision else 0) + transcribed
        read_attachments = {"pdfs": pdfs, "pages": pdf_pages, "images": images}
        note = " ".join(part for part in [_read_note(pdfs, pdf_pages, images, image_read), skipped_note] if part)
        if note:
            extracted = replace(
                extracted,
                reasoning_summary=" ".join(part for part in [extracted.reasoning_summary, note] if part),
                read_attachments=read_attachments,
            )
        if image_read:
            extracted = replace(extracted, image_read=image_read)
        if llm_judges:
            return extracted, route, extractor.provider, extractor.model
        result = filter_email_candidates(bundle, extracted)
        if extracted.tasks and not result.tasks:
            return result, route, FILTER_PROVIDER, FILTER_MODEL
        return result, route, extractor.provider, extractor.model

    def _text_extractor(self):
        return text_extractor()

    def _vision_extractor(self):
        provider = settings.AI_VISION_PROVIDER
        if provider in OCR_PROVIDERS and not ocr_installed():
            return self._text_extractor()  # Optional OCR not installed: images are skipped, the text still extracts.
        if provider == "hybrid_ocr":
            return HybridOcrVisionExtractor()
        if provider == "easyocr":
            return EasyOcrVisionExtractor()
        if provider == "paddleocr":
            return PaddleOcrVisionExtractor()
        if provider == "placeholder":
            return self._text_extractor()
        raise ValueError(f"Unsupported AI_VISION_PROVIDER: {provider}")


def _text_route(extractor) -> str:
    return "mock" if extractor.provider == "mock" else "text"


def _read_images(bundle: ContentBundle, engine) -> tuple[str, int, dict]:
    """The image engine's transcription as one labelled chunk, the image count, and the call's usage."""
    if engine.provider == IMAGES_OCR:
        texts = ocr_image_texts(bundle.attachments)
        read = {"provider": IMAGES_OCR, "model": ocr_model(), "usage": {}}  # Local OCR costs nothing.
    else:
        with use_engine(engine):
            reader = text_extractor()
            texts, usage = reader.read_images(bundle)
        read = {"provider": reader.provider, "model": reader.model, "usage": usage}
    chunk = "\n\n".join(f"[Image {number}]\n{text}" for number, text in enumerate(texts, 1) if text)
    return chunk, len(texts), read


def _read_note(pdfs: int, pages: int, images: int, image_read: dict | None = None) -> str:
    parts = []
    if pdfs:
        parts.append(f"{pdfs} PDF{'s' if pdfs != 1 else ''} ({pages} page{'s' if pages != 1 else ''})")
    if images:
        reader = f" with {image_read['provider']} {image_read['model']}" if image_read else ""
        parts.append(f"{images} image{'s' if images != 1 else ''}{reader}")
    if not parts:
        return ""
    return f"Read {' and '.join(parts)}."


def _structured_event(bundle: ContentBundle, signal: TimeSignal) -> ExtractionResult:
    candidate = TaskCandidate(
        title=(bundle.subject.strip() or "Calendar event")[:255],
        description=bundle.text[:1000],
        assignee="",
        due_at=signal.due_at,
        due_date=signal.due_date,
        starts_at=signal.starts_at,
        ends_at=signal.ends_at,
        review_reasons=signal.review_reasons,
        time_interpretation=signal.interpretation,
        priority="normal",
        ai_importance=explicit_importance(bundle.subject + "\n" + bundle.text),
        confidence=0.99,
        evidence_excerpt=(bundle.text or bundle.subject)[:280],
    )
    return ExtractionResult(
        is_actionable=True,
        tasks=[candidate],
        reasoning_summary="Structured calendar time was preferred over time mentioned in the message body.",
    )
