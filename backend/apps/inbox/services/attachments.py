"""Attachment byte storage shared by provider fetch and manual upload.

Bytes are verified against their declared MIME type by magic number, deduped by
sha256, and stored under ``MEDIA_ROOT/attachments/<user_id>/<sha256>.<ext>``.
The filename is never used for the path.
"""
import hashlib
from pathlib import Path

from django.conf import settings

MIME_EXTENSIONS = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}

SUPPORTED_MIME_TYPES = frozenset(MIME_EXTENSIONS)


def is_supported_mime(mime_type: str) -> bool:
    return (mime_type or "").lower() in SUPPORTED_MIME_TYPES


def attachment_extension(mime_type: str) -> str:
    return MIME_EXTENSIONS.get((mime_type or "").lower(), "")


def sniff_mime(data: bytes) -> str | None:
    """The real type from magic bytes, or None when nothing known matches."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def store_attachment(*, user_id: int, data: bytes, mime_type: str) -> dict | None:
    """Verify magic bytes and dedupe-store the bytes under MEDIA_ROOT.

    Returns ``{"local_path", "checksum", "size_bytes", "mime_type"}`` on success,
    or ``None`` when the bytes do not match the declared MIME type.
    """
    mime_type = (mime_type or "").lower()
    if sniff_mime(data) != mime_type:
        return None
    digest = hashlib.sha256(data).hexdigest()
    directory = Path(settings.MEDIA_ROOT) / "attachments" / str(user_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{digest}{attachment_extension(mime_type)}"
    if not path.exists():
        path.write_bytes(data)
    return {
        "local_path": str(path),
        "checksum": digest,
        "size_bytes": len(data),
        "mime_type": mime_type,
    }
