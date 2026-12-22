"""Async file/image transfer manager over isolated mTLS binary transfer channels."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import mimetypes
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from phonelink.protocol.framing import ProtocolError
from phonelink.protocol.transfer_framing import (
    DEFAULT_TRANSFER_CHUNK_BYTES,
    MAX_TRANSFER_FRAME_BYTES,
    TRANSFER_FLAG_ABORT,
    TRANSFER_FLAG_DATA,
    TRANSFER_FLAG_EOF,
    TRANSFER_HEADER_OVERHEAD,
    encode_transfer_frame,
    read_transfer_frame,
)
from phonelink.state.models import (
    TRANSFER_MAX_BYTES_BY_PURPOSE,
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

TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})
PROGRESS_INTERVAL_SEC = 0.1


class _TransferError(Exception):
    def __init__(self, message: str, cancel_reason: str = "io_error") -> None:
        super().__init__(message)
        self.cancel_reason = cancel_reason


class _TransferCancelled(Exception):
    def __init__(self, reason: str = "user_cancelled") -> None:
        super().__init__(reason)
        self.reason = reason


async def _maybe_await(value: object) -> object:
    if inspect.isawaitable(value):
        return await value
    return value


@dataclass
class TransferRecord:
    """Observable snapshot of a single incoming or outgoing transfer."""

    transfer_id: str
    direction: str
    purpose: str
    filename: str
    mime_type: str
    size_bytes: int
    bytes_transferred: int = 0
    state: str = "queued"
    saved_path: str | None = None
    error: str = ""


PrepareTargetFn = Callable[
    [TransferOffer],
    tuple[Path, str] | None | Awaitable[tuple[Path, str] | None],
]
OnCommittedFn = Callable[
    [TransferOffer, Path, str],
    str | Path | None | Awaitable[str | Path | None],
]
OnCleanupFn = Callable[
    [TransferOffer, Path | None],
    None | Awaitable[None],
]


@dataclass(frozen=True)
class _PurposeHandler:
    prepare_target: PrepareTargetFn
    on_committed: OnCommittedFn
    on_cleanup: OnCleanupFn


@dataclass
class _TransferEntry:
    record: TransferRecord
    offer: TransferOffer
    part_path: Path | None = None
    final_label: str = ""
    handler: _PurposeHandler | None = None
    writer: asyncio.StreamWriter | None = None
    source_path: Path | None = None
    source_bytes: bytes | None = None
    accept_event: asyncio.Event = field(default_factory=asyncio.Event)
    stream_done_event: asyncio.Event = field(default_factory=asyncio.Event)
    accepted: bool | None = None
    accept_reason: str = ""
    cancel_requested: bool = False
    cancel_reason: str = ""
    last_emit_ts: float = 0.0
    last_emit_pct: int = -1
    terminal: bool = False
    completed_notified: bool = False
    cleaned_up: bool = False
    counted_active: bool = False
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    socket_task: asyncio.Task[None] | None = None
    outgoing_task: asyncio.Task[None] | None = None


class TransferManager:
    """Coordinates control-channel transfer negotiation and binary transfer streams."""

    def __init__(
        self,
        downloads_dir: Path,
        send_control: Callable[[dict], Awaitable[None]],
        on_update: Callable[[TransferRecord], None],
        on_completed: Callable[[TransferRecord], None] | None = None,
        max_concurrent: int = 4,
        chunk_bytes: int = DEFAULT_TRANSFER_CHUNK_BYTES,
        idle_timeout: float = 60.0,
        accept_timeout: float = 30.0,
    ) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        max_chunk = MAX_TRANSFER_FRAME_BYTES - TRANSFER_HEADER_OVERHEAD
        if not (1 <= chunk_bytes <= max_chunk):
            raise ValueError(f"chunk_bytes must be in 1..{max_chunk}")

        self._downloads_dir = Path(downloads_dir)
        self._send_control = send_control
        self._on_update = on_update
        self._on_completed = on_completed
        self._max_concurrent = max_concurrent
        self._chunk_bytes = chunk_bytes
        self._idle_timeout = idle_timeout
        self._accept_timeout = accept_timeout

        self._entries: dict[str, _TransferEntry] = {}
        self._handlers: dict[str, _PurposeHandler] = {}
        self._outgoing_semaphore = asyncio.Semaphore(max_concurrent)
        self._active_incoming = 0
        self._pending_incoming_ids: set[str] = set()
        self._background_tasks: set[asyncio.Task[None]] = set()

        self.register_purpose_handler(
            "file",
            prepare_target=self._default_file_prepare,
            on_committed=self._default_file_commit,
            on_cleanup=self._default_file_cleanup,
        )

    def register_purpose_handler(
        self,
        purpose: str,
        *,
        prepare_target: PrepareTargetFn,
        on_committed: OnCommittedFn,
        on_cleanup: OnCleanupFn,
    ) -> None:
        """Register storage prepare/commit/cleanup hooks for a transfer purpose."""
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("purpose must be a non-blank string")
        self._handlers[purpose] = _PurposeHandler(
            prepare_target=prepare_target,
            on_committed=on_committed,
            on_cleanup=on_cleanup,
        )

    def _default_file_prepare(self, offer: TransferOffer) -> tuple[Path, str]:
        self._downloads_dir.mkdir(parents=True, exist_ok=True)
        safe_name = sanitize_filename(offer.filename)
        part_path = self._downloads_dir / f".{offer.transfer_id}.part"
        if part_path.resolve().parent != self._downloads_dir.resolve():
            raise OSError("Resolved partial path escapes downloads_dir")
        return part_path, safe_name

    def _default_file_commit(self, offer: TransferOffer, target_path: Path, sha256_hex: str) -> str:
        self._downloads_dir.mkdir(parents=True, exist_ok=True)
        safe_name = sanitize_filename(offer.filename)
        dest_path = unique_destination_path(self._downloads_dir, safe_name)
        if dest_path.resolve().parent != self._downloads_dir.resolve():
            raise OSError("Resolved destination path escapes downloads_dir")
        os.replace(target_path, dest_path)
        return str(dest_path)

    def _default_file_cleanup(self, offer: TransferOffer, part_path: Path | None) -> None:
        if part_path is not None:
            with contextlib.suppress(OSError):
                part_path.unlink(missing_ok=True)

    def _emit_update(self, entry: _TransferEntry) -> None:
        self._on_update(replace(entry.record))

    def _emit_completed(self, entry: _TransferEntry) -> None:
        if entry.completed_notified:
            return
        entry.completed_notified = True
        if self._on_completed is not None:
            self._on_completed(replace(entry.record))

    def _maybe_emit_progress(self, entry: _TransferEntry) -> None:
        now = time.monotonic()
        size = entry.offer.size_bytes
        pct = 100 if size == 0 else min(100, (entry.record.bytes_transferred * 100) // size)
        if (now - entry.last_emit_ts) >= PROGRESS_INTERVAL_SEC or pct > entry.last_emit_pct:
            entry.last_emit_ts = now
            entry.last_emit_pct = pct
            self._emit_update(entry)

    def _release_incoming_slot(self, entry: _TransferEntry) -> None:
        if entry.counted_active:
            entry.counted_active = False
            self._active_incoming = max(0, self._active_incoming - 1)

    async def _run_cleanup_once(self, entry: _TransferEntry) -> None:
        if entry.cleaned_up:
            return
        entry.cleaned_up = True
        if entry.handler is not None:
            with contextlib.suppress(Exception):
                await _maybe_await(entry.handler.on_cleanup(entry.offer, entry.part_path))

    async def _send_abort_best_effort(
        self,
        entry: _TransferEntry,
        writer: asyncio.StreamWriter | None,
        *,
        skip_if_locked: bool = False,
    ) -> None:
        if writer is None or writer.is_closing():
            return
        if skip_if_locked and entry.write_lock.locked():
            return
        with contextlib.suppress(Exception):
            async with entry.write_lock:
                if writer.is_closing():
                    return
                writer.write(encode_transfer_frame(TRANSFER_FLAG_ABORT, 0, b""))
                await asyncio.wait_for(writer.drain(), timeout=0.5)

    async def _close_writer(self, writer: asyncio.StreamWriter | None) -> None:
        if writer is None:
            return
        if not writer.is_closing():
            writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()

    async def _safe_send_control(self, message: dict) -> None:
        with contextlib.suppress(Exception):
            await self._send_control(message)

    def records(self) -> list[TransferRecord]:
        """Return snapshots of all tracked transfers."""
        return [replace(entry.record) for entry in self._entries.values()]

    def clear_finished(self) -> None:
        """Remove transfers in completed, failed, or cancelled states."""
        finished_ids = [
            tid for tid, entry in self._entries.items() if entry.record.state in TERMINAL_STATES
        ]
        for tid in finished_ids:
            del self._entries[tid]

    async def handle_control_message(self, message: dict) -> bool:
        """Handle a control-channel transfer message. Returns True if consumed."""
        msg_type = message.get("type")
        if msg_type == "transfer_offer":
            await self._handle_offer(message.get("payload"))
            return True
        if msg_type == "transfer_accept":
            self._handle_accept(message.get("payload"))
            return True
        if msg_type == "transfer_cancel":
            await self._handle_remote_cancel(message.get("payload"))
            return True
        if msg_type == "transfer_complete":
            self._handle_remote_complete(message.get("payload"))
            return True
        return False

    async def _handle_offer(self, payload: object) -> None:
        try:
            offer = parse_transfer_offer(payload)
        except ProtocolError:
            if isinstance(payload, dict):
                raw_id = payload.get("transfer_id")
                if isinstance(raw_id, str) and is_valid_transfer_id(raw_id):
                    await self._safe_send_control(
                        build_transfer_accept(raw_id, False, "rejected")
                    )
            return

        if offer.direction != "phone_to_desktop":
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "unsupported")
            )
            return

        if offer.transfer_id in self._entries or offer.transfer_id in self._pending_incoming_ids:
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "rejected")
            )
            return

        handler = self._handlers.get(offer.purpose)
        if handler is None:
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "unsupported")
            )
            return

        max_allowed = TRANSFER_MAX_BYTES_BY_PURPOSE.get(offer.purpose)
        if max_allowed is None or offer.size_bytes > max_allowed:
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "too_large")
            )
            return

        if self._active_incoming >= self._max_concurrent:
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "busy")
            )
            return

        # Reserve both the transfer_id and the incoming concurrency slot before awaiting
        # prepare_target so concurrent offers cannot bypass max_concurrent or duplicate the ID.
        self._pending_incoming_ids.add(offer.transfer_id)
        self._active_incoming += 1
        try:
            prepared = await _maybe_await(handler.prepare_target(offer))
        except OSError:
            self._pending_incoming_ids.discard(offer.transfer_id)
            self._active_incoming = max(0, self._active_incoming - 1)
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "storage_error")
            )
            return
        except Exception:
            self._pending_incoming_ids.discard(offer.transfer_id)
            self._active_incoming = max(0, self._active_incoming - 1)
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "rejected")
            )
            return

        if prepared is None:
            self._pending_incoming_ids.discard(offer.transfer_id)
            self._active_incoming = max(0, self._active_incoming - 1)
            await self._safe_send_control(
                build_transfer_accept(offer.transfer_id, False, "rejected")
            )
            return

        part_path, final_label = prepared  # type: ignore[misc]
        safe_display = sanitize_filename(offer.filename)
        entry = _TransferEntry(
            record=TransferRecord(
                transfer_id=offer.transfer_id,
                direction=offer.direction,
                purpose=offer.purpose,
                filename=safe_display,
                mime_type=offer.mime_type,
                size_bytes=offer.size_bytes,
                state="offering",
            ),
            offer=offer,
            part_path=Path(part_path),
            final_label=final_label,
            handler=handler,
            counted_active=True,
        )
        self._pending_incoming_ids.discard(offer.transfer_id)
        self._entries[offer.transfer_id] = entry
        self._emit_update(entry)

        try:
            await self._send_control(build_transfer_accept(offer.transfer_id, True, "ok"))
        except Exception as exc:
            await self._run_cleanup_once(entry)
            self._release_incoming_slot(entry)
            entry.record.state = "failed"
            entry.record.error = str(exc) or "send_accept_failed"
            entry.terminal = True
            self._emit_update(entry)

    def _handle_accept(self, payload: object) -> None:
        try:
            acc = parse_transfer_accept(payload)
        except ProtocolError:
            return
        entry = self._entries.get(acc.transfer_id)
        if entry is None or entry.offer.direction != "desktop_to_phone":
            return
        if entry.accepted is not None:
            return

        entry.accepted = acc.accepted
        entry.accept_reason = acc.reason
        entry.accept_event.set()
        if not acc.accepted and not entry.terminal:
            entry.record.state = "failed"
            entry.record.error = acc.reason
            entry.terminal = True
            entry.stream_done_event.set()
            self._emit_update(entry)

    async def _handle_remote_cancel(self, payload: object) -> None:
        try:
            cancel = parse_transfer_cancel(payload)
        except ProtocolError:
            return
        entry = self._entries.get(cancel.transfer_id)
        if entry is None:
            return
        await self._abort_entry(entry, reason=cancel.reason, send_control_cancel=False)

    def _handle_remote_complete(self, payload: object) -> None:
        try:
            comp = parse_transfer_complete(payload)
        except ProtocolError:
            return
        entry = self._entries.get(comp.transfer_id)
        if entry is None:
            return
        if entry.offer.direction != "desktop_to_phone":
            # Reconcile peer-reported failure after FLAG_ABORT (which carries no error code).
            if (
                comp.status == "failed"
                and entry.record.state == "cancelled"
                and entry.record.error == "aborted"
            ):
                entry.record.state = "failed"
                entry.record.error = comp.error or "io_error"
                self._emit_update(entry)
            return
        if entry.record.state == "failed" and comp.status in ("completed", "cancelled"):
            return
        if entry.record.state == "cancelled" and (
            comp.status == "completed" or entry.cancel_requested
        ):
            return

        prev_state = entry.record.state
        entry.record.bytes_transferred = comp.bytes_transferred
        if comp.saved_name:
            entry.record.saved_path = comp.saved_name
        if comp.error:
            entry.record.error = comp.error
        elif comp.status == "completed":
            entry.record.error = ""
        entry.record.state = comp.status
        entry.terminal = True
        entry.accept_event.set()
        entry.stream_done_event.set()
        self._emit_update(entry)
        if comp.status == "completed" and prev_state != "completed":
            self._emit_completed(entry)

    async def handle_transfer_socket(
        self,
        device_id: str,
        transfer_id: str,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Serve an authenticated binary `channel="transfer"` socket."""
        del device_id  # Reserved for multi-device routing.
        entry = self._entries.get(transfer_id)
        if (
            entry is None
            or entry.terminal
            or entry.cancel_requested
            or entry.socket_task is not None
            or entry.writer is not None
        ):
            await self._close_writer(writer)
            return

        entry.writer = writer
        entry.socket_task = asyncio.current_task()
        try:
            if entry.offer.direction == "phone_to_desktop":
                await self._run_incoming_socket(entry, reader, writer)
            else:
                await self._run_outgoing_socket(entry, reader, writer)
        except asyncio.CancelledError:
            if not entry.cancel_requested:
                raise
        finally:
            entry.socket_task = None
            entry.writer = None
            await self._close_writer(writer)
            if entry.offer.direction == "desktop_to_phone":
                entry.stream_done_event.set()

    async def _run_incoming_socket(
        self,
        entry: _TransferEntry,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        offer = entry.offer
        part_path = entry.part_path
        handler = entry.handler
        if part_path is None or handler is None:
            await self._fail_incoming(entry, writer, "Missing transfer handler", send_abort=True)
            return

        entry.record.state = "transferring"
        entry.last_emit_ts = time.monotonic()
        entry.last_emit_pct = 0
        self._emit_update(entry)

        hasher = hashlib.sha256()
        expected_offset = 0
        expected_size = offer.size_bytes
        digest_hex = ""

        try:
            part_path.parent.mkdir(parents=True, exist_ok=True)
            with part_path.open("wb") as fh:
                while True:
                    if entry.cancel_requested:
                        raise _TransferCancelled(entry.cancel_reason or "user_cancelled")
                    packet = await asyncio.wait_for(
                        read_transfer_frame(reader),
                        timeout=self._idle_timeout,
                    )
                    if entry.cancel_requested:
                        raise _TransferCancelled(entry.cancel_reason or "user_cancelled")

                    if packet.flags == TRANSFER_FLAG_ABORT:
                        raise _TransferCancelled("aborted")

                    if packet.flags == TRANSFER_FLAG_DATA:
                        if packet.offset != expected_offset:
                            raise _TransferError(
                                f"Non-contiguous offset: expected {expected_offset}, got {packet.offset}",
                                cancel_reason="io_error",
                            )
                        new_total = expected_offset + len(packet.data)
                        if new_total > expected_size:
                            raise _TransferError(
                                f"Received {new_total} bytes, exceeds declared {expected_size}",
                                cancel_reason="io_error",
                            )
                        fh.write(packet.data)
                        hasher.update(packet.data)
                        expected_offset = new_total
                        entry.record.bytes_transferred = expected_offset
                        self._maybe_emit_progress(entry)
                        continue

                    if packet.flags == TRANSFER_FLAG_EOF:
                        if packet.offset != expected_offset:
                            raise _TransferError(
                                f"EOF offset mismatch: expected {expected_offset}, got {packet.offset}",
                                cancel_reason="io_error",
                            )
                        if expected_offset != expected_size:
                            raise _TransferError(
                                f"Size mismatch: expected {expected_size}, got {expected_offset}",
                                cancel_reason="io_error",
                            )
                        expected_digest = hasher.digest()
                        if packet.data != expected_digest:
                            raise _TransferError(
                                "SHA-256 checksum mismatch",
                                cancel_reason="checksum_mismatch",
                            )
                        fh.flush()
                        with contextlib.suppress(OSError):
                            os.fsync(fh.fileno())
                        digest_hex = expected_digest.hex()
                        break

                    raise _TransferError(
                        f"Unsupported transfer frame flags 0x{packet.flags:02x}",
                        cancel_reason="io_error",
                    )

            saved = await _maybe_await(handler.on_committed(offer, part_path, digest_hex))
            if entry.terminal or entry.cancel_requested:
                self._release_incoming_slot(entry)
                return
        except asyncio.CancelledError:
            await self._cancel_incoming(entry, writer, entry.cancel_reason or "disconnected")
            raise
        except _TransferCancelled as exc:
            await self._cancel_incoming(entry, writer, exc.reason)
            return
        except (_TransferError, ProtocolError, OSError, ConnectionError, asyncio.TimeoutError) as exc:
            if entry.cancel_requested:
                await self._cancel_incoming(entry, writer, entry.cancel_reason or "user_cancelled")
            else:
                await self._fail_incoming(entry, writer, str(exc), send_abort=True)
            return
        except Exception as exc:
            await self._fail_incoming(entry, writer, str(exc), send_abort=True)
            return

        if isinstance(saved, Path):
            saved_path = str(saved)
            saved_name = saved.name
        elif isinstance(saved, str) and saved:
            saved_path = saved
            saved_name = Path(saved).name
        else:
            saved_path = str(part_path)
            saved_name = entry.final_label or sanitize_filename(offer.filename)

        entry.record.bytes_transferred = expected_offset
        entry.record.saved_path = saved_path
        entry.record.error = ""
        entry.record.state = "completed"
        entry.terminal = True
        self._release_incoming_slot(entry)

        await self._safe_send_control(
            build_transfer_complete(
                offer.transfer_id,
                "completed",
                expected_offset,
                sha256=digest_hex,
                saved_name=saved_name,
                error="",
            )
        )
        self._emit_update(entry)
        self._emit_completed(entry)

    async def _cancel_incoming(
        self,
        entry: _TransferEntry,
        writer: asyncio.StreamWriter,
        reason: str,
    ) -> None:
        already_terminal = entry.terminal
        entry.cancel_requested = True
        entry.cancel_reason = reason
        entry.terminal = True
        await self._run_cleanup_once(entry)
        self._release_incoming_slot(entry)
        await self._send_abort_best_effort(entry, writer)
        if not already_terminal:
            entry.record.state = "cancelled"
            entry.record.error = reason
            await self._safe_send_control(
                build_transfer_complete(
                    entry.offer.transfer_id,
                    "cancelled",
                    entry.record.bytes_transferred,
                    sha256="",
                    saved_name="",
                    error=reason,
                )
            )
            self._emit_update(entry)

    async def _fail_incoming(
        self,
        entry: _TransferEntry,
        writer: asyncio.StreamWriter,
        error: str,
        *,
        send_abort: bool,
    ) -> None:
        already_terminal = entry.terminal
        entry.terminal = True
        await self._run_cleanup_once(entry)
        self._release_incoming_slot(entry)
        if send_abort:
            await self._send_abort_best_effort(entry, writer)
        if not already_terminal:
            entry.record.state = "failed"
            entry.record.error = error
            await self._safe_send_control(
                build_transfer_complete(
                    entry.offer.transfer_id,
                    "failed",
                    entry.record.bytes_transferred,
                    sha256="",
                    saved_name="",
                    error=error,
                )
            )
            self._emit_update(entry)

    async def _run_outgoing_socket(
        self,
        entry: _TransferEntry,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        del reader
        try:
            if entry.accepted is None:
                try:
                    await asyncio.wait_for(entry.accept_event.wait(), timeout=self._accept_timeout)
                except asyncio.TimeoutError:
                    entry.accept_event.set()
                    entry.stream_done_event.set()
                    if not entry.terminal:
                        entry.record.state = "failed"
                        entry.record.error = "accept_timeout"
                        entry.terminal = True
                        self._emit_update(entry)
                        await self._safe_send_control(
                            build_transfer_cancel(entry.offer.transfer_id, "timeout")
                        )
                    return

            if entry.cancel_requested or not entry.accepted:
                return

            entry.record.state = "transferring"
            entry.last_emit_ts = time.monotonic()
            entry.last_emit_pct = 0
            self._emit_update(entry)

            hasher = hashlib.sha256()
            offset = 0
            chunk_size = self._chunk_bytes

            if entry.source_bytes is not None:
                data = entry.source_bytes
                total = len(data)
                while offset < total:
                    if entry.cancel_requested:
                        raise _TransferCancelled(entry.cancel_reason or "user_cancelled")
                    chunk = data[offset : offset + chunk_size]
                    async with entry.write_lock:
                        if entry.cancel_requested or writer.is_closing():
                            raise _TransferCancelled(entry.cancel_reason or "user_cancelled")
                        writer.write(encode_transfer_frame(TRANSFER_FLAG_DATA, offset, chunk))
                        await writer.drain()
                    hasher.update(chunk)
                    offset += len(chunk)
                    entry.record.bytes_transferred = offset
                    self._maybe_emit_progress(entry)
            elif entry.source_path is not None:
                with entry.source_path.open("rb") as fh:
                    while True:
                        if entry.cancel_requested:
                            raise _TransferCancelled(entry.cancel_reason or "user_cancelled")
                        chunk = fh.read(chunk_size)
                        if not chunk:
                            break
                        async with entry.write_lock:
                            if entry.cancel_requested or writer.is_closing():
                                raise _TransferCancelled(entry.cancel_reason or "user_cancelled")
                            writer.write(encode_transfer_frame(TRANSFER_FLAG_DATA, offset, chunk))
                            await writer.drain()
                        hasher.update(chunk)
                        offset += len(chunk)
                        entry.record.bytes_transferred = offset
                        self._maybe_emit_progress(entry)
            else:
                raise _TransferError("Missing outgoing source data")

            if entry.cancel_requested:
                raise _TransferCancelled(entry.cancel_reason or "user_cancelled")

            async with entry.write_lock:
                if entry.cancel_requested or writer.is_closing():
                    raise _TransferCancelled(entry.cancel_reason or "user_cancelled")
                writer.write(encode_transfer_frame(TRANSFER_FLAG_EOF, offset, hasher.digest()))
                await writer.drain()

            if not entry.terminal:
                entry.record.bytes_transferred = offset
                entry.record.state = "completed"
                entry.record.error = ""
                entry.terminal = True
                self._emit_update(entry)
                self._emit_completed(entry)
        except asyncio.CancelledError:
            await self._send_abort_best_effort(entry, writer, skip_if_locked=True)
            if not entry.terminal:
                entry.record.state = "cancelled"
                entry.record.error = entry.cancel_reason or "disconnected"
                entry.terminal = True
                self._emit_update(entry)
            raise
        except _TransferCancelled as exc:
            await self._send_abort_best_effort(entry, writer, skip_if_locked=True)
            if not entry.terminal:
                entry.record.state = "cancelled"
                entry.record.error = exc.reason
                entry.terminal = True
                self._emit_update(entry)
        except (OSError, ConnectionError, ProtocolError, _TransferError) as exc:
            await self._send_abort_best_effort(entry, writer, skip_if_locked=True)
            with contextlib.suppress(Exception):
                await self._send_control(build_transfer_cancel(entry.offer.transfer_id, "io_error"))
            if not entry.terminal:
                entry.record.state = "failed"
                entry.record.error = str(exc)
                entry.terminal = True
                self._emit_update(entry)

    def _new_transfer_id(self) -> str:
        return f"tx-{uuid.uuid4().hex[:16]}"

    def _spawn_outgoing(self, entry: _TransferEntry) -> None:
        task = asyncio.create_task(self._offer_outgoing(entry))
        entry.outgoing_task = task
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _offer_outgoing(self, entry: _TransferEntry) -> None:
        async with self._outgoing_semaphore:
            if entry.cancel_requested or entry.terminal:
                return

            entry.record.state = "offering"
            self._emit_update(entry)

            offer = entry.offer
            try:
                await self._send_control(
                    build_transfer_offer(
                        offer.transfer_id,
                        offer.direction,
                        offer.purpose,
                        offer.filename,
                        offer.mime_type,
                        offer.size_bytes,
                        photo_id=offer.photo_id,
                    )
                )
            except Exception as exc:
                if not entry.terminal:
                    entry.record.state = "failed"
                    entry.record.error = str(exc) or "send_offer_failed"
                    entry.terminal = True
                    entry.accept_event.set()
                    entry.stream_done_event.set()
                    self._emit_update(entry)
                return

            try:
                await asyncio.wait_for(entry.accept_event.wait(), timeout=self._accept_timeout)
            except asyncio.TimeoutError:
                if not entry.terminal:
                    entry.record.state = "failed"
                    entry.record.error = "accept_timeout"
                    entry.terminal = True
                    entry.stream_done_event.set()
                    self._emit_update(entry)
                    await self._safe_send_control(
                        build_transfer_cancel(offer.transfer_id, "timeout")
                    )
                return
            except asyncio.CancelledError:
                if not entry.terminal:
                    entry.record.state = "cancelled"
                    entry.record.error = entry.cancel_reason or "disconnected"
                    entry.terminal = True
                    entry.stream_done_event.set()
                    self._emit_update(entry)
                raise

            if not entry.accepted or entry.cancel_requested or entry.terminal:
                entry.stream_done_event.set()
                return

            try:
                await entry.stream_done_event.wait()
            except asyncio.CancelledError:
                if not entry.terminal:
                    entry.record.state = "cancelled"
                    entry.record.error = entry.cancel_reason or "disconnected"
                    entry.terminal = True
                    self._emit_update(entry)
                raise

    async def queue_outgoing_files(self, paths: list[Path]) -> list[str]:
        """Queue one or more local files to send to Android, bounded by `max_concurrent`."""
        transfer_ids: list[str] = []
        max_file_bytes = TRANSFER_MAX_BYTES_BY_PURPOSE["file"]
        for raw_path in paths:
            path = Path(raw_path)
            size_bytes = path.stat().st_size
            if size_bytes > max_file_bytes:
                raise ProtocolError(f"File exceeds maximum size ({max_file_bytes} bytes): {path.name}")
            mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            transfer_id = self._new_transfer_id()
            safe_name = sanitize_filename(path.name)
            offer = TransferOffer(
                transfer_id=transfer_id,
                direction="desktop_to_phone",
                purpose="file",
                filename=safe_name,
                mime_type=mime_type,
                size_bytes=size_bytes,
                photo_id="",
            )
            entry = _TransferEntry(
                record=TransferRecord(
                    transfer_id=transfer_id,
                    direction=offer.direction,
                    purpose=offer.purpose,
                    filename=safe_name,
                    mime_type=mime_type,
                    size_bytes=size_bytes,
                    state="queued",
                ),
                offer=offer,
                source_path=path,
            )
            self._entries[transfer_id] = entry
            self._emit_update(entry)
            self._spawn_outgoing(entry)
            transfer_ids.append(transfer_id)
        return transfer_ids

    async def queue_outgoing_bytes(
        self,
        data: bytes,
        *,
        purpose: str,
        filename: str,
        mime_type: str,
        transfer_id: str | None = None,
    ) -> str:
        """Queue an in-memory payload (e.g. clipboard image) to send to Android."""
        max_bytes = TRANSFER_MAX_BYTES_BY_PURPOSE.get(purpose)
        if max_bytes is None:
            raise ProtocolError(f"Unsupported transfer purpose: {purpose!r}")
        payload = bytes(data)
        if len(payload) > max_bytes:
            raise ProtocolError(
                f"Payload exceeds maximum size for purpose {purpose!r} ({max_bytes} bytes)"
            )
        if transfer_id is None:
            tid = self._new_transfer_id()
        else:
            if not is_valid_transfer_id(transfer_id):
                raise ProtocolError(f"Invalid transfer_id: {transfer_id!r}")
            tid = transfer_id
        if tid in self._entries:
            raise ProtocolError(f"Transfer id already exists: {tid!r}")

        safe_name = sanitize_filename(filename)
        offer = TransferOffer(
            transfer_id=tid,
            direction="desktop_to_phone",
            purpose=purpose,
            filename=safe_name,
            mime_type=mime_type,
            size_bytes=len(payload),
            photo_id="",
        )
        entry = _TransferEntry(
            record=TransferRecord(
                transfer_id=tid,
                direction=offer.direction,
                purpose=offer.purpose,
                filename=safe_name,
                mime_type=mime_type,
                size_bytes=len(payload),
                state="queued",
            ),
            offer=offer,
            source_bytes=payload,
        )
        self._entries[tid] = entry
        self._emit_update(entry)
        self._spawn_outgoing(entry)
        return tid

    async def _abort_entry(
        self,
        entry: _TransferEntry,
        *,
        reason: str,
        send_control_cancel: bool,
    ) -> None:
        if entry.terminal:
            return
        entry.cancel_requested = True
        entry.cancel_reason = reason
        entry.terminal = True
        entry.accept_event.set()
        entry.stream_done_event.set()
        entry.record.state = "cancelled"
        entry.record.error = reason
        self._release_incoming_slot(entry)

        if send_control_cancel:
            await self._safe_send_control(build_transfer_cancel(entry.offer.transfer_id, reason))

        writer = entry.writer
        if writer is not None and not writer.is_closing() and reason != "disconnected":
            # Never race with an in-flight writer.drain() or stall cancellation on backpressure.
            await self._send_abort_best_effort(entry, writer, skip_if_locked=True)

        current = asyncio.current_task()
        socket_task = entry.socket_task
        outgoing_task = entry.outgoing_task
        if socket_task is not None and socket_task is not current and not socket_task.done():
            socket_task.cancel()
        if outgoing_task is not None and outgoing_task is not current and not outgoing_task.done():
            outgoing_task.cancel()

        if writer is not None and not writer.is_closing():
            writer.close()
        await self._close_writer(writer)

        if entry.offer.direction == "phone_to_desktop":
            await self._run_cleanup_once(entry)

        self._emit_update(entry)

    async def cancel_transfer(self, transfer_id: str, reason: str = "user_cancelled") -> None:
        """Cancel a single queued, offering, or active transfer."""
        entry = self._entries.get(transfer_id)
        if entry is None:
            return
        await self._abort_entry(
            entry,
            reason=reason,
            send_control_cancel=(reason != "disconnected"),
        )

    async def cancel_all(self, reason: str = "disconnected") -> None:
        """Cancel all non-terminal transfers and clean up any partial files."""
        entries = list(self._entries.values())
        for entry in entries:
            if not entry.terminal:
                await self._abort_entry(
                    entry,
                    reason=reason,
                    send_control_cancel=(reason != "disconnected"),
                )
        pending = [t for t in self._background_tasks if not t.done()]
        if pending:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
