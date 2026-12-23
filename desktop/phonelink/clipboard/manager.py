"""Desktop clipboard synchronization manager with lazy GTK4/GDK adapter."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import tempfile
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from phonelink.clipboard.loop_guard import (
    ClipboardLoopGuard,
    detect_image_mime,
    sha256_hex,
)
from phonelink.state.models import (
    CLIPBOARD_IMAGE_MIME_TYPES,
    MAX_CLIPBOARD_IMAGE_BYTES,
    MAX_CLIPBOARD_TEXT_BYTES,
    ClipboardSyncPayload,
    TransferOffer,
    build_clipboard_sync,
    parse_clipboard_sync,
)
from phonelink.state.store import ClipboardState, PhoneStateStore
from phonelink.transfer.manager import TransferManager

_LOGGER = logging.getLogger(__name__)

MAX_PENDING_IMAGES = 16
_RAW_IMAGE_READ_CHUNK_BYTES = 65_536

_MIME_TO_EXT: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
}
_IMAGE_MIME_ORDER = ("image/png", "image/jpeg", "image/webp")


def _unlink_quietly(path: Path | None) -> None:
    if path is None:
        return
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


@dataclass(frozen=True)
class LocalClip:
    """Normalized snapshot of the local desktop clipboard."""

    content_type: str
    text: str = ""
    mime_type: str = ""
    image_bytes: bytes = b""


@runtime_checkable
class ClipboardAdapter(Protocol):
    """Abstraction over `Gdk.Clipboard` so clipboard logic tests without GTK/Wayland."""

    def set_text(self, text: str) -> bool:
        """Write UTF-8 text to the local clipboard; return True on success."""
        ...

    def set_image(self, data: bytes, mime_type: str) -> bool:
        """Write validated image bytes to the local clipboard; return True on success."""
        ...

    def read_clip(self, callback: Callable[[LocalClip | None], None]) -> None:
        """Asynchronously read the current local clipboard and invoke `callback`."""
        ...


class GdkClipboardAdapter:
    """GTK4/GDK4 clipboard adapter using lazy `gi` imports."""

    def __init__(self) -> None:
        self.last_canonical_image_hash: str | None = None

    def _get_clipboard(self) -> tuple[Any, Any, Any] | None:
        try:
            import gi

            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, GLib

            display = Gdk.Display.get_default()
            if display is None:
                return None
            return display.get_clipboard(), Gdk, GLib
        except Exception:
            return None

    def set_text(self, text: str) -> bool:
        ctx = self._get_clipboard()
        if ctx is None:
            return False
        clipboard, Gdk, _GLib = ctx
        try:
            provider = Gdk.ContentProvider.new_for_value(text)
            ok = bool(clipboard.set_content(provider))
            if ok:
                self.last_canonical_image_hash = None
            return ok
        except Exception:
            return False

    def set_image(self, data: bytes, mime_type: str) -> bool:
        if not data or len(data) > MAX_CLIPBOARD_IMAGE_BYTES:
            return False
        if mime_type and mime_type not in CLIPBOARD_IMAGE_MIME_TYPES:
            return False
        detected = detect_image_mime(data)
        if detected is None:
            return False

        ctx = self._get_clipboard()
        if ctx is None:
            return False
        clipboard, Gdk, GLib = ctx
        try:
            gbytes_in = GLib.Bytes.new(data)
            texture = Gdk.Texture.new_from_bytes(gbytes_in)
            provider = Gdk.ContentProvider.new_for_bytes(detected, gbytes_in)
            ok = bool(clipboard.set_content(provider))
            if not ok:
                return False
            self.last_canonical_image_hash = None
            with contextlib.suppress(Exception):
                gbytes = texture.save_to_png_bytes()
                raw_png = gbytes.get_data() if gbytes is not None else None
                if raw_png:
                    self.last_canonical_image_hash = sha256_hex(bytes(raw_png))
            return True
        except Exception:
            return False

    def _read_stream_bounded_async(
        self,
        stream: Any,
        GLib: Any,
        on_done: Callable[[bytes | None, bool], None],
        *,
        limit: int = MAX_CLIPBOARD_IMAGE_BYTES,
    ) -> None:
        """Read `stream` asynchronously up to `limit` bytes, always closing it.

        Invokes `on_done(raw_bytes, oversized)`.
        """
        buf = bytearray()

        def _finish(data: bytes | None, oversized: bool) -> None:
            with contextlib.suppress(Exception):
                stream.close(None)
            on_done(data, oversized)

        def _read_next() -> None:
            remaining = limit - len(buf)
            to_read = min(_RAW_IMAGE_READ_CHUNK_BYTES, remaining + 1)
            try:
                stream.read_bytes_async(to_read, GLib.PRIORITY_DEFAULT, None, _on_chunk)
            except Exception:
                _finish(None, False)

        def _on_chunk(src: Any, result: Any) -> None:
            try:
                gbytes = src.read_bytes_finish(result)
                chunk = gbytes.get_data() if gbytes is not None else b""
            except Exception:
                _finish(None, False)
                return
            if not chunk:
                _finish(bytes(buf), False)
                return
            if len(buf) + len(chunk) > limit:
                _finish(None, True)
                return
            buf.extend(chunk)
            _read_next()

        _read_next()

    def read_clip(self, callback: Callable[[LocalClip | None], None]) -> None:
        ctx = self._get_clipboard()
        if ctx is None:
            callback(None)
            return
        clipboard, Gdk, GLib = ctx

        def _read_texture() -> None:
            def _on_texture(cb: Any, result: Any) -> None:
                try:
                    texture = cb.read_texture_finish(result)
                    if texture is None:
                        callback(None)
                        return
                    gbytes = texture.save_to_png_bytes()
                    raw = gbytes.get_data() if gbytes is not None else None
                    if not raw:
                        callback(None)
                        return
                    callback(
                        LocalClip(
                            content_type="image",
                            mime_type="image/png",
                            image_bytes=bytes(raw),
                        )
                    )
                except GLib.Error:
                    callback(None)
                except Exception:
                    callback(None)

            try:
                clipboard.read_texture_async(None, _on_texture)
            except Exception:
                callback(None)

        try:
            formats = clipboard.get_formats()
            preferred_mimes = [m for m in _IMAGE_MIME_ORDER if formats.contain_mime_type(m)]
            if preferred_mimes:
                def _on_raw_image(cb: Any, result: Any) -> None:
                    try:
                        stream, out_mime = cb.read_finish(result)
                    except GLib.Error:
                        _read_texture()
                        return
                    except Exception:
                        _read_texture()
                        return
                    if stream is None:
                        _read_texture()
                        return

                    def _on_raw_done(raw: bytes | None, oversized: bool) -> None:
                        if oversized:
                            # Empty image_bytes triggers the oversize check without allocating >20 MiB.
                            callback(
                                LocalClip(
                                    content_type="image",
                                    mime_type=out_mime or preferred_mimes[0],
                                    image_bytes=b"",
                                )
                            )
                            return
                        if not raw:
                            _read_texture()
                            return
                        detected = detect_image_mime(raw)
                        if detected is None:
                            _read_texture()
                            return
                        callback(
                            LocalClip(
                                content_type="image",
                                mime_type=detected,
                                image_bytes=raw,
                            )
                        )

                    self._read_stream_bounded_async(stream, GLib, _on_raw_done)

                clipboard.read_async(preferred_mimes, GLib.PRIORITY_DEFAULT, None, _on_raw_image)
                return

            has_texture = False
            with contextlib.suppress(Exception):
                has_texture = bool(formats.contain_gtype(Gdk.Texture))
                if not has_texture:
                    has_texture = any(
                        bool(gt.is_a(Gdk.Texture)) for gt in formats.get_gtypes()
                    )
            if has_texture:
                _read_texture()
                return

            has_text = (
                formats.contain_mime_type("text/plain;charset=utf-8")
                or formats.contain_mime_type("text/plain")
            )
            if not has_text:
                with contextlib.suppress(Exception):
                    has_text = bool(formats.contain_gtype(str))

            if has_text:
                def _on_text(cb: Any, result: Any) -> None:
                    try:
                        text = cb.read_text_finish(result)
                        if text is None:
                            callback(None)
                            return
                        callback(
                            LocalClip(
                                content_type="text",
                                text=text,
                                mime_type="text/plain",
                            )
                        )
                    except GLib.Error:
                        callback(None)
                    except Exception:
                        callback(None)

                clipboard.read_text_async(None, _on_text)
                return
        except Exception:
            pass
        callback(None)


class DesktopClipboardManager:
    """Coordinates bidirectional clipboard sync, loop suppression, and image transfers."""

    def __init__(
        self,
        transfer_manager: TransferManager,
        loop_guard: ClipboardLoopGuard,
        send_control: Callable[[dict], Awaitable[None]],
        store: PhoneStateStore,
        on_status_toast: Callable[[str], None],
        clipboard_adapter: ClipboardAdapter | None = None,
        *,
        schedule_main: Callable[[Callable[[], None]], None] | None = None,
        schedule_async: Callable[[Coroutine[Any, Any, Any]], Any] | None = None,
        is_window_active: Callable[[], bool] | None = None,
        temp_dir: Path | str | None = None,
    ) -> None:
        self._transfer_manager = transfer_manager
        self._loop_guard = loop_guard
        self._send_control = send_control
        self._store = store
        self._on_status_toast = on_status_toast
        self._adapter: ClipboardAdapter = clipboard_adapter or GdkClipboardAdapter()
        self._schedule_main = schedule_main
        self._schedule_async = schedule_async
        self._is_window_active = is_window_active

        if temp_dir is not None:
            self._temp_dir = Path(temp_dir)
            self._owns_temp_dir = False
        else:
            self._temp_dir = Path(tempfile.mkdtemp(prefix="phonelink-clip-"))
            self._owns_temp_dir = True

        self._pending_meta: OrderedDict[str, ClipboardSyncPayload] = OrderedDict()
        self._completed_images: OrderedDict[str, tuple[Path, str]] = OrderedDict()
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._last_remote_canonical_hash: str | None = None

        self._transfer_manager.register_purpose_handler(
            "clipboard_image",
            prepare_target=self._prepare_image_target,
            on_committed=self._on_image_committed,
            on_cleanup=self._on_image_cleanup,
        )

    def _record_remote_canonical_image_hash(self) -> None:
        canonical = getattr(self._adapter, "last_canonical_image_hash", None)
        self._last_remote_canonical_hash = canonical if isinstance(canonical, str) else None

    def _run_on_main(self, fn: Callable[[], None]) -> None:
        if self._schedule_main is not None:
            self._schedule_main(fn)
        else:
            fn()

    def _spawn_async(self, coro: Coroutine[Any, Any, Any]) -> Any:
        if self._schedule_async is not None:
            return self._schedule_async(coro)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            raise
        task = loop.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    def _store_pending_meta(self, transfer_id: str, meta: ClipboardSyncPayload) -> None:
        if transfer_id in self._pending_meta:
            self._pending_meta.move_to_end(transfer_id)
        self._pending_meta[transfer_id] = meta
        while len(self._pending_meta) > MAX_PENDING_IMAGES:
            self._pending_meta.popitem(last=False)

    def _store_completed_image(self, transfer_id: str, path: Path, digest_hex: str) -> None:
        previous = self._completed_images.pop(transfer_id, None)
        if previous is not None and previous[0] != path:
            _unlink_quietly(previous[0])
        self._completed_images[transfer_id] = (path, digest_hex)
        while len(self._completed_images) > MAX_PENDING_IMAGES:
            _evicted_id, (evicted_path, _evicted_hash) = self._completed_images.popitem(last=False)
            _unlink_quietly(evicted_path)

    def _prepare_image_target(self, offer: TransferOffer) -> tuple[Path, str] | None:
        if not (1 <= offer.size_bytes <= MAX_CLIPBOARD_IMAGE_BYTES):
            return None
        self._temp_dir.mkdir(parents=True, exist_ok=True)
        part_path = self._temp_dir / f".{offer.transfer_id}.clip"
        if part_path.resolve().parent != self._temp_dir.resolve():
            raise OSError("Resolved clipboard temp path escapes temp_dir")
        return part_path, offer.filename

    def _on_image_cleanup(self, offer: TransferOffer, part_path: Path | None) -> None:
        completed = self._completed_images.pop(offer.transfer_id, None)
        if completed is not None and completed[0] != part_path:
            _unlink_quietly(completed[0])
        self._pending_meta.pop(offer.transfer_id, None)
        _unlink_quietly(part_path)

    def _on_image_committed(self, offer: TransferOffer, target_path: Path, digest_hex: str) -> str:
        try:
            size = target_path.stat().st_size
            with target_path.open("rb") as fh:
                header = fh.read(16)
        except OSError as exc:
            _unlink_quietly(target_path)
            self._pending_meta.pop(offer.transfer_id, None)
            raise ValueError("Unable to read committed clipboard image") from exc

        detected = detect_image_mime(header)
        if not (1 <= size <= MAX_CLIPBOARD_IMAGE_BYTES) or detected is None:
            _unlink_quietly(target_path)
            self._pending_meta.pop(offer.transfer_id, None)
            raise ValueError("Invalid clipboard image payload")

        meta = self._pending_meta.pop(offer.transfer_id, None)
        if meta is None:
            self._store_completed_image(offer.transfer_id, target_path, digest_hex)
            return offer.filename

        if not self._finalize_image(meta, target_path, digest_hex):
            raise ValueError("Clipboard image metadata verification failed")
        return offer.filename

    def _finalize_image(
        self,
        meta: ClipboardSyncPayload,
        temp_path: Path,
        committed_hash: str,
    ) -> bool:
        try:
            try:
                size = temp_path.stat().st_size
            except OSError:
                return False
            if not (1 <= size <= MAX_CLIPBOARD_IMAGE_BYTES) or size != meta.size_bytes:
                return False
            try:
                data = temp_path.read_bytes()
            except OSError:
                return False
            if len(data) != meta.size_bytes or not (1 <= len(data) <= MAX_CLIPBOARD_IMAGE_BYTES):
                return False
            detected = detect_image_mime(data)
            if detected is None or detected != meta.mime_type:
                return False
            actual_hash = sha256_hex(data)
            if actual_hash != meta.content_hash:
                return False
            if committed_hash and actual_hash != committed_hash:
                return False
        finally:
            _unlink_quietly(temp_path)

        self._loop_guard.record_remote(actual_hash)

        def _apply() -> None:
            can_apply = self._is_window_active is None or bool(self._is_window_active())
            applied = bool(self._adapter.set_image(data, detected)) if can_apply else False
            if applied:
                self._record_remote_canonical_image_hash()
            self._store.set_clipboard_state(
                ClipboardState(
                    content_type="image",
                    text="",
                    mime_type=detected,
                    image_bytes=data,
                    content_hash=actual_hash,
                    source=meta.source,
                    applied_to_local=applied,
                )
            )
            if applied:
                self._on_status_toast("Clipboard image received from phone")

        self._run_on_main(_apply)
        return True

    async def handle_clipboard_sync(self, payload: ClipboardSyncPayload | dict) -> None:
        """Process an incoming `clipboard_sync` control message."""
        parsed = payload if isinstance(payload, ClipboardSyncPayload) else parse_clipboard_sync(payload)

        if parsed.content_type == "text":
            self._loop_guard.record_remote(parsed.content_hash)

            def _apply_text() -> None:
                can_apply = self._is_window_active is None or bool(self._is_window_active())
                applied = bool(self._adapter.set_text(parsed.text)) if can_apply else False
                if applied:
                    self._last_remote_canonical_hash = None
                self._store.set_clipboard_state(
                    ClipboardState(
                        content_type="text",
                        text=parsed.text,
                        mime_type="text/plain",
                        image_bytes=None,
                        content_hash=parsed.content_hash,
                        source=parsed.source,
                        applied_to_local=applied,
                    )
                )
                if applied:
                    self._on_status_toast("Clipboard received from phone")

            self._run_on_main(_apply_text)
            return

        completed = self._completed_images.pop(parsed.transfer_id, None)
        if completed is None:
            self._store_pending_meta(parsed.transfer_id, parsed)
            return

        temp_path, committed_hash = completed
        self._finalize_image(parsed, temp_path, committed_hash)

    def apply_latest_to_local(self) -> bool:
        """Re-apply the latest stored remote clipboard state to the local clipboard."""
        state = self._store.clipboard_state
        if state is None:
            return False

        self._loop_guard.record_remote(state.content_hash)
        if state.content_type == "text":
            applied = bool(self._adapter.set_text(state.text))
            if applied:
                self._last_remote_canonical_hash = None
        elif state.content_type == "image":
            if not state.image_bytes:
                return False
            applied = bool(self._adapter.set_image(state.image_bytes, state.mime_type))
            if applied:
                self._record_remote_canonical_image_hash()
        else:
            return False

        if applied:
            self._store.set_clipboard_state(replace(state, applied_to_local=True))
        return applied

    def set_local_image(self, data: bytes, mime_type: str) -> bool:
        """Write an image directly to the local clipboard while suppressing echo sync."""
        if not data or len(data) > MAX_CLIPBOARD_IMAGE_BYTES:
            return False
        detected = detect_image_mime(data)
        if detected is None:
            return False
        if mime_type and (mime_type not in CLIPBOARD_IMAGE_MIME_TYPES or mime_type != detected):
            return False

        self._loop_guard.record_remote(sha256_hex(data))
        applied = bool(self._adapter.set_image(data, detected))
        if applied:
            self._record_remote_canonical_image_hash()
        return applied

    def send_local_clipboard(self, *, force: bool = True) -> None:
        """Read the local clipboard and send it to the phone if allowed by size and loop rules."""
        self._adapter.read_clip(lambda clip: self._on_local_clip_read(clip, force=force))

    def _on_local_clip_read(self, clip: LocalClip | None, *, force: bool) -> None:
        if clip is None:
            if force:
                self._on_status_toast("Clipboard is empty")
            return

        if clip.content_type == "text":
            encoded = clip.text.encode("utf-8")
            if len(encoded) > MAX_CLIPBOARD_TEXT_BYTES:
                if force:
                    self._on_status_toast("Clipboard text exceeds 256 KiB limit")
                return
            digest = sha256_hex(encoded)
            if not self._loop_guard.should_send_local(digest, force=force):
                return
            msg = build_clipboard_sync(
                "text",
                clip.text,
                "text/plain",
                len(encoded),
                digest,
                transfer_id="",
                source="desktop",
            )
            self._spawn_async(self._send_text_message(msg, digest, force=force))
            return

        if clip.content_type == "image":
            data = clip.image_bytes
            if not data or len(data) > MAX_CLIPBOARD_IMAGE_BYTES:
                if force:
                    self._on_status_toast("Clipboard image exceeds 20 MiB limit")
                return
            detected = detect_image_mime(data)
            if detected is None:
                if force:
                    self._on_status_toast("Unsupported clipboard image format")
                return
            digest = sha256_hex(data)
            if (
                not force
                and self._last_remote_canonical_hash is not None
                and digest == self._last_remote_canonical_hash
            ):
                return
            if not self._loop_guard.should_send_local(digest, force=force):
                return
            transfer_id = f"tx-clip-{uuid.uuid4().hex[:16]}"
            ext = _MIME_TO_EXT.get(detected, "png")
            filename = f"clipboard.{ext}"
            msg = build_clipboard_sync(
                "image",
                "",
                detected,
                len(data),
                digest,
                transfer_id=transfer_id,
                source="desktop",
            )
            self._spawn_async(
                self._send_image_message(
                    msg,
                    digest,
                    data,
                    detected,
                    filename,
                    transfer_id,
                    force=force,
                )
            )
            return

    async def _send_text_message(self, msg: dict, digest: str, *, force: bool) -> None:
        try:
            await self._send_control(msg)
        except Exception:
            if force:
                self._run_on_main(lambda: self._on_status_toast("Failed to send clipboard"))
            return
        self._loop_guard.record_sent(digest)

        def _on_sent() -> None:
            self._last_remote_canonical_hash = None
            self._on_status_toast("Clipboard sent")

        self._run_on_main(_on_sent)

    async def _send_image_message(
        self,
        msg: dict,
        digest: str,
        data: bytes,
        mime_type: str,
        filename: str,
        transfer_id: str,
        *,
        force: bool,
    ) -> None:
        try:
            await self._transfer_manager.queue_outgoing_bytes(
                data,
                purpose="clipboard_image",
                filename=filename,
                mime_type=mime_type,
                transfer_id=transfer_id,
            )
        except Exception as exc:
            _LOGGER.warning("Failed to queue outgoing clipboard image %s: %s", transfer_id, exc)
            if force:
                self._run_on_main(lambda: self._on_status_toast("Failed to send clipboard image"))
            return

        try:
            await self._send_control(msg)
        except Exception as exc:
            _LOGGER.warning(
                "Failed to send clipboard_sync for image %s; cancelling outgoing transfer: %s",
                transfer_id,
                exc,
            )
            with contextlib.suppress(Exception):
                await self._transfer_manager.cancel_transfer(transfer_id, "io_error")
            if force:
                self._run_on_main(lambda: self._on_status_toast("Failed to send clipboard image"))
            return

        self._loop_guard.record_sent(digest)

        def _on_sent() -> None:
            self._last_remote_canonical_hash = None
            self._on_status_toast("Clipboard image sent")

        self._run_on_main(_on_sent)

    def on_disconnected(self) -> None:
        """Clear pending clipboard image correlations and remove orphaned temp files."""
        self._pending_meta.clear()
        while self._completed_images:
            _tid, (path, _digest) = self._completed_images.popitem(last=False)
            _unlink_quietly(path)

    def cleanup(self) -> None:
        """Release all pending temp files and remove auto-created temporary directory."""
        self.on_disconnected()
        if self._owns_temp_dir:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
