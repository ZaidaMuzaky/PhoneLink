"""Canonical length-prefixed UTF-8 JSON framing for the PhoneLink v1 control channel."""

from __future__ import annotations

import asyncio
import json
import time
import uuid

MAX_FRAME_BYTES = 1_048_576
ENVELOPE_KEYS = ("v", "id", "type", "ts", "payload")


class ProtocolError(Exception):
    """Raised when an incoming or outgoing control frame violates the PhoneLink v1 protocol."""


def _validate_envelope(message: object) -> dict:
    if not isinstance(message, dict):
        raise ProtocolError("Frame envelope must be a JSON object")

    v = message.get("v")
    if type(v) is not int or v != 1:
        raise ProtocolError(f"Unsupported protocol version: {v!r}")

    msg_id = message.get("id")
    if not isinstance(msg_id, str) or not msg_id:
        raise ProtocolError("Envelope 'id' must be a non-empty string")

    msg_type = message.get("type")
    if not isinstance(msg_type, str) or not msg_type:
        raise ProtocolError("Envelope 'type' must be a non-empty string")

    ts = message.get("ts")
    if type(ts) is not int:
        raise ProtocolError("Envelope 'ts' must be an integer Unix millisecond timestamp")

    payload = message.get("payload")
    if not isinstance(payload, dict):
        raise ProtocolError("Envelope 'payload' must be a JSON object")

    return {
        "v": v,
        "id": msg_id,
        "type": msg_type,
        "ts": ts,
        "payload": payload,
    }


def make_message(
    msg_type: str,
    payload: dict | None = None,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Create a canonical PhoneLink v1 envelope dictionary."""
    return {
        "v": 1,
        "id": str(uuid.uuid4()) if msg_id is None else msg_id,
        "type": msg_type,
        "ts": int(time.time() * 1000) if ts is None else ts,
        "payload": {} if payload is None else payload,
    }


def encode_frame(message: dict) -> bytes:
    """Encode a PhoneLink v1 control message into `[uint32_be length][canonical UTF-8 JSON]`."""
    canonical = _validate_envelope(message)
    try:
        body = json.dumps(canonical, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"Failed to serialize frame JSON: {exc}") from exc

    length = len(body)
    if not (1 <= length <= MAX_FRAME_BYTES):
        raise ProtocolError(f"Encoded frame length {length} outside valid range 1..{MAX_FRAME_BYTES}")

    return length.to_bytes(4, "big") + body


async def read_frame(reader: asyncio.StreamReader, max_bytes: int = MAX_FRAME_BYTES) -> dict:
    """Read and validate one length-prefixed PhoneLink v1 JSON control frame from `reader`."""
    try:
        header = await reader.readexactly(4)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading frame header") from exc

    length = int.from_bytes(header, "big")
    if length < 1 or length > max_bytes:
        raise ProtocolError(f"Invalid frame length {length} (allowed: 1..{max_bytes})")

    try:
        raw_body = await reader.readexactly(length)
    except (asyncio.IncompleteReadError, EOFError) as exc:
        raise ProtocolError("Unexpected EOF while reading frame payload") from exc

    try:
        text = raw_body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError(f"Frame payload is not valid UTF-8: {exc}") from exc

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"Frame payload is not valid JSON: {exc}") from exc

    return _validate_envelope(parsed)
