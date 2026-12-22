"""Safe transfer identifier validation, filename sanitization, and collision naming."""

from __future__ import annotations

import re
from pathlib import Path

MAX_FILENAME_UTF8_BYTES = 255
_TRANSFER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}\Z", re.ASCII)


def is_valid_transfer_id(transfer_id: str) -> bool:
    """Return True iff `transfer_id` matches `^[A-Za-z0-9_-]{1,128}$`."""
    if not isinstance(transfer_id, str):
        return False
    return _TRANSFER_ID_RE.match(transfer_id) is not None


def _truncate_utf8_chars(text: str, max_bytes: int) -> str:
    """Truncate `text` to at most `max_bytes` UTF-8 bytes on a code-point boundary."""
    if max_bytes <= 0:
        return ""
    used = 0
    end = 0
    for ch in text:
        size = len(ch.encode("utf-8"))
        if used + size > max_bytes:
            break
        used += size
        end += 1
    return text[:end]


def _truncate_preserving_extension(name: str, max_bytes: int = MAX_FILENAME_UTF8_BYTES) -> str:
    if len(name.encode("utf-8")) <= max_bytes:
        return name
    dot_idx = name.rfind(".")
    if 0 < dot_idx < len(name) - 1:
        stem = name[:dot_idx]
        ext = name[dot_idx:]
        ext_bytes = len(ext.encode("utf-8"))
        if ext_bytes < max_bytes:
            return _truncate_utf8_chars(stem, max_bytes - ext_bytes) + ext
    return _truncate_utf8_chars(name, max_bytes)


def sanitize_filename(raw_name: str, fallback: str = "file") -> str:
    """Sanitize an untrusted filename into a single safe UTF-8 basename (`<= 255` bytes)."""
    safe_fallback = fallback or "file"
    if not isinstance(raw_name, str):
        return safe_fallback

    # Strip NUL bytes and ASCII control characters before path splitting.
    cleaned = "".join(ch for ch in raw_name if 0x20 <= ord(ch) != 0x7F)
    # Strip any Unix or Windows directory components.
    base = cleaned.replace("\\", "/").split("/")[-1]

    # Repeatedly strip leading dots/whitespace and trailing whitespace.
    while True:
        updated = base.lstrip(". \t\r\n").rstrip(" \t\r\n")
        if updated == base:
            break
        base = updated

    if not base:
        return safe_fallback

    return _truncate_preserving_extension(base, MAX_FILENAME_UTF8_BYTES)


def _split_stem_and_suffix(filename: str) -> tuple[str, str]:
    dot_idx = filename.rfind(".")
    if 0 < dot_idx < len(filename) - 1:
        return filename[:dot_idx], filename[dot_idx:]
    return filename, ""


def unique_destination_path(directory: Path, filename: str) -> Path:
    """Return a non-existing path in `directory`, adding ` (1)`, ` (2)`, ... on collisions."""
    safe_name = sanitize_filename(filename)
    candidate = directory / safe_name
    if not candidate.exists():
        return candidate

    stem, suffix = _split_stem_and_suffix(safe_name)
    suffix_bytes = len(suffix.encode("utf-8"))
    counter = 1
    while True:
        tag = f" ({counter})"
        tag_bytes = len(tag.encode("utf-8"))
        max_stem_bytes = MAX_FILENAME_UTF8_BYTES - tag_bytes - suffix_bytes
        if max_stem_bytes > 0:
            candidate_name = f"{_truncate_utf8_chars(stem, max_stem_bytes)}{tag}{suffix}"
        else:
            candidate_name = _truncate_utf8_chars(f"{stem}{tag}{suffix}", MAX_FILENAME_UTF8_BYTES)
        candidate = directory / candidate_name
        if not candidate.exists():
            return candidate
        counter += 1
