"""Checks for uploaded pictures (shop items, project covers).

Raster formats only, identified by their leading bytes. SVG is deliberately
absent: it can carry script, and these files are served from our own origin.
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError

_IMAGE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)


def sniff_image_extension(head: bytes) -> str | None:
    """The file extension for a supported image, judged by content, or ``None``."""
    for signature, extension in _IMAGE_SIGNATURES:
        if head.startswith(signature):
            return extension
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return None


def check_image_upload(upload, *, stem: str):
    """Validate an uploaded picture and rename it ``<stem><real extension>``.

    Raises ``ValidationError`` if it is too big or not a PNG, JPEG, GIF or WebP.
    """
    if upload.size > settings.MAX_UPLOAD_BYTES:
        limit_mb = settings.MAX_UPLOAD_BYTES / (1024 * 1024)
        raise ValidationError(f"The picture must be {limit_mb:g} MB or smaller.")
    upload.seek(0)
    extension = sniff_image_extension(upload.read(16))
    upload.seek(0)
    if extension is None:
        raise ValidationError("Upload a PNG, JPEG, GIF or WebP picture.")
    # Name the stored file after what it really is, not what the client said.
    upload.name = f"{stem}{extension}"
    return upload
