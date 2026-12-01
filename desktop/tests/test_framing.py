import asyncio
import json
from pathlib import Path

import pytest

from phonelink.protocol.framing import MAX_FRAME_BYTES, ProtocolError, encode_frame, read_frame

ROOT = Path(__file__).resolve().parents[2]
VECTORS_PATH = ROOT / "shared/test-vectors/control_frames.json"


def _make_reader(data: bytes) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return reader


async def test_encode_and_read_all_shared_vectors():
    vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    assert len(vectors["valid"]) >= 6

    for case in vectors["valid"]:
        encoded = encode_frame(case["message"])
        assert encoded.hex() == case["frame_hex"], f"encode mismatch for {case['name']}"

        # Also verify key-order normalization regardless of input dict insertion order
        reordered = {
            "payload": case["message"]["payload"],
            "ts": case["message"]["ts"],
            "type": case["message"]["type"],
            "id": case["message"]["id"],
            "v": case["message"]["v"],
        }
        assert encode_frame(reordered).hex() == case["frame_hex"]

        decoded = await read_frame(_make_reader(bytes.fromhex(case["frame_hex"])))
        assert decoded == case["message"], f"decode mismatch for {case['name']}"


async def test_read_frame_rejects_all_invalid_frame_lengths():
    vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    for bad_length in vectors["invalid_frame_lengths"]:
        # Feed ONLY the 4-byte header to prove validation rejects before reading/allocating payload
        reader = _make_reader(bad_length.to_bytes(4, "big"))
        with pytest.raises(ProtocolError):
            await read_frame(reader, max_bytes=MAX_FRAME_BYTES)


async def test_read_frame_rejects_truncated_eof():
    # Empty EOF
    with pytest.raises(ProtocolError):
        await read_frame(_make_reader(b""))

    # Truncated 4-byte length header
    with pytest.raises(ProtocolError):
        await read_frame(_make_reader(b"\x00\x00"))

    # Header declares 10 bytes, only 4 bytes follow
    with pytest.raises(ProtocolError):
        await read_frame(_make_reader((10).to_bytes(4, "big") + b"abcd"))


async def test_read_frame_rejects_invalid_utf8():
    bad_utf8 = b"\xff\xfe\xfd\x80"
    frame = len(bad_utf8).to_bytes(4, "big") + bad_utf8
    with pytest.raises(ProtocolError):
        await read_frame(_make_reader(frame))


async def test_read_frame_rejects_invalid_version_and_envelope():
    bad_bodies = [
        b'{"v":2,"id":"1","type":"ping","ts":1,"payload":{}}',
        b'{"v":true,"id":"1","type":"ping","ts":1,"payload":{}}',
        b'{"v":1,"id":"1","type":"ping","ts":1,"payload":null}',
        b'{"v":1,"id":"1","type":"ping","ts":1,"payload":[]}',
        b'{"v":1,"id":"1","type":"","ts":1,"payload":{}}',
        b'{"v":1,"id":"","type":"ping","ts":1,"payload":{}}',
        b'{"v":1,"id":"1","type":"ping","ts":1.5,"payload":{}}',
        b"[1,2,3]",
        b"not-json",
    ]
    for body in bad_bodies:
        frame = len(body).to_bytes(4, "big") + body
        with pytest.raises(ProtocolError):
            await read_frame(_make_reader(frame))
