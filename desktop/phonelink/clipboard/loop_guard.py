"""Pure-stdlib clipboard hashing, magic-byte sniffing, sensitivity check, and loop guard."""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


def sha256_hex(data: bytes) -> str:
    """Return the lowercase 64-char hexadecimal SHA-256 digest of `data`."""
    return hashlib.sha256(data).hexdigest()


def detect_image_mime(header: bytes) -> str | None:
    """Sniff PNG, JPEG, or WebP magic bytes from `header`; return `None` otherwise."""
    if header.startswith(_PNG_MAGIC):
        return "image/png"
    if header.startswith(_JPEG_MAGIC):
        return "image/jpeg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    return None


def is_sensitive_clip(extras_flag: bool) -> bool:
    """Return whether a clipboard entry is marked sensitive and must not be synced."""
    return bool(extras_flag)


def _normalize_hash(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    lowered = value.lower()
    if _SHA256_HEX_RE.match(lowered) is None:
        return None
    return lowered


class ClipboardLoopGuard:
    """Suppresses remote clipboard echoes and duplicate local sends within a time window."""

    def __init__(
        self,
        *,
        dedupe_window_seconds: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._dedupe_window_seconds = dedupe_window_seconds
        self._clock = clock
        self._last_remote_hash: str | None = None
        self._last_sent_hash: str | None = None
        self._last_sent_ts: float | None = None

    def record_remote(self, sha256_hex: str) -> None:
        """Record the SHA-256 hash of a clip received from the remote peer."""
        normalized = _normalize_hash(sha256_hex)
        if normalized is not None:
            self._last_remote_hash = normalized

    def record_sent(self, sha256_hex: str) -> None:
        """Record the SHA-256 hash of a local clip sent to the remote peer."""
        normalized = _normalize_hash(sha256_hex)
        if normalized is not None:
            self._last_sent_hash = normalized
            self._last_sent_ts = self._clock()

    def should_send_local(self, sha256_hex: str, *, force: bool = False) -> bool:
        """Return whether a local clip with `sha256_hex` should be sent to the peer."""
        normalized = _normalize_hash(sha256_hex)
        if normalized is None:
            return False
        if force:
            return True
        if self._last_remote_hash == normalized:
            return False
        if (
            self._last_sent_hash == normalized
            and self._last_sent_ts is not None
            and (self._clock() - self._last_sent_ts) < self._dedupe_window_seconds
        ):
            return False
        return True
