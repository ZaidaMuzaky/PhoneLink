"""Binary framing codec for the PhoneLink v1 Phase 2 Plan 1 file transfer channel.

Wire format:
    [u32_be len][u8 flags][u64_be offset][payload bytes]

`len` counts the 1-byte `flags` field, 8-byte `offset` field, and payload bytes.
Receivers validate `9 <= len <= max_bytes`, `(flags & ~0x03) == 0`, `flags != 0x03`,
and per-flag payload lengths (`DATA`: >= 1, `EOF`: == 32, `ABORT`: == 0) before
allocating the payload buffer.
"""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass

from phonelink.protocol.framing import ProtocolError

TRANSFER_FLAG_DATA = 0x00
TRANSFER_FLAG_EOF = 0x01
TRANSFER_FLAG_ABORT = 0x02
TRANSFER_VALID_FLAGS_MASK = 0x03
TRANSFER_HEADER_OVERHEAD = 9
MIN_TRANSFER_FRAME_BYTES = TRANSFER_HEADER_OVERHEAD
MAX_TRANSFER_FRAME_BYTES = 1_048_576
DEFAULT_TRANSFER_CHUNK_BYTES = 65_536
TRANSFER_SHA256_BYTES = 32

_HEADER_STRUCT = struct.Struct(">IBQ")
_FLAGS_OFFSET_STRUCT = struct.Struct(">BQ")


@dataclass(frozen=True)
class TransferPacket:
    """Decoded binary transfer-channel packet."""

    flags: int
    offset: int
    data: bytes


def _validate_flags_and_payload_len(flags: int, payload_len: int) -> None:
    if (flags & ~TRANSFER_VALID_FLAGS_MASK) != 0 or flags == 0x03:
        raise ProtocolError(
            f"Invalid transfer frame flags 0x{flags:02x} (expected 0x00, 0x01, or 0x02)"
        )
    if flags == TRANSFER_FLAG_DATA:
        if payload_len < 1:
            raise ProtocolError("Transfer DATA frame payload must be non-empty")
    elif flags == TRANSFER_FLAG_EOF:
        if payload_len != TRANSFER_SHA256_BYTES:
            raise ProtocolError(
                f"Transfer EOF frame payload must be {TRANSFER_SHA256_BYTES} bytes, got {payload_len}"
            )
    elif flags == TRANSFER_FLAG_ABORT:
        if payload_len != 0:
            raise ProtocolError(
                f"Transfer ABORT frame payload must be 0 bytes, got {payload_len}"
            )


def encode_transfer_frame(flags: int, offset: int, data: bytes) -> bytes:
    """Encode one transfer packet into `[u32_be len][u8 flags][u64_be offset][data]`."""
    if type(flags) is not int or flags < 0 or flags > 0xFF:
        raise ProtocolError(f"Invalid transfer flags: {flags!r}")
    if type(offset) is not int or offset < 0 or offset > 0xFFFF_FFFF_FFFF_FFFF:
        raise ProtocolError(f"Invalid transfer offset: {offset!r}")
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ProtocolError("Transfer payload data must be bytes")

    payload = bytes(data)
    _validate_flags_and_payload_len(flags, len(payload))

    frame_len = TRANSFER_HEADER_OVERHEAD + len(payload)
    if frame_len < MIN_TRANSFER_FRAME_BYTES or frame_len > MAX_TRANSFER_FRAME_BYTES:
        raise ProtocolError(
            f"Transfer frame length {frame_len} outside valid range "
            f"{MIN_TRANSFER_FRAME_BYTES}..{MAX_TRANSFER_FRAME_BYTES}"
        )

    return _HEADER_STRUCT.pack(frame_len, flags, offset) + payload


async def read_transfer_frame(
    reader: asyncio.StreamReader,
    max_bytes: int = MAX_TRANSFER_FRAME_BYTES,
) -> TransferPacket:
    """Read and validate one binary transfer frame from `reader`."""
    try:
        len_bytes = await reader.readexactly(4)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading transfer frame length") from exc

    frame_len = int.from_bytes(len_bytes, "big")
    if frame_len < MIN_TRANSFER_FRAME_BYTES or frame_len > max_bytes:
        raise ProtocolError(
            f"Invalid transfer frame length {frame_len} "
            f"(allowed: {MIN_TRANSFER_FRAME_BYTES}..{max_bytes})"
        )

    try:
        meta = await reader.readexactly(TRANSFER_HEADER_OVERHEAD)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading transfer frame header") from exc

    flags, offset = _FLAGS_OFFSET_STRUCT.unpack(meta)
    payload_len = frame_len - TRANSFER_HEADER_OVERHEAD
    _validate_flags_and_payload_len(flags, payload_len)

    if payload_len == 0:
        return TransferPacket(flags=flags, offset=offset, data=b"")

    try:
        data = await reader.readexactly(payload_len)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading transfer frame payload") from exc

    return TransferPacket(flags=flags, offset=offset, data=data)
