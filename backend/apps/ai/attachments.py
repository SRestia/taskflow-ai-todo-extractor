"""Read attachment content for extraction. No network; PDF text via pypdf."""
from __future__ import annotations

from pathlib import Path


def pdf_text(path, max_pages=20, max_chars=20000) -> tuple[str, str, int]:
    """Extract text from a PDF.

    Returns ``(text, reason, page_count)``. Encrypted, corrupt or otherwise
    unreadable PDFs return ``("", reason, 0)``; this never raises out of
    extraction.
    """
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
    except Exception:
        return "", "unreadable", 0
    if reader.is_encrypted:
        try:
            if reader.decrypt("") == 0:
                return "", "encrypted", 0
        except Exception:
            return "", "encrypted", 0
    pages = reader.pages[:max_pages]
    chunks: list[str] = []
    for page in pages:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            chunks.append("")
    text = "\n".join(chunks).strip()
    if not text:
        return "", "no_text", len(pages)
    return text[:max_chars], "", len(pages)


def attachment_pdf_text(attachments: list[dict], *, max_chars: int = 20000) -> tuple[str, int, int]:
    """PDF text under ``[Attachment: ...]`` markers, capped at ``max_chars`` total.

    Returns ``(appended_text, pdf_count, page_count)``. Only readable PDFs with
    a real local path are included.
    """
    chunks: list[str] = []
    pdfs = 0
    pages_total = 0
    used = 0
    for item in attachments:
        if str(item.get("mime_type") or "").lower() != "application/pdf":
            continue
        path = Path(str(item.get("local_path") or "")).expanduser()
        if not path.is_file():
            continue
        text, _, pages = pdf_text(path)
        if not text:
            continue
        if used >= max_chars:
            break
        pdfs += 1
        pages_total += pages
        filename = str(item.get("filename") or "attachment.pdf")
        marker = f"[Attachment: {filename} (PDF, page 1-{pages})]"
        chunk = marker + "\n" + text[: max(0, max_chars - used)]
        used += len(chunk)
        chunks.append(chunk)
    return "\n".join(chunks), pdfs, pages_total
