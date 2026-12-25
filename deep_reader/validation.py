"""
DARCK NEURAL CORE — Safe File Validation (Phase 04)
Enforces size limits, filename sanitization, extension allowlists, magic bytes,
zip-bomb limits for DOCX, and null-byte checks for text formats.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Optional, Tuple

from .models import EXTENSION_TO_FORMAT, ReaderConfig

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\- ]+")
_TEXT_FORMATS = frozenset({"html", "txt", "md", "json", "csv"})


class ValidationError(ValueError):
    """Raised when an input file fails safety or format validation."""


def sanitize_filename(filename: str) -> str:
    """Strip directory traversal and unsafe characters from uploaded filenames."""
    base = Path(filename or "document.txt").name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip(" ._")
    if not cleaned:
        cleaned = "document.txt"
    return cleaned[:160]


def detect_format(filename: str, explicit_format: Optional[str] = None) -> str:
    if explicit_format:
        norm = explicit_format.strip().lower().lstrip(".")
        if norm == "htm":
            norm = "html"
        elif norm == "markdown":
            norm = "md"
        if norm not in EXTENSION_TO_FORMAT.values():
            raise ValidationError(f"Unsupported format '{explicit_format}'.")
        return norm

    ext = Path(filename).suffix.lower()
    fmt = EXTENSION_TO_FORMAT.get(ext)
    if fmt is None:
        raise ValidationError(
            f"Unsupported file extension '{ext or 'none'}'. Supported: {', '.join(sorted(EXTENSION_TO_FORMAT.keys()))}."
        )
    return fmt


def validate_document_input(
    filename: str,
    data: bytes,
    config: ReaderConfig,
    explicit_format: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Validate filename, byte length, magic bytes, and structural safety.
    Returns (sanitized_filename, canonical_format).
    """
    if not isinstance(data, (bytes, bytearray)):
        raise ValidationError("Document payload must be bytes.")
    raw = bytes(data)
    if len(raw) == 0:
        raise ValidationError("Document is empty (0 bytes).")
    if len(raw) > config.max_file_bytes:
        limit_mb = config.max_file_bytes / (1024 * 1024)
        raise ValidationError(f"File exceeds size limit ({len(raw)} bytes > {limit_mb:.1f} MB).")

    safe_name = sanitize_filename(filename)
    fmt = detect_format(safe_name, explicit_format=explicit_format)

    if fmt == "pdf":
        if not raw.lstrip()[:8].startswith(b"%PDF-"):
            raise ValidationError("Invalid PDF file: missing %PDF- header signature.")

    elif fmt == "docx":
        if not raw.startswith(b"PK\x03\x04"):
            raise ValidationError("Invalid DOCX file: missing ZIP/OOXML signature.")
        _validate_docx_archive(raw, config)

    elif fmt in _TEXT_FORMATS:
        # Reject binary executables or null-byte payloads disguised as text
        if b"\x00" in raw[:4096]:
            raise ValidationError(f"Binary null bytes detected inside '{fmt.upper()}' text file.")

    return safe_name, fmt


def _validate_docx_archive(raw: bytes, config: ReaderConfig) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            infos = zf.infolist()
            if len(infos) > config.max_docx_entries:
                raise ValidationError(f"DOCX archive exceeds max entry count ({config.max_docx_entries}).")
            total_uncompressed = 0
            names = set()
            for info in infos:
                # Reject path traversal inside archive members
                if info.filename.startswith("/") or ".." in Path(info.filename).parts:
                    raise ValidationError("Unsafe path detected inside DOCX archive.")
                total_uncompressed += info.file_size
                if total_uncompressed > config.max_docx_uncompressed_bytes:
                    raise ValidationError("DOCX uncompressed content exceeds safety limit (possible zip bomb).")
                names.add(info.filename)
            if "word/document.xml" not in names:
                raise ValidationError("Invalid DOCX archive: missing word/document.xml.")
    except zipfile.BadZipFile as exc:
        raise ValidationError(f"Corrupted DOCX archive: {exc}") from exc
