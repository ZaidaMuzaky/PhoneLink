"""Shared-vector parity, validation, and naming tests for Phase 2 Plan 1 file transfer."""

from __future__ import annotations

import asyncio
import json
import struct
import tempfile
from pathlib import Path

from phonelink.protocol.framing import ProtocolError, encode_frame
from phonelink.protocol.transfer_framing import (
    DEFAULT_TRANSFER_CHUNK_BYTES,
    MAX_TRANSFER_FRAME_BYTES,
    MIN_TRANSFER_FRAME_BYTES,
    TRANSFER_FLAG_ABORT,
    TRANSFER_FLAG_DATA,
    TRANSFER_FLAG_EOF,
    TRANSFER_HEADER_OVERHEAD,
    TRANSFER_VALID_FLAGS_MASK,
    TransferPacket,
    encode_transfer_frame,
    read_transfer_frame,
)
from phonelink.state.models import (
    PHASE2_PLAN1_MESSAGE_TYPES,
    TRANSFER_MAX_BYTES_BY_PURPOSE,
    TransferAccept,
    TransferCancel,
    TransferComplete,
    TransferOffer,
    build_transfer_accept,
    build_transfer_cancel,
    build_transfer_complete,
    build_transfer_offer,
    parse_transfer_accept,
    parse_transfer_cancel,
    parse_transfer_complete,
    parse_transfer_offer,
)
from phonelink.transfer.naming import (
    is_valid_transfer_id,
    sanitize_filename,
    unique_destination_path,
)

ROOT = Path(__file__).resolve().parents[2]


def _expect_protocol_error(fn, label: str) -> None:
    try:
        fn()
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def _read_from_bytes(data: bytes, max_bytes: int = MAX_TRANSFER_FRAME_BYTES) -> TransferPacket:
    async def _run() -> TransferPacket:
        reader = asyncio.StreamReader()
        reader.feed_data(data)
        reader.feed_eof()
        return await read_transfer_frame(reader, max_bytes=max_bytes)

    return asyncio.run(_run())


def _expect_read_error(data: bytes, label: str, max_bytes: int = MAX_TRANSFER_FRAME_BYTES) -> None:
    try:
        _read_from_bytes(data, max_bytes=max_bytes)
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def test_phase2_plan1_control_vectors_round_trip():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    by_name = {entry["name"]: entry for entry in vectors["valid"]}

    assert PHASE2_PLAN1_MESSAGE_TYPES == {
        "transfer_offer",
        "transfer_accept",
        "transfer_cancel",
        "transfer_complete",
    }
    assert TRANSFER_MAX_BYTES_BY_PURPOSE == {
        "file": 4_294_967_296,
        "clipboard_image": 20_971_520,
        "photo": 104_857_600,
    }

    def check_round_trip(name: str, builder) -> None:
        entry = by_name[name]
        msg = entry["message"]
        rebuilt = builder(msg["payload"], msg["id"], msg["ts"])
        assert encode_frame(rebuilt).hex() == entry["frame_hex"], f"Hex mismatch for {name}"

    check_round_trip(
        "transfer_offer",
        lambda p, msg_id, ts: (
            (offer := parse_transfer_offer(p))
            and isinstance(offer, TransferOffer)
            and offer.filename == "旅行写真 2026.jpg"
            and build_transfer_offer(
                transfer_id=offer.transfer_id,
                direction=offer.direction,
                purpose=offer.purpose,
                filename=offer.filename,
                mime_type=offer.mime_type,
                size_bytes=offer.size_bytes,
                photo_id=offer.photo_id,
                msg_id=msg_id,
                ts=ts,
            )
        ),
    )
    check_round_trip(
        "transfer_accept",
        lambda p, msg_id, ts: (
            (acc := parse_transfer_accept(p))
            and isinstance(acc, TransferAccept)
            and acc.accepted is True
            and build_transfer_accept(
                transfer_id=acc.transfer_id,
                accepted=acc.accepted,
                reason=acc.reason,
                msg_id=msg_id,
                ts=ts,
            )
        ),
    )
    check_round_trip(
        "transfer_cancel",
        lambda p, msg_id, ts: (
            (cancel := parse_transfer_cancel(p))
            and isinstance(cancel, TransferCancel)
            and cancel.reason == "user_cancelled"
            and build_transfer_cancel(
                transfer_id=cancel.transfer_id,
                reason=cancel.reason,
                msg_id=msg_id,
                ts=ts,
            )
        ),
    )
    check_round_trip(
        "transfer_complete",
        lambda p, msg_id, ts: (
            (done := parse_transfer_complete(p))
            and isinstance(done, TransferComplete)
            and done.saved_name == "旅行写真 2026.jpg"
            and build_transfer_complete(
                transfer_id=done.transfer_id,
                status=done.status,
                bytes_transferred=done.bytes_transferred,
                sha256=done.sha256,
                saved_name=done.saved_name,
                error=done.error,
                msg_id=msg_id,
                ts=ts,
            )
        ),
    )


def test_phase2_plan1_control_validation_rejects_bad_inputs():
    base_offer = {
        "transfer_id": "tx_001",
        "direction": "phone_to_desktop",
        "purpose": "file",
        "filename": "photo.jpg",
        "mime_type": "image/jpeg",
        "size_bytes": 1024,
        "photo_id": "",
    }
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "transfer_id": "bad id"}), "space in id")
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "transfer_id": "a/b"}), "slash in id")
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "direction": "sideways"}), "bad direction")
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "purpose": "video"}), "bad purpose")
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "size_bytes": -1}), "negative size")
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "size_bytes": True}), "bool size")
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "size_bytes": 10.5}), "float size")
    _expect_protocol_error(
        lambda: parse_transfer_offer({**base_offer, "purpose": "clipboard_image", "size_bytes": 20_971_521}),
        "clipboard_image over 20 MiB",
    )
    _expect_protocol_error(
        lambda: parse_transfer_offer({**base_offer, "purpose": "photo", "size_bytes": 104_857_601}),
        "photo over 100 MiB",
    )
    _expect_protocol_error(
        lambda: parse_transfer_offer({**base_offer, "purpose": "file", "size_bytes": 4_294_967_297}),
        "file over 4 GiB",
    )
    _expect_protocol_error(lambda: parse_transfer_offer({**base_offer, "filename": "   "}), "blank filename")

    _expect_protocol_error(
        lambda: parse_transfer_accept({"transfer_id": "tx-1", "accepted": "yes", "reason": "ok"}),
        "non-bool accepted",
    )
    _expect_protocol_error(
        lambda: parse_transfer_accept({"transfer_id": "tx-1", "accepted": False, "reason": "bogus"}),
        "bad accept reason",
    )
    _expect_protocol_error(
        lambda: parse_transfer_cancel({"transfer_id": "tx-1", "reason": "nope"}),
        "bad cancel reason",
    )
    _expect_protocol_error(
        lambda: parse_transfer_complete({
            "transfer_id": "tx-1",
            "status": "unknown",
            "bytes_transferred": 0,
            "sha256": "",
            "saved_name": "",
            "error": "",
        }),
        "bad complete status",
    )
    _expect_protocol_error(
        lambda: parse_transfer_complete({
            "transfer_id": "tx-1",
            "status": "completed",
            "bytes_transferred": 10,
            "sha256": "NOTHEX",
            "saved_name": "a.txt",
            "error": "",
        }),
        "bad sha256",
    )
    _expect_protocol_error(
        lambda: parse_transfer_complete({
            "transfer_id": "tx-1",
            "status": "completed",
            "bytes_transferred": True,
            "sha256": "",
            "saved_name": "a.txt",
            "error": "",
        }),
        "bool bytes_transferred",
    )


def test_transfer_frame_vectors_and_rejections():
    assert TRANSFER_FLAG_DATA == 0x00
    assert TRANSFER_FLAG_EOF == 0x01
    assert TRANSFER_FLAG_ABORT == 0x02
    assert TRANSFER_VALID_FLAGS_MASK == 0x03
    assert TRANSFER_HEADER_OVERHEAD == 9
    assert MIN_TRANSFER_FRAME_BYTES == 9
    assert MAX_TRANSFER_FRAME_BYTES == 1_048_576
    assert DEFAULT_TRANSFER_CHUNK_BYTES == 65_536

    vectors = json.loads((ROOT / "shared/test-vectors/transfer_frames.json").read_text(encoding="utf-8"))
    for entry in vectors["valid"]:
        expected_frame = bytes.fromhex(entry["frame_hex"])
        data = bytes.fromhex(entry["data_hex"])
        encoded = encode_transfer_frame(entry["flags"], entry["offset"], data)
        assert encoded == expected_frame, f"Encoded transfer frame mismatch for {entry['name']}"
        parsed = _read_from_bytes(expected_frame)
        assert parsed == TransferPacket(flags=entry["flags"], offset=entry["offset"], data=data)

    # Pre-allocation length rejections (only 4-byte length prefix supplied)
    for bad_len in vectors["invalid_frame_lengths"]:
        header = bad_len.to_bytes(4, "big")
        _expect_read_error(header, f"invalid transfer length {bad_len}")

    # Pre-allocation flag rejections (only 13-byte header supplied, zero payload bytes)
    for bad_flag in vectors["invalid_flags"]:
        header_only = struct.pack(">IBQ", 41, bad_flag, 0)
        _expect_read_error(header_only, f"invalid transfer flag {bad_flag}")

    # Pre-allocation per-flag payload length rejections (only 13-byte header supplied)
    for bad_len in vectors["invalid_data_payload_lengths"]:
        header_only = struct.pack(">IBQ", TRANSFER_HEADER_OVERHEAD + bad_len, TRANSFER_FLAG_DATA, 0)
        _expect_read_error(header_only, f"DATA payload len {bad_len}")
        _expect_protocol_error(
            lambda l=bad_len: encode_transfer_frame(TRANSFER_FLAG_DATA, 0, b"x" * l),
            f"encode DATA len {bad_len}",
        )

    for bad_len in vectors["invalid_eof_payload_lengths"]:
        header_only = struct.pack(">IBQ", TRANSFER_HEADER_OVERHEAD + bad_len, TRANSFER_FLAG_EOF, 0)
        _expect_read_error(header_only, f"EOF payload len {bad_len}")
        _expect_protocol_error(
            lambda l=bad_len: encode_transfer_frame(TRANSFER_FLAG_EOF, 0, b"x" * l),
            f"encode EOF len {bad_len}",
        )

    for bad_len in vectors["invalid_abort_payload_lengths"]:
        header_only = struct.pack(">IBQ", TRANSFER_HEADER_OVERHEAD + bad_len, TRANSFER_FLAG_ABORT, 0)
        _expect_read_error(header_only, f"ABORT payload len {bad_len}")
        _expect_protocol_error(
            lambda l=bad_len: encode_transfer_frame(TRANSFER_FLAG_ABORT, 0, b"x" * l),
            f"encode ABORT len {bad_len}",
        )

    # Truncated stream & invalid encode args
    _expect_read_error(b"\x00\x00", "truncated length")
    _expect_read_error(struct.pack(">IBQ", 15, TRANSFER_FLAG_DATA, 0) + b"\x01\x02", "truncated payload")
    _expect_protocol_error(lambda: encode_transfer_frame(True, 0, b"\x01"), "bool flags")
    _expect_protocol_error(lambda: encode_transfer_frame(0, True, b"\x01"), "bool offset")
    _expect_protocol_error(lambda: encode_transfer_frame(0, -1, b"\x01"), "negative offset")
    _expect_protocol_error(lambda: encode_transfer_frame(3, 0, b""), "combined flags 0x03")


def test_transfer_naming_sanitization_and_deduplication():
    assert is_valid_transfer_id("tx-2026_ABC-001") is True
    assert is_valid_transfer_id("a" * 128) is True
    for bad_id in ["", "has space", "a/b", "..", "a..b", "a" * 129, "tx\n"]:
        assert is_valid_transfer_id(bad_id) is False, f"Expected invalid transfer_id: {bad_id!r}"

    assert sanitize_filename("../etc/passwd") == "passwd"
    assert sanitize_filename("a/b\\c.txt") == "c.txt"
    assert sanitize_filename("..hidden") == "hidden"
    assert sanitize_filename("bad\u0000name.png") == "badname.png"
    assert sanitize_filename("ctrl\x07\x1fname\x7f.bin") == "ctrlname.bin"
    assert sanitize_filename("") == "file"
    assert sanitize_filename("   ...  ") == "file"
    assert sanitize_filename("a/b/") == "file"

    long_utf8 = ("あ" * 100) + ".jpg"  # 300 UTF-8 bytes + 4 bytes extension
    sanitized_utf8 = sanitize_filename(long_utf8)
    assert sanitized_utf8.endswith(".jpg")
    encoded_utf8 = sanitized_utf8.encode("utf-8")
    assert len(encoded_utf8) <= 255
    assert encoded_utf8.decode("utf-8") == sanitized_utf8

    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        p0 = unique_destination_path(dest, "report.pdf")
        assert p0.name == "report.pdf"
        p0.write_bytes(b"0")

        p1 = unique_destination_path(dest, "report.pdf")
        assert p1.name == "report (1).pdf"
        p1.write_bytes(b"1")

        p2 = unique_destination_path(dest, "report.pdf")
        assert p2.name == "report (2).pdf"
