"""Pure-stdlib tests for Phase 2 Plan 2 `clipboard_sync` models and `ClipboardLoopGuard`."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from phonelink.clipboard import (
    ClipboardLoopGuard,
    detect_image_mime,
    is_sensitive_clip,
    sha256_hex,
)
from phonelink.protocol.framing import ProtocolError, encode_frame
from phonelink.state.models import (
    CLIPBOARD_CONTENT_TYPES,
    CLIPBOARD_IMAGE_MIME_TYPES,
    CLIPBOARD_SOURCES,
    MAX_CLIPBOARD_IMAGE_BYTES,
    MAX_CLIPBOARD_TEXT_BYTES,
    PHASE2_PLAN2_MESSAGE_TYPES,
    ClipboardSyncPayload,
    build_clipboard_sync,
    parse_clipboard_sync,
)

ROOT = Path(__file__).resolve().parents[2]


def _expect_protocol_error(fn, label: str) -> None:
    try:
        fn()
    except ProtocolError:
        return
    raise AssertionError(f"Expected ProtocolError for {label}")


def test_clipboard_sync_vectors_round_trip_and_key_order():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    by_name = {entry["name"]: entry for entry in vectors["valid"]}

    assert PHASE2_PLAN2_MESSAGE_TYPES == {"clipboard_sync"}
    assert MAX_CLIPBOARD_TEXT_BYTES == 262_144
    assert MAX_CLIPBOARD_IMAGE_BYTES == 20_971_520
    assert CLIPBOARD_CONTENT_TYPES == {"text", "image"}
    assert CLIPBOARD_IMAGE_MIME_TYPES == {"image/png", "image/jpeg", "image/webp"}
    assert CLIPBOARD_SOURCES == {"desktop", "android"}

    expected_keys = [
        "content_type",
        "text",
        "mime_type",
        "size_bytes",
        "content_hash",
        "transfer_id",
        "source",
    ]

    for name in ("clipboard_sync_text", "clipboard_sync_image"):
        entry = by_name[name]
        msg = entry["message"]
        assert list(msg["payload"].keys()) == expected_keys
        parsed = parse_clipboard_sync(msg["payload"])
        assert isinstance(parsed, ClipboardSyncPayload)
        rebuilt = build_clipboard_sync(
            content_type=parsed.content_type,
            text=parsed.text,
            mime_type=parsed.mime_type,
            size_bytes=parsed.size_bytes,
            content_hash=parsed.content_hash,
            transfer_id=parsed.transfer_id,
            source=parsed.source,
            msg_id=msg["id"],
            ts=msg["ts"],
        )
        assert list(rebuilt["payload"].keys()) == expected_keys
        assert encode_frame(rebuilt).hex() == entry["frame_hex"], f"Hex mismatch for {name}"

    text_parsed = parse_clipboard_sync(by_name["clipboard_sync_text"]["message"]["payload"])
    assert text_parsed.text == "Hello 你好 📋"
    assert text_parsed.size_bytes == len("Hello 你好 📋".encode("utf-8"))
    assert text_parsed.content_hash == sha256_hex("Hello 你好 📋".encode("utf-8"))


def test_clipboard_sync_validation_rejects_invalid_payloads():
    empty_hash = sha256_hex(b"")
    ok_text = "hi"
    ok_text_bytes = ok_text.encode("utf-8")
    ok_text_hash = sha256_hex(ok_text_bytes)
    img_hash = sha256_hex(b"image-bytes")

    # Empty text is valid when size_bytes=0 and hash matches empty bytes
    empty_clip = parse_clipboard_sync(
        {
            "content_type": "text",
            "text": "",
            "mime_type": "text/plain",
            "size_bytes": 0,
            "content_hash": empty_hash,
            "transfer_id": "",
            "source": "desktop",
        }
    )
    assert empty_clip.size_bytes == 0

    # Exact UTF-8 byte boundary (65_536 * 4-byte emoji = 262_144 bytes) succeeds
    exact_emoji = "📋" * (MAX_CLIPBOARD_TEXT_BYTES // 4)
    exact_bytes = exact_emoji.encode("utf-8")
    assert len(exact_bytes) == MAX_CLIPBOARD_TEXT_BYTES
    assert parse_clipboard_sync(
        {
            "content_type": "text",
            "text": exact_emoji,
            "mime_type": "text/plain",
            "size_bytes": MAX_CLIPBOARD_TEXT_BYTES,
            "content_hash": sha256_hex(exact_bytes),
            "transfer_id": "",
            "source": "android",
        }
    ).size_bytes == MAX_CLIPBOARD_TEXT_BYTES

    # Multi-byte emoji exceeding 262_144 UTF-8 bytes even though char count < 262_144
    too_big_emoji = "📋" * (MAX_CLIPBOARD_TEXT_BYTES // 4 + 1)
    assert len(too_big_emoji) < MAX_CLIPBOARD_TEXT_BYTES
    assert len(too_big_emoji.encode("utf-8")) == MAX_CLIPBOARD_TEXT_BYTES + 4
    _expect_protocol_error(
        lambda: parse_clipboard_sync(
            {
                "content_type": "text",
                "text": too_big_emoji,
                "mime_type": "text/plain",
                "size_bytes": len(too_big_emoji.encode("utf-8")),
                "content_hash": sha256_hex(too_big_emoji.encode("utf-8")),
                "transfer_id": "",
                "source": "android",
            }
        ),
        "text exceeding 262_144 UTF-8 bytes",
    )

    base_text = {
        "content_type": "text",
        "text": ok_text,
        "mime_type": "text/plain",
        "size_bytes": len(ok_text_bytes),
        "content_hash": ok_text_hash,
        "transfer_id": "",
        "source": "desktop",
    }
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "mime_type": "text/html"}), "text non-plain mime")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "transfer_id": "tx-1"}), "text with transfer_id")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "size_bytes": 99}), "text size mismatch")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "size_bytes": True}), "bool size_bytes")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "content_hash": empty_hash}), "text hash mismatch")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "content_hash": ok_text_hash.upper()}), "uppercase hash")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "content_hash": "short"}), "short hash")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "content_hash": ""}), "empty hash")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "source": "web"}), "invalid source")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_text, "content_type": "html"}), "invalid content_type")

    base_image = {
        "content_type": "image",
        "text": "",
        "mime_type": "image/png",
        "size_bytes": 1024,
        "content_hash": img_hash,
        "transfer_id": "tx-img-1",
        "source": "android",
    }
    assert parse_clipboard_sync({**base_image, "mime_type": "image/jpeg"}).mime_type == "image/jpeg"
    assert parse_clipboard_sync({**base_image, "mime_type": "image/webp"}).mime_type == "image/webp"
    assert parse_clipboard_sync({**base_image, "size_bytes": MAX_CLIPBOARD_IMAGE_BYTES}).size_bytes == MAX_CLIPBOARD_IMAGE_BYTES

    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "text": "nope"}), "image with non-empty text")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "mime_type": "image/svg+xml"}), "image svg mime")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "mime_type": "image/gif"}), "image gif mime")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "size_bytes": 0}), "image zero bytes")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "size_bytes": MAX_CLIPBOARD_IMAGE_BYTES + 1}), "image > 20 MiB")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "transfer_id": ""}), "image empty transfer_id")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "transfer_id": "bad id"}), "image bad transfer_id")
    _expect_protocol_error(lambda: parse_clipboard_sync({**base_image, "content_hash": "Z" * 64}), "image bad hash")
    _expect_protocol_error(
        lambda: build_clipboard_sync(
            content_type="image",
            text="",
            mime_type="image/png",
            size_bytes=MAX_CLIPBOARD_IMAGE_BYTES + 1,
            content_hash=img_hash,
            transfer_id="tx-img-1",
            source="desktop",
        ),
        "builder image > 20 MiB",
    )


def test_clipboard_loop_guard_echo_and_duplicate_window():
    now = [100.0]
    guard = ClipboardLoopGuard(dedupe_window_seconds=5.0, clock=lambda: now[0])
    h1 = sha256_hex(b"hello")
    h2 = sha256_hex(b"world")

    assert guard.should_send_local(h1) is True
    assert guard.should_send_local("") is False
    assert guard.should_send_local("not-a-hash") is False
    assert guard.should_send_local("not-a-hash", force=True) is False

    # Echo suppression for remote hash (case-insensitive normalization)
    guard.record_remote(h1.upper())
    assert guard.should_send_local(h1, force=False) is False
    assert guard.should_send_local(h1.upper(), force=False) is False
    assert guard.should_send_local(h1, force=True) is True
    assert guard.should_send_local(h2, force=False) is True

    # Invalid remote hash does not clobber existing last remote hash
    guard.record_remote("invalid")
    assert guard.should_send_local(h1, force=False) is False

    # Duplicate window suppression for last sent hash
    guard.record_sent(h2.upper())
    assert guard.should_send_local(h2, force=False) is False
    assert guard.should_send_local(h2, force=True) is True

    now[0] += 4.9
    assert guard.should_send_local(h2, force=False) is False

    now[0] += 0.2
    assert guard.should_send_local(h2, force=False) is True


def test_detect_image_mime_and_sensitive_and_pure_stdlib():
    assert detect_image_mime(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") == "image/png"
    assert detect_image_mime(b"\xff\xd8\xff\xe0\x00\x10JFIF") == "image/jpeg"
    assert detect_image_mime(b"RIFF\x12\x34\x56\x78WEBPVP8 ") == "image/webp"

    # Reject truncated, SVG, ELF, HTML, GIF, random bytes
    assert detect_image_mime(b"") is None
    assert detect_image_mime(b"RIFF\x12\x34\x56\x78WEB") is None
    assert detect_image_mime(b"RIFF\x12\x34\x56\x78WAVE") is None
    assert detect_image_mime(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>") is None
    assert detect_image_mime(b"\x7fELF\x02\x01\x01\x00") is None
    assert detect_image_mime(b"<!DOCTYPE html><html></html>") is None
    assert detect_image_mime(b"GIF89a\x01\x00\x01\x00") is None

    assert is_sensitive_clip(True) is True
    assert is_sensitive_clip(False) is False
    assert sha256_hex(b"abc") == hashlib.sha256(b"abc").hexdigest()

    # Pure stdlib check: importing loop_guard in a fresh interpreter must not pull in gi
    desktop_dir = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = desktop_dir + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, phonelink.clipboard.loop_guard; assert 'gi' not in sys.modules",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Unexpected gi import: {proc.stderr}"
