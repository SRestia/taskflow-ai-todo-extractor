import base64
import hashlib
from pathlib import Path

import pytest

from apps.ai.attachments import attachment_pdf_text, pdf_text
from apps.inbox.services.attachments import (
    SUPPORTED_MIME_TYPES, sniff_mime, store_attachment,
)
from apps.integrations.providers.google.gmail import GmailClient
from apps.integrations.providers.microsoft.outlook import OutlookClient


def minimal_pdf(text="Please send the report by Friday"):
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    bodies = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    parts = [header]
    offsets = []
    for i, body in enumerate(bodies, 1):
        offsets.append(sum(len(p) for p in parts))
        parts.append(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = sum(len(p) for p in parts)
    parts.append(b"xref\n0 %d\n" % (len(bodies) + 1))
    parts.append(b"0000000000 65535 f \n")
    for off in offsets:
        parts.append(b"%010d 00000 n \n" % off)
    parts.append(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(bodies) + 1, xref))
    return b"".join(parts)


def test_sniff_mime_matches_declared_types():
    assert sniff_mime(b"%PDF-1.4 rest") == "application/pdf"
    assert sniff_mime(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert sniff_mime(b"\xff\xd8\xffrest") == "image/jpeg"
    assert sniff_mime(b"GIF89arest") == "image/gif"
    assert sniff_mime(b"RIFF\x00\x00\x00\x00WEBPrest") == "image/webp"
    assert sniff_mime(b"not an image") is None


def test_store_attachment_dedupes_and_rejects_wrong_magic(settings, tmp_path, demo_user):
    settings.MEDIA_ROOT = str(tmp_path)
    data = b"%PDF-1.4 fake"
    first = store_attachment(user_id=demo_user.id, data=data, mime_type="application/pdf")
    second = store_attachment(user_id=demo_user.id, data=data, mime_type="application/pdf")
    assert first is not None and first["checksum"] == hashlib.sha256(data).hexdigest()
    assert first["local_path"].endswith(".pdf")
    assert first == second
    assert len(list((tmp_path / "attachments" / str(demo_user.id)).iterdir())) == 1
    assert Path(first["local_path"]).read_bytes() == data
    # Declared type that the magic bytes do not support must be dropped.
    assert store_attachment(user_id=demo_user.id, data=b"GIF89a", mime_type="application/pdf") is None


def test_store_attachment_never_uses_the_filename(settings, tmp_path, demo_user):
    settings.MEDIA_ROOT = str(tmp_path)
    stored = store_attachment(user_id=demo_user.id, data=b"%PDF-1.4", mime_type="application/pdf")
    assert "../../etc/passwd" not in stored["local_path"]
    assert stored["local_path"].startswith(str(tmp_path / "attachments" / str(demo_user.id)))


def test_pdf_text_reads_generated_pdf_and_handles_corruption(tmp_path):
    path = tmp_path / "fixture.pdf"
    path.write_bytes(minimal_pdf())
    text, reason, pages = pdf_text(path)
    assert text == "Please send the report by Friday"
    assert reason == "" and pages == 1

    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf")
    assert pdf_text(bad)[0] == "" and pdf_text(bad)[1] == "unreadable"
    assert pdf_text(tmp_path / "missing.pdf") == ("", "unreadable", 0)


def test_attachment_pdf_text_adds_marker_and_caps(settings, tmp_path, demo_user):
    settings.MEDIA_ROOT = str(tmp_path)
    pdf = minimal_pdf("task text")
    stored = store_attachment(user_id=demo_user.id, data=pdf, mime_type="application/pdf")
    attachments = [{"mime_type": "application/pdf", "filename": "report.pdf", "local_path": stored["local_path"]},
                   {"mime_type": "image/png", "filename": "photo.png", "local_path": ""}]
    chunk, pdfs, pages = attachment_pdf_text(attachments)
    assert pdfs == 1 and pages == 1
    assert chunk.startswith("[Attachment: report.pdf (PDF, page 1-1)]")
    assert "task text" in chunk
    assert "photo.png" not in chunk


def test_gmail_collect_attachments_bounds_types_sizes_and_count(settings):
    settings.ATTACHMENT_MAX_BYTES = 10
    payload = {"parts": [
        {"filename": "a.pdf", "mimeType": "application/pdf", "body": {"attachmentId": "a1", "size": 5}},
        {"filename": "big.pdf", "mimeType": "application/pdf", "body": {"attachmentId": "b1", "size": 11}},
        {"filename": "c.txt", "mimeType": "text/plain", "body": {"attachmentId": "c1", "size": 5}},
        {"filename": "d.png", "mimeType": "image/png", "body": {"attachmentId": "d1", "size": 5}},
        {"filename": "e.png", "mimeType": "image/png", "body": {"attachmentId": "e1", "size": 5}},
        {"filename": "f.png", "mimeType": "image/png", "body": {"attachmentId": "f1", "size": 5}},
        {"filename": "g.png", "mimeType": "image/png", "body": {"attachmentId": "g1", "size": 5}},
        {"filename": "h.png", "mimeType": "image/png", "body": {"attachmentId": "h1", "size": 5}},
        {"filename": "i.png", "mimeType": "image/png", "body": {"attachmentId": "i1", "size": 5}},
    ]}
    attachments = GmailClient.collect_attachments({"payload": payload})
    collected = [item for item in attachments if not item["metadata"].get("skipped_reason")]
    skipped = {item["filename"]: item["metadata"]["skipped_reason"] for item in attachments if item["metadata"].get("skipped_reason")}
    assert [item["filename"] for item in collected] == ["a.pdf", "d.png", "e.png", "f.png", "g.png"]
    assert skipped == {"big.pdf": "too_large", "c.txt": "unsupported_type", "h.png": "limit", "i.png": "limit"}


def test_outlook_collect_attachments_skips_non_file_and_large(settings):
    settings.ATTACHMENT_MAX_BYTES = 10
    pdf = b"%PDF-1.4"
    listing = {"value": [
        {"@odata.type": "#microsoft.graph.fileAttachment", "id": "id1", "name": "a.pdf", "contentType": "application/pdf", "size": 8, "contentBytes": base64.b64encode(pdf).decode()},
        {"@odata.type": "#microsoft.graph.fileAttachment", "id": "id2", "name": "big.pdf", "contentType": "application/pdf", "size": 12, "contentBytes": base64.b64encode(pdf * 3).decode()},
        {"@odata.type": "#microsoft.graph.fileAttachment", "id": "id3", "name": "c.txt", "contentType": "text/plain", "size": 5, "contentBytes": base64.b64encode(b"hi").decode()},
        {"@odata.type": "#microsoft.graph.itemAttachment", "id": "id4", "name": "d.pdf", "contentType": "application/pdf", "size": 5, "contentBytes": base64.b64encode(pdf).decode()},
        {"@odata.type": "#microsoft.graph.fileAttachment", "id": "id5", "name": "e.pdf", "contentType": "application/pdf", "size": 12},
    ]}
    collected, skipped = OutlookClient.collect_attachments(listing)
    assert [item["filename"] for item in collected] == ["a.pdf"]
    reasons = {item["filename"]: item["metadata"]["skipped_reason"] for item in skipped}
    assert reasons == {"big.pdf": "too_large", "c.txt": "unsupported_type", "d.pdf": "unsupported_type", "e.pdf": "too_large"}


def test_supported_mime_types_match_the_spec():
    assert SUPPORTED_MIME_TYPES == {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp"}
