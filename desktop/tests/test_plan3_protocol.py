"""Shared-vector parity and validation tests for Plan 3 control models and binary media framing."""

from __future__ import annotations

import asyncio
import json
import struct
from pathlib import Path

from phonelink.protocol.framing import ProtocolError, encode_frame
from phonelink.protocol.media_framing import (
    MAX_MEDIA_FRAME_BYTES,
    MEDIA_FLAG_CONFIG,
    MEDIA_FLAG_KEYFRAME,
    MEDIA_HEADER_OVERHEAD,
    MEDIA_VALID_FLAGS_MASK,
    MediaPacket,
    encode_media_frame,
    read_media_frame,
)
from phonelink.state.models import (
    MAX_TEXT_INPUT_CHARS,
    NORM_COORD_MAX,
    PLAN3_MESSAGE_TYPES,
    InputEvent,
    ScreenConfig,
    ScreenStartRequest,
    ScreenStopNotice,
    build_input_nav_action,
    build_input_scroll,
    build_input_swipe,
    build_input_tap,
    build_input_text,
    build_request_keyframe,
    build_screen_start,
    build_screen_stop,
    parse_input_event,
    parse_request_keyframe,
    parse_screen_config,
    parse_screen_start,
    parse_screen_stop,
)

ROOT = Path(__file__).resolve().parents[2]


def _expect_protocol_error(fn, label: str) -> None:
    try:
        fn()
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def _read_from_bytes(data: bytes):
    async def _run():
        reader = asyncio.StreamReader()
        reader.feed_data(data)
        reader.feed_eof()
        return await read_media_frame(reader)

    return asyncio.run(_run())


def _expect_read_error(data: bytes, label: str) -> None:
    try:
        _read_from_bytes(data)
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def test_plan3_control_vectors_round_trip():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    by_name = {entry["name"]: entry for entry in vectors["valid"]}

    assert PLAN3_MESSAGE_TYPES == {
        "screen_start",
        "screen_stop",
        "screen_config",
        "request_keyframe",
        "input_event",
    }

    def check_round_trip(name: str, builder) -> None:
        entry = by_name[name]
        msg = entry["message"]
        rebuilt = builder(msg["payload"], msg["id"], msg["ts"])
        assert encode_frame(rebuilt).hex() == entry["frame_hex"], f"Hex mismatch for {name}"

    check_round_trip(
        "screen_start",
        lambda p, msg_id, ts: (
            (req := parse_screen_start(p))
            and isinstance(req, ScreenStartRequest)
            and build_screen_start(
                max_size=req.max_size,
                fps=req.fps,
                bitrate_bps=req.bitrate_bps,
                msg_id=msg_id,
                ts=ts,
            )
        ),
    )
    check_round_trip(
        "screen_stop",
        lambda p, msg_id, ts: (
            (notice := parse_screen_stop(p))
            and isinstance(notice, ScreenStopNotice)
            and build_screen_stop(reason=notice.reason, msg_id=msg_id, ts=ts)
        ),
    )

    cfg_entry = by_name["screen_config"]
    cfg = parse_screen_config(cfg_entry["message"]["payload"])
    assert isinstance(cfg, ScreenConfig)
    assert cfg.active is True
    assert cfg.width == 720
    assert cfg.height == 1600
    assert cfg.rotation == 0
    assert cfg.accessibility_enabled is True
    assert cfg.state == "streaming"
    assert cfg.reason == ""
    idle = ScreenConfig.idle()
    assert idle.active is False and idle.state == "idle" and idle.width == 0 and idle.height == 0

    check_round_trip(
        "request_keyframe",
        lambda p, msg_id, ts: (
            parse_request_keyframe(p) is None
            and build_request_keyframe(msg_id=msg_id, ts=ts)
        ),
    )
    check_round_trip(
        "input_event_tap",
        lambda p, msg_id, ts: (
            (ev := parse_input_event(p))
            and isinstance(ev, InputEvent)
            and build_input_tap(ev.x, ev.y, duration_ms=ev.duration_ms, msg_id=msg_id, ts=ts)
        ),
    )
    check_round_trip(
        "input_event_swipe",
        lambda p, msg_id, ts: (
            (ev := parse_input_event(p))
            and build_input_swipe(
                ev.x, ev.y, ev.end_x, ev.end_y, duration_ms=ev.duration_ms, msg_id=msg_id, ts=ts
            )
        ),
    )
    check_round_trip(
        "input_event_scroll",
        lambda p, msg_id, ts: (
            (ev := parse_input_event(p))
            and build_input_scroll(
                ev.x, ev.y, ev.dx, ev.dy, duration_ms=ev.duration_ms, msg_id=msg_id, ts=ts
            )
        ),
    )
    check_round_trip(
        "input_event_nav_action",
        lambda p, msg_id, ts: (
            (ev := parse_input_event(p))
            and build_input_nav_action(ev.action, msg_id=msg_id, ts=ts)
        ),
    )
    check_round_trip(
        "input_event_text_input",
        lambda p, msg_id, ts: (
            (ev := parse_input_event(p))
            and ev.text == "Hello 你好"
            and build_input_text(text=ev.text, key=ev.key, msg_id=msg_id, ts=ts)
        ),
    )


def test_plan3_control_validation_rejects_bad_inputs():
    assert NORM_COORD_MAX == 10_000
    assert MAX_TEXT_INPUT_CHARS == 512

    # screen_start bounds & types
    _expect_protocol_error(lambda: parse_screen_start({"max_size": 359, "fps": 30, "bitrate_bps": 1_000_000}), "max_size too low")
    _expect_protocol_error(lambda: parse_screen_start({"max_size": 2161, "fps": 30, "bitrate_bps": 1_000_000}), "max_size too high")
    _expect_protocol_error(lambda: parse_screen_start({"max_size": 1080.0, "fps": 30, "bitrate_bps": 1_000_000}), "max_size float")
    _expect_protocol_error(lambda: parse_screen_start({"max_size": True, "fps": 30, "bitrate_bps": 1_000_000}), "max_size bool")
    _expect_protocol_error(lambda: parse_screen_start({"max_size": 1080, "fps": 14, "bitrate_bps": 1_000_000}), "fps too low")
    _expect_protocol_error(lambda: parse_screen_start({"max_size": 1080, "fps": 61, "bitrate_bps": 1_000_000}), "fps too high")
    _expect_protocol_error(lambda: parse_screen_start({"max_size": 1080, "fps": 30, "bitrate_bps": 499_999}), "bitrate too low")
    _expect_protocol_error(lambda: parse_screen_start({"max_size": 1080, "fps": 30, "bitrate_bps": 12_000_001}), "bitrate too high")

    # screen_stop reason
    _expect_protocol_error(lambda: parse_screen_stop({"reason": "bogus"}), "bad stop reason")

    # screen_config rotation, state, dimensions
    _expect_protocol_error(
        lambda: parse_screen_config({
            "active": True,
            "width": 720,
            "height": 1600,
            "rotation": 45,
            "accessibility_enabled": True,
            "state": "streaming",
            "reason": "",
        }),
        "bad rotation",
    )
    _expect_protocol_error(
        lambda: parse_screen_config({
            "active": True,
            "width": 720,
            "height": 1600,
            "rotation": True,
            "accessibility_enabled": True,
            "state": "streaming",
            "reason": "",
        }),
        "bool rotation",
    )
    _expect_protocol_error(
        lambda: parse_screen_config({
            "active": True,
            "width": 4321,
            "height": 1600,
            "rotation": 0,
            "accessibility_enabled": True,
            "state": "streaming",
            "reason": "",
        }),
        "width out of range",
    )
    _expect_protocol_error(
        lambda: parse_screen_config({
            "active": True,
            "width": 720,
            "height": 1600,
            "rotation": 0,
            "accessibility_enabled": True,
            "state": "unknown",
            "reason": "",
        }),
        "bad state",
    )

    # input_event: floats, booleans, out-of-range ints
    _expect_protocol_error(lambda: parse_input_event({"kind": "tap", "x": 5000.5, "y": 5000, "duration_ms": 50}), "tap float x")
    _expect_protocol_error(lambda: parse_input_event({"kind": "tap", "x": True, "y": 5000, "duration_ms": 50}), "tap bool x")
    _expect_protocol_error(lambda: parse_input_event({"kind": "tap", "x": 10001, "y": 5000, "duration_ms": 50}), "tap x > 10000")
    _expect_protocol_error(lambda: parse_input_event({"kind": "tap", "x": -1, "y": 5000, "duration_ms": 50}), "tap x < 0")
    _expect_protocol_error(lambda: parse_input_event({"kind": "tap", "x": 5000, "y": 5000, "duration_ms": 9}), "tap dur < 10")
    _expect_protocol_error(lambda: parse_input_event({"kind": "tap", "x": 5000, "y": 5000, "duration_ms": 2001}), "tap dur > 2000")
    _expect_protocol_error(lambda: parse_input_event({"kind": "swipe", "x": 0, "y": 0, "end_x": 10000, "end_y": 10000, "duration_ms": 19}), "swipe dur < 20")
    _expect_protocol_error(lambda: parse_input_event({"kind": "scroll", "x": 0, "y": 0, "dx": -10001, "dy": 0, "duration_ms": 100}), "scroll dx < -10000")
    _expect_protocol_error(lambda: parse_input_event({"kind": "scroll", "x": 0, "y": 0, "dx": 0, "dy": 10001, "duration_ms": 100}), "scroll dy > 10000")
    _expect_protocol_error(lambda: parse_input_event({"kind": "nav_action", "action": "power"}), "bad nav_action")
    _expect_protocol_error(lambda: parse_input_event({"kind": "pinch"}), "unknown kind")

    # text_input XOR and length limits
    _expect_protocol_error(lambda: parse_input_event({"kind": "text_input", "text": "", "key": ""}), "text_input both empty")
    _expect_protocol_error(lambda: parse_input_event({"kind": "text_input", "text": "abc", "key": "enter"}), "text_input both set")
    _expect_protocol_error(lambda: parse_input_event({"kind": "text_input", "text": "", "key": "escape"}), "text_input bad key")
    _expect_protocol_error(lambda: parse_input_event({"kind": "text_input", "text": "x" * 513, "key": ""}), "text_input too long")


def test_media_frame_vectors_and_rejections():
    assert MEDIA_FLAG_KEYFRAME == 0x01
    assert MEDIA_FLAG_CONFIG == 0x02
    assert MEDIA_VALID_FLAGS_MASK == 0x03
    assert MEDIA_HEADER_OVERHEAD == 9
    assert MAX_MEDIA_FRAME_BYTES == 4_194_304

    vectors = json.loads((ROOT / "shared/test-vectors/media_frames.json").read_text(encoding="utf-8"))
    for entry in vectors["valid"]:
        expected_frame = bytes.fromhex(entry["frame_hex"])
        data = bytes.fromhex(entry["data_hex"])
        encoded = encode_media_frame(entry["flags"], entry["pts_us"], data)
        assert encoded == expected_frame, f"Encoded media frame mismatch for {entry['name']}"
        parsed = _read_from_bytes(expected_frame)
        assert parsed == MediaPacket(flags=entry["flags"], pts_us=entry["pts_us"], data=data)

    # Reject invalid frame lengths before reading payload bytes (only 4-byte header provided)
    for bad_len in vectors["invalid_frame_lengths"]:
        header = bad_len.to_bytes(4, "big")
        _expect_read_error(header, f"invalid media length {bad_len}")

    # Reject reserved flags before reading payload bytes (length + flags + pts only, no NAL body)
    for bad_flag in vectors["invalid_flags"]:
        header_only = struct.pack(">IBQ", 12, bad_flag, 0)
        _expect_read_error(header_only, f"invalid media flag {bad_flag}")

    # Truncated stream
    _expect_read_error(b"\x00\x00", "truncated media header")
    _expect_read_error(struct.pack(">IBQ", 15, 0, 100) + b"\x01\x02", "truncated media payload")

    # Encode rejections
    _expect_protocol_error(lambda: encode_media_frame(4, 0, b"\x01"), "encode bad flag")
    _expect_protocol_error(lambda: encode_media_frame(0, -1, b"\x01"), "encode negative pts_us")
    _expect_protocol_error(lambda: encode_media_frame(0, 0, b""), "encode empty data")
