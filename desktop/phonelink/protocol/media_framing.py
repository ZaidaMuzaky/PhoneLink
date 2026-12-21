"""Binary framing codec for the PhoneLink v1 Plan 3 H.264 media channel.

Wire format:
    [u32_be len][u8 flags][u64_be pts_us][H.264 Annex-B NAL bytes]

`len` counts the 1-byte `flags` field, 8-byte `pts_us` field, and the NAL payload bytes.
Receivers validate `10 <= len <= max_bytes` and `(flags & ~0x03) == 0` before allocating
the payload buffer.
"""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass

from phonelink.protocol.framing import ProtocolError

MEDIA_FLAG_KEYFRAME = 0x01
MEDIA_FLAG_CONFIG = 0x02
MEDIA_VALID_FLAGS_MASK = 0x03
MEDIA_HEADER_OVERHEAD = 9
MIN_MEDIA_FRAME_BYTES = MEDIA_HEADER_OVERHEAD + 1
MAX_MEDIA_FRAME_BYTES = 4_194_304

_HEADER_STRUCT = struct.Struct(">IBQ")
_FLAGS_PTS_STRUCT = struct.Struct(">BQ")


@dataclass(frozen=True)
class MediaPacket:
    """Decoded binary media-channel packet carrying H.264 Annex-B NAL bytes."""

    flags: int
    pts_us: int
    data: bytes


def encode_media_frame(flags: int, pts_us: int, data: bytes) -> bytes:
    """Encode one media packet into `[u32_be len][u8 flags][u64_be pts_us][data]`."""
    if type(flags) is not int or flags < 0 or flags > 0xFF or (flags & ~MEDIA_VALID_FLAGS_MASK) != 0:
        raise ProtocolError(f"Invalid media flags: {flags!r} (valid mask: 0x{MEDIA_VALID_FLAGS_MASK:02x})")
    if type(pts_us) is not int or pts_us < 0 or pts_us > 0xFFFF_FFFF_FFFF_FFFF:
        raise ProtocolError(f"Invalid media pts_us: {pts_us!r}")
    if not isinstance(data, (bytes, bytearray, memoryview)) or len(data) < 1:
        raise ProtocolError("Media payload data must be non-empty bytes")

    payload = bytes(data)
    frame_len = MEDIA_HEADER_OVERHEAD + len(payload)
    if frame_len < MIN_MEDIA_FRAME_BYTES or frame_len > MAX_MEDIA_FRAME_BYTES:
        raise ProtocolError(
            f"Media frame length {frame_len} outside valid range "
            f"{MIN_MEDIA_FRAME_BYTES}..{MAX_MEDIA_FRAME_BYTES}"
        )

    return _HEADER_STRUCT.pack(frame_len, flags, pts_us) + payload


async def read_media_frame(
    reader: asyncio.StreamReader,
    max_bytes: int = MAX_MEDIA_FRAME_BYTES,
) -> MediaPacket:
    """Read and validate one binary media frame from `reader`."""
    try:
        len_bytes = await reader.readexactly(4)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading media frame length") from exc

    frame_len = int.from_bytes(len_bytes, "big")
    if frame_len < MIN_MEDIA_FRAME_BYTES or frame_len > max_bytes:
        raise ProtocolError(
            f"Invalid media frame length {frame_len} (allowed: {MIN_MEDIA_FRAME_BYTES}..{max_bytes})"
        )

    try:
        meta = await reader.readexactly(MEDIA_HEADER_OVERHEAD)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading media frame header") from exc

    flags, pts_us = _FLAGS_PTS_STRUCT.unpack(meta)
    if (flags & ~MEDIA_VALID_FLAGS_MASK) != 0:
        raise ProtocolError(
            f"Invalid media frame flags 0x{flags:02x} (reserved bits must be 0)"
        )

    payload_len = frame_len - MEDIA_HEADER_OVERHEAD
    try:
        data = await reader.readexactly(payload_len)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading media frame payload") from exc

    return MediaPacket(flags=flags, pts_us=pts_us, data=data)
