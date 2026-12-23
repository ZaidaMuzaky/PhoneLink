"""Tests for DesktopClipboardManager, arrival-order correlation, validation, and gi-isolation."""

from __future__ import annotations

import asyncio
import hashlib
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from phonelink.clipboard.loop_guard import ClipboardLoopGuard, sha256_hex
from phonelink.clipboard.manager import (
    MAX_PENDING_IMAGES,
    DesktopClipboardManager,
    LocalClip,
)
from phonelink.protocol.transfer_framing import (
    TRANSFER_FLAG_DATA,
    TRANSFER_FLAG_EOF,
    encode_transfer_frame,
)
from phonelink.state.models import (
    MAX_CLIPBOARD_IMAGE_BYTES,
    MAX_CLIPBOARD_TEXT_BYTES,
    build_clipboard_sync,
    build_transfer_offer,
)
from phonelink.state.store import PhoneStateStore
from phonelink.transfer.manager import TransferManager, TransferRecord

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"phonelink-png-data"
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"phonelink-jpeg-data"
WEBP_BYTES = b"RIFF\x20\x00\x00\x00WEBP" + b"phonelink-webp-data"


class FakeClipboardAdapter:
    """In-memory ClipboardAdapter double for deterministic unit testing."""

    def __init__(self) -> None:
        self.text_calls: list[str] = []
        self.image_calls: list[tuple[bytes, str]] = []
        self.next_set_result: bool = True
        self.current_clip: LocalClip | None = None

    def set_text(self, text: str) -> bool:
        self.text_calls.append(text)
        if self.next_set_result:
            self.current_clip = LocalClip(content_type="text", text=text, mime_type="text/plain")
        return self.next_set_result

    def set_image(self, data: bytes, mime_type: str) -> bool:
        self.image_calls.append((data, mime_type))
        if self.next_set_result:
            self.current_clip = LocalClip(content_type="image", mime_type=mime_type, image_bytes=data)
        return self.next_set_result

    def read_clip(self, callback: Callable[[LocalClip | None], None]) -> None:
        callback(self.current_clip)


async def _start_loopback_transfer(
    transfer_mgr: TransferManager,
    transfer_id: str,
    payload: bytes,
    *,
    filename: str = "clipboard.png",
    mime_type: str = "image/png",
) -> list[TransferRecord]:
    """Drive a real loopback incoming TransferManager socket carrying `payload`."""
    updates: list[TransferRecord] = []
    offer_msg = build_transfer_offer(
        transfer_id=transfer_id,
        direction="phone_to_desktop",
        purpose="clipboard_image",
        filename=filename,
        mime_type=mime_type,
        size_bytes=len(payload),
    )
    await transfer_mgr.handle_control_message(offer_msg)

    async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await transfer_mgr.handle_transfer_socket("android-1", transfer_id, reader, writer)

    server = await asyncio.start_server(_serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        _, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            if payload:
                writer.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, payload))
            digest = hashlib.sha256(payload).digest()
            writer.write(encode_transfer_frame(TRANSFER_FLAG_EOF, len(payload), digest))
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
        # Allow server handler task to finish committing.
        await asyncio.sleep(0.05)
    finally:
        server.close()
        await server.wait_closed()
    return updates


def _make_harness(
    tmp_path: Path,
    *,
    adapter: FakeClipboardAdapter | None = None,
    is_window_active: Callable[[], bool] | None = None,
):
    sent_controls: list[dict] = []
    toasts: list[str] = []
    transfer_updates: list[TransferRecord] = []
    store = PhoneStateStore()
    loop_guard = ClipboardLoopGuard()
    clip_adapter = adapter or FakeClipboardAdapter()

    async def _send_control(msg: dict) -> None:
        sent_controls.append(msg)

    transfer_mgr = TransferManager(
        downloads_dir=tmp_path / "downloads",
        send_control=_send_control,
        on_update=transfer_updates.append,
    )
    clip_mgr = DesktopClipboardManager(
        transfer_manager=transfer_mgr,
        loop_guard=loop_guard,
        send_control=_send_control,
        store=store,
        on_status_toast=toasts.append,
        clipboard_adapter=clip_adapter,
        is_window_active=is_window_active,
        temp_dir=tmp_path / "clip-tmp",
    )
    return clip_mgr, transfer_mgr, loop_guard, store, clip_adapter, sent_controls, toasts, transfer_updates


def test_text_sync_applies_updates_store_and_suppresses_echo(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, _tm, _guard, store, adapter, sent, toasts, _tu = _make_harness(tmp_path)
        text = "Hello 你好 📋"
        digest = sha256_hex(text.encode("utf-8"))
        msg = build_clipboard_sync(
            "text",
            text,
            "text/plain",
            len(text.encode("utf-8")),
            digest,
            transfer_id="",
            source="android",
        )

        await clip_mgr.handle_clipboard_sync(msg["payload"])

        assert adapter.text_calls == [text]
        assert store.clipboard_state is not None
        assert store.clipboard_state.content_type == "text"
        assert store.clipboard_state.text == text
        assert store.clipboard_state.content_hash == digest
        assert store.clipboard_state.source == "android"
        assert store.clipboard_state.applied_to_local is True
        assert toasts == ["Clipboard received from phone"]

        # Subsequent automatic send of the same clip must be suppressed.
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.02)
        assert sent == []

        # Explicit forced send bypasses echo suppression.
        clip_mgr.send_local_clipboard(force=True)
        await asyncio.sleep(0.02)
        assert len(sent) == 1
        assert sent[0]["type"] == "clipboard_sync"
        assert sent[0]["payload"]["text"] == text
        assert sent[0]["payload"]["source"] == "desktop"
        assert toasts[-1] == "Clipboard sent"
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_image_sync_meta_then_transfer_applies_and_removes_temp_file(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, tm, _guard, store, adapter, sent, toasts, tu = _make_harness(tmp_path)
        digest = sha256_hex(PNG_BYTES)
        tid = "tx-clip-img-1"
        msg = build_clipboard_sync(
            "image",
            "",
            "image/png",
            len(PNG_BYTES),
            digest,
            transfer_id=tid,
            source="android",
        )

        # Arrival order 1: metadata arrives before transfer commit.
        await clip_mgr.handle_clipboard_sync(msg["payload"])
        assert adapter.image_calls == []

        await _start_loopback_transfer(tm, tid, PNG_BYTES, filename="clip.png", mime_type="image/png")

        assert adapter.image_calls == [(PNG_BYTES, "image/png")]
        assert store.clipboard_state is not None
        assert store.clipboard_state.content_type == "image"
        assert store.clipboard_state.mime_type == "image/png"
        assert store.clipboard_state.image_bytes == PNG_BYTES
        assert store.clipboard_state.content_hash == digest
        assert store.clipboard_state.applied_to_local is True
        assert toasts == ["Clipboard image received from phone"]
        assert any(r.transfer_id == tid and r.state == "completed" for r in tu)
        # Temp file must be deleted after applying bytes.
        assert list((tmp_path / "clip-tmp").iterdir()) == []
        # Echo suppression for image bytes.
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.02)
        assert not [m for m in sent if m["type"] == "clipboard_sync"]
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_image_sync_transfer_then_meta_applies_and_removes_temp_file(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, tm, _guard, store, adapter, _sent, toasts, _tu = _make_harness(tmp_path)
        digest = sha256_hex(JPEG_BYTES)
        tid = "tx-clip-img-2"
        msg = build_clipboard_sync(
            "image",
            "",
            "image/jpeg",
            len(JPEG_BYTES),
            digest,
            transfer_id=tid,
            source="android",
        )

        # Arrival order 2: transfer commit arrives before clipboard_sync metadata.
        await _start_loopback_transfer(tm, tid, JPEG_BYTES, filename="clip.jpg", mime_type="image/jpeg")
        assert adapter.image_calls == []
        assert len(list((tmp_path / "clip-tmp").iterdir())) == 1

        await clip_mgr.handle_clipboard_sync(msg["payload"])

        assert adapter.image_calls == [(JPEG_BYTES, "image/jpeg")]
        assert store.clipboard_state is not None
        assert store.clipboard_state.content_type == "image"
        assert store.clipboard_state.mime_type == "image/jpeg"
        assert store.clipboard_state.image_bytes == JPEG_BYTES
        assert store.clipboard_state.applied_to_local is True
        assert toasts == ["Clipboard image received from phone"]
        assert list((tmp_path / "clip-tmp").iterdir()) == []
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_corrupt_non_image_bytes_rejected_without_calling_adapter(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, tm, _guard, store, adapter, _sent, toasts, tu = _make_harness(tmp_path)
        corrupt = b"NOT_AN_IMAGE_AT_ALL"
        digest = sha256_hex(corrupt)
        tid = "tx-clip-corrupt"
        msg = build_clipboard_sync(
            "image",
            "",
            "image/png",
            len(corrupt),
            digest,
            transfer_id=tid,
            source="android",
        )

        await clip_mgr.handle_clipboard_sync(msg["payload"])
        await _start_loopback_transfer(tm, tid, corrupt, filename="bad.png", mime_type="image/png")

        assert adapter.image_calls == []
        assert store.clipboard_state is None
        assert toasts == []
        assert any(r.transfer_id == tid and r.state == "failed" for r in tu)
        assert list((tmp_path / "clip-tmp").iterdir()) == []
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_corrupt_non_image_transfer_first_rejected_immediately(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, tm, _guard, store, adapter, _sent, _toasts, tu = _make_harness(tmp_path)
        corrupt = b"<?xml version='1.0'?><svg/>"
        tid = "tx-clip-svg"

        await _start_loopback_transfer(tm, tid, corrupt, filename="bad.png", mime_type="image/png")

        assert adapter.image_calls == []
        assert store.clipboard_state is None
        assert any(r.transfer_id == tid and r.state == "failed" for r in tu)
        assert list((tmp_path / "clip-tmp").iterdir()) == []
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_image_sha256_mismatch_rejected_cleanly(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, tm, _guard, store, adapter, _sent, toasts, tu = _make_harness(tmp_path)
        wrong_hash = "0" * 64
        tid = "tx-clip-mismatch"
        msg = build_clipboard_sync(
            "image",
            "",
            "image/png",
            len(PNG_BYTES),
            wrong_hash,
            transfer_id=tid,
            source="android",
        )

        # Meta first, then transfer.
        await clip_mgr.handle_clipboard_sync(msg["payload"])
        await _start_loopback_transfer(tm, tid, PNG_BYTES, filename="clip.png", mime_type="image/png")

        assert adapter.image_calls == []
        assert store.clipboard_state is None
        assert toasts == []
        assert any(r.transfer_id == tid and r.state == "failed" for r in tu)
        assert list((tmp_path / "clip-tmp").iterdir()) == []

        # Transfer first, then meta with wrong hash.
        tid2 = "tx-clip-mismatch-2"
        msg2 = build_clipboard_sync(
            "image",
            "",
            "image/png",
            len(PNG_BYTES),
            wrong_hash,
            transfer_id=tid2,
            source="android",
        )
        await _start_loopback_transfer(tm, tid2, PNG_BYTES, filename="clip.png", mime_type="image/png")
        await clip_mgr.handle_clipboard_sync(msg2["payload"])

        assert adapter.image_calls == []
        assert store.clipboard_state is None
        assert toasts == []
        assert list((tmp_path / "clip-tmp").iterdir()) == []
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_unfocused_adapter_failure_preserves_state_and_applies_later(tmp_path: Path):
    async def _run() -> None:
        adapter = FakeClipboardAdapter()
        adapter.next_set_result = False
        clip_mgr, _tm, _guard, store, _a, sent, toasts, _tu = _make_harness(tmp_path, adapter=adapter)

        text = "Deferred clip"
        digest = sha256_hex(text.encode("utf-8"))
        msg = build_clipboard_sync(
            "text",
            text,
            "text/plain",
            len(text.encode("utf-8")),
            digest,
            transfer_id="",
            source="android",
        )
        await clip_mgr.handle_clipboard_sync(msg["payload"])

        assert adapter.text_calls == [text]
        assert store.clipboard_state is not None
        assert store.clipboard_state.text == text
        assert store.clipboard_state.applied_to_local is False
        assert toasts == []

        # Focus regained -> apply_latest_to_local succeeds and updates applied_to_local=True.
        adapter.next_set_result = True
        assert clip_mgr.apply_latest_to_local() is True
        assert adapter.text_calls == [text, text]
        assert store.clipboard_state.applied_to_local is True

        # Echo remains suppressed.
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.02)
        assert sent == []
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_inactive_window_skips_adapter_and_defers_apply(tmp_path: Path):
    async def _run() -> None:
        active = False
        adapter = FakeClipboardAdapter()
        clip_mgr, _tm, _guard, store, _a, _sent, toasts, _tu = _make_harness(
            tmp_path,
            adapter=adapter,
            is_window_active=lambda: active,
        )
        text = "Waiting for focus"
        digest = sha256_hex(text.encode("utf-8"))
        msg = build_clipboard_sync(
            "text",
            text,
            "text/plain",
            len(text.encode("utf-8")),
            digest,
            transfer_id="",
            source="android",
        )
        await clip_mgr.handle_clipboard_sync(msg["payload"])

        assert adapter.text_calls == []
        assert store.clipboard_state is not None
        assert store.clipboard_state.applied_to_local is False
        assert toasts == []

        active = True
        assert clip_mgr.apply_latest_to_local() is True
        assert adapter.text_calls == [text]
        assert store.clipboard_state.applied_to_local is True
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_set_local_image_suppresses_echo_and_validates(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, _tm, _guard, _store, adapter, sent, _toasts, _tu = _make_harness(tmp_path)

        assert clip_mgr.set_local_image(b"not-an-image", "image/png") is False
        assert clip_mgr.set_local_image(b"", "image/png") is False
        assert adapter.image_calls == []

        assert clip_mgr.set_local_image(WEBP_BYTES, "image/webp") is True
        assert adapter.image_calls == [(WEBP_BYTES, "image/webp")]

        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.02)
        assert sent == []
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_send_local_clipboard_image_and_oversize_rejection(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, _tm, _guard, _store, adapter, sent, toasts, _tu = _make_harness(tmp_path)

        # Oversize text rejected.
        adapter.current_clip = LocalClip(
            content_type="text",
            text="a" * (MAX_CLIPBOARD_TEXT_BYTES + 1),
            mime_type="text/plain",
        )
        clip_mgr.send_local_clipboard(force=True)
        await asyncio.sleep(0.02)
        assert sent == []
        assert toasts and "256 KiB" in toasts[-1]

        # Oversize image rejected.
        adapter.current_clip = LocalClip(
            content_type="image",
            mime_type="image/png",
            image_bytes=b"\x89PNG\r\n\x1a\n" + (b"\x00" * MAX_CLIPBOARD_IMAGE_BYTES),
        )
        clip_mgr.send_local_clipboard(force=True)
        await asyncio.sleep(0.02)
        assert sent == []
        assert toasts and "20 MiB" in toasts[-1]

        # Valid image queues transfer + sends clipboard_sync.
        adapter.current_clip = LocalClip(
            content_type="image",
            mime_type="image/png",
            image_bytes=PNG_BYTES,
        )
        clip_mgr.send_local_clipboard(force=True)
        await asyncio.sleep(0.05)

        sync_msgs = [m for m in sent if m["type"] == "clipboard_sync"]
        offer_msgs = [m for m in sent if m["type"] == "transfer_offer"]
        assert len(sync_msgs) == 1
        assert len(offer_msgs) == 1
        assert sync_msgs[0]["payload"]["content_type"] == "image"
        assert sync_msgs[0]["payload"]["mime_type"] == "image/png"
        assert sync_msgs[0]["payload"]["size_bytes"] == len(PNG_BYTES)
        assert sync_msgs[0]["payload"]["content_hash"] == sha256_hex(PNG_BYTES)
        assert sync_msgs[0]["payload"]["transfer_id"] == offer_msgs[0]["payload"]["transfer_id"]
        assert offer_msgs[0]["payload"]["purpose"] == "clipboard_image"
        assert toasts[-1] == "Clipboard image sent"
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_on_disconnected_cleans_up_pending_images_and_eviction(tmp_path: Path):
    async def _run() -> None:
        clip_mgr, tm, _guard, _store, adapter, _sent, _toasts, _tu = _make_harness(tmp_path)

        # Fill beyond MAX_PENDING_IMAGES without metadata -> oldest temp files must be evicted.
        for i in range(MAX_PENDING_IMAGES + 3):
            await _start_loopback_transfer(
                tm,
                f"tx-evict-{i}",
                PNG_BYTES,
                filename="clip.png",
                mime_type="image/png",
            )
        remaining = list((tmp_path / "clip-tmp").iterdir())
        assert len(remaining) == MAX_PENDING_IMAGES

        # on_disconnected removes all remaining temp files and pending metadata.
        clip_mgr.on_disconnected()
        assert list((tmp_path / "clip-tmp").iterdir()) == []
        assert adapter.image_calls == []
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_clipboard_manager_imports_without_gi():
    desktop_dir = Path(__file__).resolve().parents[1]
    script = (
        "import sys; "
        "sys.modules['gi'] = None; "
        "sys.modules['gi.repository'] = None; "
        "import phonelink.clipboard; "
        "import phonelink.clipboard.manager; "
        "print('OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env={"PYTHONPATH": str(desktop_dir)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "OK" in proc.stdout


def test_reencoded_image_echo_suppressed_by_canonical_hash_and_force_bypasses(tmp_path: Path):
    reencoded_png = b"\x89PNG\r\n\x1a\n" + b"reencoded-by-gtk-texture"
    assert sha256_hex(reencoded_png) != sha256_hex(JPEG_BYTES)

    class ReencodingClipboardAdapter(FakeClipboardAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.last_canonical_image_hash: str | None = None

        def set_text(self, text: str) -> bool:
            ok = super().set_text(text)
            if ok:
                self.last_canonical_image_hash = None
            return ok

        def set_image(self, data: bytes, mime_type: str) -> bool:
            self.image_calls.append((data, mime_type))
            if not self.next_set_result:
                return False
            self.last_canonical_image_hash = sha256_hex(reencoded_png)
            self.current_clip = LocalClip(
                content_type="image",
                mime_type="image/png",
                image_bytes=reencoded_png,
            )
            return True

    async def _run() -> None:
        now = 100.0
        sent_controls: list[dict] = []
        toasts: list[str] = []
        store = PhoneStateStore()
        loop_guard = ClipboardLoopGuard(clock=lambda: now)
        adapter = ReencodingClipboardAdapter()

        async def _send_control(msg: dict) -> None:
            sent_controls.append(msg)

        tm = TransferManager(
            downloads_dir=tmp_path / "downloads",
            send_control=_send_control,
            on_update=lambda _rec: None,
        )
        clip_mgr = DesktopClipboardManager(
            transfer_manager=tm,
            loop_guard=loop_guard,
            send_control=_send_control,
            store=store,
            on_status_toast=toasts.append,
            clipboard_adapter=adapter,
            temp_dir=tmp_path / "clip-tmp",
        )
        sent = sent_controls
        tid = "tx-clip-reenc-1"
        msg = build_clipboard_sync(
            "image",
            "",
            "image/jpeg",
            len(JPEG_BYTES),
            sha256_hex(JPEG_BYTES),
            transfer_id=tid,
            source="android",
        )
        await clip_mgr.handle_clipboard_sync(msg["payload"])
        await _start_loopback_transfer(tm, tid, JPEG_BYTES, filename="clip.jpg", mime_type="image/jpeg")

        assert adapter.image_calls == [(JPEG_BYTES, "image/jpeg")]
        # Auto-send of the re-encoded PNG bytes must be suppressed.
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.02)
        assert not [m for m in sent if m["type"] == "clipboard_sync"]

        # Explicit forced send still works.
        clip_mgr.send_local_clipboard(force=True)
        await asyncio.sleep(0.05)
        sync_msgs = [m for m in sent if m["type"] == "clipboard_sync"]
        assert len(sync_msgs) == 1
        assert sync_msgs[0]["payload"]["content_hash"] == sha256_hex(reencoded_png)
        assert toasts[-1] == "Clipboard image sent"

        # Same suppression applies after set_local_image() (e.g. Photos Copy Image).
        sent.clear()
        now += 10.0
        assert clip_mgr.set_local_image(JPEG_BYTES, "image/jpeg") is True
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.02)
        assert not [m for m in sent if m["type"] == "clipboard_sync"]

        # Remote text sync clears canonical image hash so a later genuine local copy sends.
        text = "reset hash"
        text_msg = build_clipboard_sync(
            "text",
            text,
            "text/plain",
            len(text.encode("utf-8")),
            sha256_hex(text.encode("utf-8")),
            transfer_id="",
            source="android",
        )
        await clip_mgr.handle_clipboard_sync(text_msg["payload"])
        adapter.current_clip = LocalClip(
            content_type="image",
            mime_type="image/png",
            image_bytes=reencoded_png,
        )
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.05)
        sync_msgs_after_text = [m for m in sent if m["type"] == "clipboard_sync"]
        assert len(sync_msgs_after_text) == 1
        assert sync_msgs_after_text[0]["payload"]["content_hash"] == sha256_hex(reencoded_png)
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_gdk_adapter_read_clip_prefers_raw_image_mime_and_falls_back(tmp_path: Path):
    """Exercise GdkClipboardAdapter.read_clip raw MIME read and texture fallback with fakes."""
    del tmp_path
    import types
    from phonelink.clipboard.manager import GdkClipboardAdapter

    class _FakeGBytes:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def get_data(self) -> bytes:
            return self._data

    class _FakeStream:
        def __init__(self, data: bytes) -> None:
            self._data = data
            self._pos = 0
            self.closed = False

        def read_bytes_async(self, count: int, _prio: int, _cancel: object, cb: Callable) -> None:
            chunk = self._data[self._pos : self._pos + count]
            self._pos += len(chunk)
            cb(self, chunk)

        def read_bytes_finish(self, result: bytes) -> _FakeGBytes:
            return _FakeGBytes(result)

        def close(self, _cancel: object) -> bool:
            self.closed = True
            return True

    class _FakeFormats:
        def __init__(self, mimes: set[str]) -> None:
            self._mimes = mimes

        def contain_mime_type(self, mime: str) -> bool:
            return mime in self._mimes

        def contain_gtype(self, _gtype: object) -> bool:
            return False

    class _FakeTexture:
        def save_to_png_bytes(self) -> _FakeGBytes:
            return _FakeGBytes(PNG_BYTES)

    class _FakeError(Exception):
        pass

    stream = _FakeStream(JPEG_BYTES)
    state = {"raw_fails": False, "texture_called": False, "raw_mimes": []}

    class _FakeClipboard:
        def get_formats(self) -> _FakeFormats:
            return _FakeFormats({"image/jpeg"})

        def read_async(self, mimes: list[str], _prio: int, _cancel: object, cb: Callable) -> None:
            state["raw_mimes"] = list(mimes)
            cb(self, "raw")

        def read_finish(self, _result: object):
            if state["raw_fails"]:
                raise _FakeError("raw unavailable")
            return stream, "image/jpeg"

        def read_texture_async(self, _cancel: object, cb: Callable) -> None:
            state["texture_called"] = True
            cb(self, "tex")

        def read_texture_finish(self, _result: object):
            return _FakeTexture()

    fake_clip = _FakeClipboard()
    fake_gdk = types.SimpleNamespace(
        Display=types.SimpleNamespace(get_default=lambda: types.SimpleNamespace(get_clipboard=lambda: fake_clip)),
        Texture=_FakeTexture,
    )
    fake_glib = types.SimpleNamespace(
        PRIORITY_DEFAULT=0,
        Error=_FakeError,
        Bytes=types.SimpleNamespace(new=lambda data: _FakeGBytes(data)),
    )
    fake_gi = types.SimpleNamespace(require_version=lambda _name, _ver: None)
    fake_repo = types.SimpleNamespace(Gdk=fake_gdk, GLib=fake_glib)

    saved = {k: sys.modules.get(k) for k in ("gi", "gi.repository")}
    sys.modules["gi"] = fake_gi  # type: ignore[assignment]
    sys.modules["gi.repository"] = fake_repo  # type: ignore[assignment]
    try:
        adapter = GdkClipboardAdapter()
        got: list[LocalClip | None] = []
        adapter.read_clip(got.append)
        assert state["raw_mimes"] == ["image/jpeg"]
        assert state["texture_called"] is False
        assert stream.closed is True
        assert got == [LocalClip(content_type="image", mime_type="image/jpeg", image_bytes=JPEG_BYTES)]

        # When raw read raises GLib.Error, falls back to read_texture_async -> PNG bytes.
        state["raw_fails"] = True
        got.clear()
        adapter.read_clip(got.append)
        assert state["texture_called"] is True
        assert got == [LocalClip(content_type="image", mime_type="image/png", image_bytes=PNG_BYTES)]
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def test_send_image_cancels_transfer_when_send_control_fails(tmp_path: Path):
    async def _run() -> None:
        sent_controls: list[dict] = []
        toasts: list[str] = []
        cancel_calls: list[tuple[str, str]] = []
        store = PhoneStateStore()
        loop_guard = ClipboardLoopGuard()
        adapter = FakeClipboardAdapter()
        adapter.current_clip = LocalClip(
            content_type="image",
            mime_type="image/png",
            image_bytes=PNG_BYTES,
        )

        async def _send_control(msg: dict) -> None:
            sent_controls.append(msg)
            if msg["type"] == "clipboard_sync":
                raise RuntimeError("control channel down")

        transfer_mgr = TransferManager(
            downloads_dir=tmp_path / "downloads",
            send_control=_send_control,
            on_update=lambda _rec: None,
        )
        orig_cancel = transfer_mgr.cancel_transfer

        async def _spy_cancel(transfer_id: str, reason: str = "user_cancelled") -> None:
            cancel_calls.append((transfer_id, reason))
            await orig_cancel(transfer_id, reason)

        transfer_mgr.cancel_transfer = _spy_cancel  # type: ignore[method-assign]

        clip_mgr = DesktopClipboardManager(
            transfer_manager=transfer_mgr,
            loop_guard=loop_guard,
            send_control=_send_control,
            store=store,
            on_status_toast=toasts.append,
            clipboard_adapter=adapter,
            temp_dir=tmp_path / "clip-tmp",
        )

        clip_mgr.send_local_clipboard(force=True)
        await asyncio.sleep(0.05)

        sync_msgs = [m for m in sent_controls if m["type"] == "clipboard_sync"]
        assert len(sync_msgs) == 1
        expected_tid = sync_msgs[0]["payload"]["transfer_id"]
        assert cancel_calls == [(expected_tid, "io_error")]
        assert "Clipboard image sent" not in toasts
        assert "Failed to send clipboard image" in toasts
        assert any(
            r.transfer_id == expected_tid and r.state == "cancelled"
            for r in transfer_mgr.records()
        )
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_unfocused_remote_text_preserves_last_remote_canonical_image_hash(tmp_path: Path):
    reencoded_png = b"\x89PNG\r\n\x1a\n" + b"reencoded-unfocused-check"

    class ReencodingClipboardAdapter(FakeClipboardAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.last_canonical_image_hash: str | None = None

        def set_text(self, text: str) -> bool:
            ok = super().set_text(text)
            if ok:
                self.last_canonical_image_hash = None
            return ok

        def set_image(self, data: bytes, mime_type: str) -> bool:
            self.image_calls.append((data, mime_type))
            if not self.next_set_result:
                return False
            self.last_canonical_image_hash = sha256_hex(reencoded_png)
            self.current_clip = LocalClip(
                content_type="image",
                mime_type="image/png",
                image_bytes=reencoded_png,
            )
            return True

    async def _run() -> None:
        active = True
        sent_controls: list[dict] = []
        toasts: list[str] = []
        store = PhoneStateStore()
        loop_guard = ClipboardLoopGuard()
        adapter = ReencodingClipboardAdapter()

        async def _send_control(msg: dict) -> None:
            sent_controls.append(msg)

        tm = TransferManager(
            downloads_dir=tmp_path / "downloads",
            send_control=_send_control,
            on_update=lambda _rec: None,
        )
        clip_mgr = DesktopClipboardManager(
            transfer_manager=tm,
            loop_guard=loop_guard,
            send_control=_send_control,
            store=store,
            on_status_toast=toasts.append,
            clipboard_adapter=adapter,
            is_window_active=lambda: active,
            temp_dir=tmp_path / "clip-tmp",
        )

        # Apply a remote JPEG image while focused -> adapter records canonical re-encoded PNG hash.
        tid = "tx-clip-canon-unfocused"
        img_msg = build_clipboard_sync(
            "image",
            "",
            "image/jpeg",
            len(JPEG_BYTES),
            sha256_hex(JPEG_BYTES),
            transfer_id=tid,
            source="android",
        )
        await clip_mgr.handle_clipboard_sync(img_msg["payload"])
        await _start_loopback_transfer(tm, tid, JPEG_BYTES, filename="clip.jpg", mime_type="image/jpeg")
        assert clip_mgr._last_remote_canonical_hash == sha256_hex(reencoded_png)

        # Remote text arrives while unfocused -> applied=False, canonical hash MUST be preserved.
        active = False
        text = "unfocused text"
        text_msg = build_clipboard_sync(
            "text",
            text,
            "text/plain",
            len(text.encode("utf-8")),
            sha256_hex(text.encode("utf-8")),
            transfer_id="",
            source="android",
        )
        await clip_mgr.handle_clipboard_sync(text_msg["payload"])
        assert store.clipboard_state is not None
        assert store.clipboard_state.content_type == "text"
        assert store.clipboard_state.applied_to_local is False
        assert clip_mgr._last_remote_canonical_hash == sha256_hex(reencoded_png)

        # A force=False read of the still-live re-encoded image must NOT echo back.
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.02)
        assert not [m for m in sent_controls if m["type"] == "clipboard_sync"]
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_failed_send_control_does_not_suppress_immediate_retry(tmp_path: Path):
    async def _run() -> None:
        sent_controls: list[dict] = []
        toasts: list[str] = []
        fail_sync = True
        store = PhoneStateStore()
        loop_guard = ClipboardLoopGuard()
        adapter = FakeClipboardAdapter()

        async def _send_control(msg: dict) -> None:
            sent_controls.append(msg)
            if fail_sync and msg["type"] == "clipboard_sync":
                raise RuntimeError("transient control failure")

        tm = TransferManager(
            downloads_dir=tmp_path / "downloads",
            send_control=_send_control,
            on_update=lambda _rec: None,
        )
        clip_mgr = DesktopClipboardManager(
            transfer_manager=tm,
            loop_guard=loop_guard,
            send_control=_send_control,
            store=store,
            on_status_toast=toasts.append,
            clipboard_adapter=adapter,
            temp_dir=tmp_path / "clip-tmp",
        )

        # Text: failed send_control must NOT record_sent, so immediate force=False retries.
        adapter.current_clip = LocalClip(content_type="text", text="retry text", mime_type="text/plain")
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.03)
        assert len([m for m in sent_controls if m["type"] == "clipboard_sync"]) == 1

        fail_sync = False
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.03)
        assert len([m for m in sent_controls if m["type"] == "clipboard_sync"]) == 2
        assert toasts[-1] == "Clipboard sent"

        # Image: failed send_control must NOT record_sent, so immediate force=False retries.
        sent_controls.clear()
        toasts.clear()
        fail_sync = True
        adapter.current_clip = LocalClip(
            content_type="image",
            mime_type="image/png",
            image_bytes=PNG_BYTES,
        )
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.05)
        assert len([m for m in sent_controls if m["type"] == "clipboard_sync"]) == 1

        fail_sync = False
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.05)
        assert len([m for m in sent_controls if m["type"] == "clipboard_sync"]) == 2
        assert toasts[-1] == "Clipboard image sent"

        # Canonical hash is also cleared only after a successful send.
        sent_controls.clear()
        fail_sync = True
        clip_mgr._last_remote_canonical_hash = sha256_hex(JPEG_BYTES)
        adapter.current_clip = LocalClip(
            content_type="text",
            text="canonical reset test",
            mime_type="text/plain",
        )
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.03)
        assert clip_mgr._last_remote_canonical_hash == sha256_hex(JPEG_BYTES)

        fail_sync = False
        clip_mgr.send_local_clipboard(force=False)
        await asyncio.sleep(0.03)
        assert clip_mgr._last_remote_canonical_hash is None
        clip_mgr.cleanup()

    asyncio.run(_run())


def test_gdk_clipboard_adapter_image_roundtrip_and_texture_subclass():
    """Verify real GdkClipboardAdapter advertises image/png and reads GdkMemoryTexture subclasses."""
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, GLib, Gtk
    except Exception:
        return

    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        return

    import struct
    import zlib
    from phonelink.clipboard.manager import GdkClipboardAdapter

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes([10, 120, 220]) * 8 for _ in range(8))
    valid_png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )

    adapter = GdkClipboardAdapter()
    assert adapter.set_image(valid_png, "image/png") is True

    cb = Gdk.Display.get_default().get_clipboard()
    formats = cb.get_formats()
    assert formats.contain_mime_type("image/png") is True
    assert formats.contain_gtype(Gdk.Texture) is True

    def _read_sync() -> LocalClip | None:
        loop = GLib.MainLoop()
        result_box: list[LocalClip | None] = []

        def _done(clip: LocalClip | None) -> None:
            result_box.append(clip)
            loop.quit()

        adapter.read_clip(_done)
        GLib.timeout_add(2000, loop.quit)
        loop.run()
        return result_box[0] if result_box else None

    clip1 = _read_sync()
    assert clip1 is not None
    assert clip1.content_type == "image"
    assert clip1.mime_type == "image/png"
    assert clip1.image_bytes == valid_png

    # Also verify read_clip handles a GdkMemoryTexture-only Gdk.ContentProvider.new_for_value(texture).
    tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(valid_png))
    assert cb.set_content(Gdk.ContentProvider.new_for_value(tex)) is True
    clip2 = _read_sync()
    assert clip2 is not None
    assert clip2.content_type == "image"
    assert clip2.mime_type == "image/png"
    assert clip2.image_bytes.startswith(b"\x89PNG\r\n\x1a\n")

