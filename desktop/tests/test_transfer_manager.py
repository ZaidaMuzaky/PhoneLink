"""Pure-stdlib async tests for TransferManager (compatible with pytest and plain python3)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

from phonelink.protocol.transfer_framing import (
    TRANSFER_FLAG_ABORT,
    TRANSFER_FLAG_DATA,
    TRANSFER_FLAG_EOF,
    encode_transfer_frame,
    read_transfer_frame,
)
from phonelink.state.models import (
    build_transfer_accept,
    build_transfer_complete,
    build_transfer_offer,
)
from phonelink.transfer.manager import TransferManager, TransferRecord


async def _with_loopback_stream(
    server_fn: Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]],
    client_fn: Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]],
) -> None:
    server_done = asyncio.Event()
    server_errors: list[BaseException] = []

    async def _handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await server_fn(reader, writer)
        except BaseException as exc:
            server_errors.append(exc)
        finally:
            if not writer.is_closing():
                writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            server_done.set()

    srv = await asyncio.start_server(_handler, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            await client_fn(reader, writer)
        finally:
            if not writer.is_closing():
                writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
        await asyncio.wait_for(server_done.wait(), timeout=5.0)
        if server_errors:
            raise server_errors[0]
    finally:
        srv.close()
        await srv.wait_closed()


def _find_messages(sent: list[dict], msg_type: str) -> list[dict]:
    return [m for m in sent if m.get("type") == msg_type]


def test_incoming_file_roundtrip_and_sha256_verified() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []
            updates: list[TransferRecord] = []
            completed: list[TransferRecord] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=updates.append,
                on_completed=completed.append,
                chunk_bytes=4096,
            )

            data = (b"PhoneLink transfer test payload! " * 500) + "日本語".encode("utf-8")
            digest = hashlib.sha256(data).digest()
            offer = build_transfer_offer(
                "tx-roundtrip-1",
                "phone_to_desktop",
                "file",
                "report-日本語.txt",
                "text/plain",
                len(data),
            )
            handled = await mgr.handle_control_message(offer)
            assert handled is True

            accepts = _find_messages(sent, "transfer_accept")
            assert len(accepts) == 1
            assert accepts[0]["payload"] == {
                "transfer_id": "tx-roundtrip-1",
                "accepted": True,
                "reason": "ok",
            }

            async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-roundtrip-1", r, w)

            async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                offset = 0
                while offset < len(data):
                    chunk = data[offset : offset + 4096]
                    w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, offset, chunk))
                    await w.drain()
                    offset += len(chunk)
                w.write(encode_transfer_frame(TRANSFER_FLAG_EOF, offset, digest))
                await w.drain()

            await _with_loopback_stream(server_fn, client_fn)

            dest = downloads / "report-日本語.txt"
            assert dest.exists()
            assert dest.read_bytes() == data
            assert list(downloads.glob(".*.part")) == []

            completes = _find_messages(sent, "transfer_complete")
            assert len(completes) == 1
            assert completes[0]["payload"] == {
                "transfer_id": "tx-roundtrip-1",
                "status": "completed",
                "bytes_transferred": len(data),
                "sha256": digest.hex(),
                "saved_name": "report-日本語.txt",
                "error": "",
            }
            assert len(completed) == 1
            assert completed[0].state == "completed"
            assert completed[0].saved_path == str(dest)
            assert updates[-1].state == "completed"

    asyncio.run(run())


def test_zero_byte_file_incoming_and_outgoing() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            src = Path(tmp) / "empty.bin"
            src.write_bytes(b"")
            sent: list[dict] = []
            completed: list[TransferRecord] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
                on_completed=completed.append,
            )

            empty_digest = hashlib.sha256(b"").digest()

            # Incoming 0-byte file
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-empty-in",
                    "phone_to_desktop",
                    "file",
                    "empty_in.bin",
                    "application/octet-stream",
                    0,
                )
            )

            async def in_server(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-empty-in", r, w)

            async def in_client(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_EOF, 0, empty_digest))
                await w.drain()

            await _with_loopback_stream(in_server, in_client)
            assert (downloads / "empty_in.bin").read_bytes() == b""
            assert _find_messages(sent, "transfer_complete")[-1]["payload"]["status"] == "completed"
            assert _find_messages(sent, "transfer_complete")[-1]["payload"]["bytes_transferred"] == 0
            assert _find_messages(sent, "transfer_complete")[-1]["payload"]["sha256"] == empty_digest.hex()

            # Outgoing 0-byte file
            sent.clear()
            out_ids = await mgr.queue_outgoing_files([src])
            tid = out_ids[0]
            await asyncio.sleep(0.02)
            assert _find_messages(sent, "transfer_offer")[0]["payload"]["size_bytes"] == 0
            await mgr.handle_control_message(build_transfer_accept(tid, True, "ok"))

            received_frames: list[tuple[int, int, bytes]] = []

            async def out_server(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", tid, r, w)

            async def out_client(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                pkt = await asyncio.wait_for(read_transfer_frame(r), timeout=1.0)
                received_frames.append((pkt.flags, pkt.offset, pkt.data))

            await _with_loopback_stream(out_server, out_client)
            assert received_frames == [(TRANSFER_FLAG_EOF, 0, empty_digest)]
            rec = next(r for r in mgr.records() if r.transfer_id == tid)
            assert rec.state == "completed"
            assert rec.bytes_transferred == 0

    asyncio.run(run())


def test_sha256_mismatch_deletes_part_and_fails() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
            )

            data = b"authentic bytes"
            bad_digest = hashlib.sha256(b"tampered bytes").digest()
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-bad-sha",
                    "phone_to_desktop",
                    "file",
                    "secret.bin",
                    "application/octet-stream",
                    len(data),
                )
            )

            async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-bad-sha", r, w)

            async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, data))
                w.write(encode_transfer_frame(TRANSFER_FLAG_EOF, len(data), bad_digest))
                await w.drain()

            await _with_loopback_stream(server_fn, client_fn)

            assert not (downloads / "secret.bin").exists()
            assert list(downloads.glob("*.part")) == []
            assert list(downloads.glob(".*.part")) == []
            comp = _find_messages(sent, "transfer_complete")[-1]["payload"]
            assert comp["status"] == "failed"
            assert comp["saved_name"] == ""
            assert "sha" in comp["error"].lower() or "checksum" in comp["error"].lower()

    asyncio.run(run())


def test_non_contiguous_offset_and_abort_delete_part() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
            )

            # Case 1: non-contiguous offset
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-bad-offset",
                    "phone_to_desktop",
                    "file",
                    "gap.bin",
                    "application/octet-stream",
                    10,
                )
            )

            async def server_gap(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-bad-offset", r, w)

            async def client_gap(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, b"1234"))
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 6, b"5678"))
                await w.drain()

            await _with_loopback_stream(server_gap, client_gap)
            assert not (downloads / "gap.bin").exists()
            assert list(downloads.glob(".*.part")) == []
            assert _find_messages(sent, "transfer_complete")[-1]["payload"]["status"] == "failed"

            # Case 2: FLAG_ABORT mid-stream
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-abort",
                    "phone_to_desktop",
                    "file",
                    "aborted.bin",
                    "application/octet-stream",
                    100,
                )
            )

            async def server_abort(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-abort", r, w)

            async def client_abort(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, b"partial"))
                w.write(encode_transfer_frame(TRANSFER_FLAG_ABORT, 0, b""))
                await w.drain()

            await _with_loopback_stream(server_abort, client_abort)
            assert not (downloads / "aborted.bin").exists()
            assert list(downloads.glob(".*.part")) == []
            assert _find_messages(sent, "transfer_complete")[-1]["payload"]["status"] == "cancelled"

    asyncio.run(run())


def test_collision_deduplication_and_traversal_sanitization() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
            )

            async def send_one(tid: str, raw_name: str, payload: bytes) -> None:
                await mgr.handle_control_message(
                    build_transfer_offer(
                        tid,
                        "phone_to_desktop",
                        "file",
                        raw_name,
                        "text/plain",
                        len(payload),
                    )
                )

                async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                    await mgr.handle_transfer_socket("dev-1", tid, r, w)

                async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                    w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, payload))
                    w.write(
                        encode_transfer_frame(
                            TRANSFER_FLAG_EOF,
                            len(payload),
                            hashlib.sha256(payload).digest(),
                        )
                    )
                    await w.drain()

                await _with_loopback_stream(server_fn, client_fn)

            await send_one("tx-col-1", "../../etc/doc.txt", b"first")
            await send_one("tx-col-2", "..\\..\\doc.txt", b"second")

            assert (downloads / "doc.txt").read_bytes() == b"first"
            assert (downloads / "doc (1).txt").read_bytes() == b"second"
            assert not (Path(tmp) / "doc.txt").exists()
            completes = _find_messages(sent, "transfer_complete")
            assert completes[0]["payload"]["saved_name"] == "doc.txt"
            assert completes[1]["payload"]["saved_name"] == "doc (1).txt"

    asyncio.run(run())


def test_concurrency_limit_queues_ten_files() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = root / "Downloads"
            src_dir = root / "src"
            src_dir.mkdir()
            paths: list[Path] = []
            expected_by_name: dict[str, bytes] = {}
            for i in range(10):
                p = src_dir / f"file_{i:02d}.bin"
                content = f"payload-{i:02d}-".encode("ascii") * 1024
                p.write_bytes(content)
                paths.append(p)
                expected_by_name[p.name] = content

            active_server_sockets = 0
            max_active_server_sockets = 0
            offers_seen: list[str] = []
            received_by_name: dict[str, bytes] = {}
            socket_tasks: list[asyncio.Task[None]] = []
            all_done = asyncio.Event()
            four_started = asyncio.Event()
            release_gate = asyncio.Event()

            async def _fake_phone_transfer(tid: str, filename: str) -> None:
                nonlocal active_server_sockets, max_active_server_sockets
                buf = bytearray()

                async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                    nonlocal active_server_sockets, max_active_server_sockets
                    active_server_sockets += 1
                    max_active_server_sockets = max(
                        max_active_server_sockets, active_server_sockets
                    )
                    if active_server_sockets == 4:
                        four_started.set()
                    try:
                        await release_gate.wait()
                        await mgr.handle_transfer_socket("dev-1", tid, r, w)
                    finally:
                        active_server_sockets -= 1

                async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                    hasher = hashlib.sha256()
                    while True:
                        pkt = await asyncio.wait_for(read_transfer_frame(r), timeout=2.0)
                        if pkt.flags == TRANSFER_FLAG_DATA:
                            buf.extend(pkt.data)
                            hasher.update(pkt.data)
                        elif pkt.flags == TRANSFER_FLAG_EOF:
                            assert pkt.offset == len(buf)
                            assert pkt.data == hasher.digest()
                            break
                        else:
                            raise AssertionError(f"Unexpected abort for {tid}")

                await _with_loopback_stream(server_fn, client_fn)
                received_by_name[filename] = bytes(buf)
                if len(received_by_name) == len(paths):
                    all_done.set()

            async def send_control(msg: dict) -> None:
                if msg.get("type") == "transfer_offer":
                    payload = msg["payload"]
                    tid = payload["transfer_id"]
                    name = payload["filename"]
                    offers_seen.append(tid)
                    await mgr.handle_control_message(build_transfer_accept(tid, True, "ok"))
                    t = asyncio.create_task(_fake_phone_transfer(tid, name))
                    socket_tasks.append(t)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
                max_concurrent=4,
                chunk_bytes=4096,
            )

            ids = await mgr.queue_outgoing_files(paths)
            assert len(ids) == 10
            await asyncio.wait_for(four_started.wait(), timeout=2.0)
            await asyncio.sleep(0.05)
            # While the first 4 sockets are active, remaining 6 MUST stay queued.
            assert len(offers_seen) == 4
            assert max_active_server_sockets == 4

            release_gate.set()
            await asyncio.wait_for(all_done.wait(), timeout=10.0)
            await asyncio.gather(*socket_tasks)

            assert len(offers_seen) == 10
            assert max_active_server_sockets <= 4
            assert received_by_name == expected_by_name
            assert all(r.state == "completed" for r in mgr.records())

    asyncio.run(run())


def test_cancel_all_on_disconnect_cleans_part_files() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []
            first_chunk_written = asyncio.Event()

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
            )

            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-disc-1",
                    "phone_to_desktop",
                    "file",
                    "big.bin",
                    "application/octet-stream",
                    100_000,
                )
            )

            hold_client = asyncio.Event()

            async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-disc-1", r, w)

            async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, b"X" * 1024))
                await w.drain()
                for _ in range(50):
                    if any(rec.bytes_transferred >= 1024 for rec in mgr.records()):
                        break
                    await asyncio.sleep(0.01)
                first_chunk_written.set()
                await hold_client.wait()

            run_task = asyncio.create_task(_with_loopback_stream(server_fn, client_fn))
            await asyncio.wait_for(first_chunk_written.wait(), timeout=2.0)

            assert (downloads / ".tx-disc-1.part").exists()
            await mgr.cancel_all(reason="disconnected")
            hold_client.set()
            await asyncio.wait_for(run_task, timeout=2.0)

            assert not (downloads / ".tx-disc-1.part").exists()
            assert not (downloads / "big.bin").exists()
            rec = next(r for r in mgr.records() if r.transfer_id == "tx-disc-1")
            assert rec.state == "cancelled"
            assert rec.error == "disconnected"

    asyncio.run(run())


def test_pluggable_purpose_handler_invoked() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            photo_dir = Path(tmp) / "Photos"
            photo_dir.mkdir()
            sent: list[dict] = []
            events: list[tuple[str, str]] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
            )

            def prepare_photo(offer):
                part = photo_dir / f".{offer.photo_id}.part"
                events.append(("prepare", str(part)))
                return part, f"{offer.photo_id}.jpg"

            def commit_photo(offer, target_path: Path, sha256_hex: str) -> Path:
                dest = photo_dir / f"{offer.photo_id}.jpg"
                target_path.replace(dest)
                events.append(("commit", sha256_hex))
                return dest

            def cleanup_photo(offer, part_path: Path | None) -> None:
                events.append(("cleanup", str(part_path)))
                if part_path is not None:
                    part_path.unlink(missing_ok=True)

            mgr.register_purpose_handler(
                "photo",
                prepare_target=prepare_photo,
                on_committed=commit_photo,
                on_cleanup=cleanup_photo,
            )

            payload = b"\xff\xd8\xff\xe0fake-jpeg-data"
            digest = hashlib.sha256(payload).digest()
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-photo-1",
                    "phone_to_desktop",
                    "photo",
                    "IMG_001.jpg",
                    "image/jpeg",
                    len(payload),
                    photo_id="p-42",
                )
            )

            async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-photo-1", r, w)

            async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, payload))
                w.write(encode_transfer_frame(TRANSFER_FLAG_EOF, len(payload), digest))
                await w.drain()

            await _with_loopback_stream(server_fn, client_fn)

            assert not downloads.exists()
            assert (photo_dir / "p-42.jpg").read_bytes() == payload
            assert events == [
                ("prepare", str(photo_dir / ".p-42.part")),
                ("commit", digest.hex()),
            ]
            comp = _find_messages(sent, "transfer_complete")[-1]["payload"]
            assert comp["status"] == "completed"
            assert comp["saved_name"] == "p-42.jpg"

    asyncio.run(run())


def test_outgoing_bytes_and_remote_transfer_complete() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
                chunk_bytes=8,
            )

            payload = b"0123456789abcdefXYZ"
            tid = await mgr.queue_outgoing_bytes(
                payload,
                purpose="clipboard_image",
                filename="clip.png",
                mime_type="image/png",
                transfer_id="tx-clip-1",
            )
            assert tid == "tx-clip-1"
            await asyncio.sleep(0.02)

            offer = _find_messages(sent, "transfer_offer")[0]["payload"]
            assert offer["purpose"] == "clipboard_image"
            assert offer["size_bytes"] == len(payload)

            received = bytearray()

            async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", tid, r, w)

            async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                # Socket arrives before transfer_accept; server must wait cleanly.
                await asyncio.sleep(0.02)
                await mgr.handle_control_message(build_transfer_accept(tid, True, "ok"))
                hasher = hashlib.sha256()
                while True:
                    pkt = await asyncio.wait_for(read_transfer_frame(r), timeout=1.0)
                    if pkt.flags == TRANSFER_FLAG_DATA:
                        received.extend(pkt.data)
                        hasher.update(pkt.data)
                    elif pkt.flags == TRANSFER_FLAG_EOF:
                        assert pkt.data == hasher.digest()
                        break

            await _with_loopback_stream(server_fn, client_fn)
            assert bytes(received) == payload

            await mgr.handle_control_message(
                build_transfer_complete(
                    tid,
                    "completed",
                    len(payload),
                    sha256=hashlib.sha256(payload).hexdigest(),
                    saved_name="clip (1).png",
                    error="",
                )
            )
            rec = next(r for r in mgr.records() if r.transfer_id == tid)
            assert rec.state == "completed"
            assert rec.saved_path == "clip (1).png"

    asyncio.run(run())


def test_incoming_busy_rejection_and_clear_finished() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
                max_concurrent=1,
            )

            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-busy-1",
                    "phone_to_desktop",
                    "file",
                    "first.bin",
                    "application/octet-stream",
                    10,
                )
            )
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-busy-2",
                    "phone_to_desktop",
                    "file",
                    "second.bin",
                    "application/octet-stream",
                    10,
                )
            )

            accepts = _find_messages(sent, "transfer_accept")
            assert accepts[0]["payload"]["accepted"] is True
            assert accepts[1]["payload"] == {
                "transfer_id": "tx-busy-2",
                "accepted": False,
                "reason": "busy",
            }

            await mgr.cancel_transfer("tx-busy-1", reason="user_cancelled")
            assert len(mgr.records()) == 1
            assert mgr.records()[0].state == "cancelled"
            mgr.clear_finished()
            assert mgr.records() == []

    asyncio.run(run())


def test_remote_complete_ignored_for_incoming_transfer() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
                max_concurrent=1,
            )

            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-spoof-1",
                    "phone_to_desktop",
                    "file",
                    "real.bin",
                    "application/octet-stream",
                    5,
                )
            )

            # Peer sends a spoofed transfer_complete for an incoming phone_to_desktop transfer.
            handled = await mgr.handle_control_message(
                build_transfer_complete(
                    "tx-spoof-1",
                    "completed",
                    5,
                    sha256=hashlib.sha256(b"hello").hexdigest(),
                    saved_name="fake.bin",
                    error="",
                )
            )
            assert handled is True

            # Record must NOT be marked completed and the incoming slot must remain reserved.
            rec = next(r for r in mgr.records() if r.transfer_id == "tx-spoof-1")
            assert rec.state == "offering"
            assert rec.saved_path is None

            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-spoof-2",
                    "phone_to_desktop",
                    "file",
                    "second.bin",
                    "application/octet-stream",
                    5,
                )
            )
            accepts = _find_messages(sent, "transfer_accept")
            assert accepts[-1]["payload"] == {
                "transfer_id": "tx-spoof-2",
                "accepted": False,
                "reason": "busy",
            }

            # Actual transfer still succeeds normally.
            async def server_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-spoof-1", r, w)

            async def client_fn(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, b"hello"))
                w.write(
                    encode_transfer_frame(
                        TRANSFER_FLAG_EOF, 5, hashlib.sha256(b"hello").digest()
                    )
                )
                await w.drain()

            await _with_loopback_stream(server_fn, client_fn)
            assert (downloads / "real.bin").read_bytes() == b"hello"
            rec = next(r for r in mgr.records() if r.transfer_id == "tx-spoof-1")
            assert rec.state == "completed"

    asyncio.run(run())


def test_duplicate_transfer_socket_rejected_without_corrupting_active() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            sent: list[dict] = []
            first_started = asyncio.Event()
            release_first = asyncio.Event()
            dup_closed = asyncio.Event()

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
            )

            data = b"intact-payload"
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-dup-sock",
                    "phone_to_desktop",
                    "file",
                    "intact.bin",
                    "application/octet-stream",
                    len(data),
                )
            )

            async def server_first(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-dup-sock", r, w)

            async def client_first(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, data[:6]))
                await w.drain()
                for _ in range(50):
                    if any(rec.bytes_transferred >= 6 for rec in mgr.records()):
                        break
                    await asyncio.sleep(0.01)
                first_started.set()
                await release_first.wait()
                w.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 6, data[6:]))
                w.write(
                    encode_transfer_frame(
                        TRANSFER_FLAG_EOF, len(data), hashlib.sha256(data).digest()
                    )
                )
                await w.drain()

            async def server_dup(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await mgr.handle_transfer_socket("dev-1", "tx-dup-sock", r, w)
                dup_closed.set()

            async def client_dup(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                eof_bytes = await asyncio.wait_for(r.read(16), timeout=1.0)
                assert eof_bytes == b""

            first_task = asyncio.create_task(_with_loopback_stream(server_first, client_first))
            await asyncio.wait_for(first_started.wait(), timeout=2.0)

            await _with_loopback_stream(server_dup, client_dup)
            assert dup_closed.is_set()

            release_first.set()
            await asyncio.wait_for(first_task, timeout=2.0)

            assert (downloads / "intact.bin").read_bytes() == data
            rec = next(r for r in mgr.records() if r.transfer_id == "tx-dup-sock")
            assert rec.state == "completed"

    asyncio.run(run())


def test_async_prepare_target_reserves_id_and_concurrency_slot() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            custom_dir = Path(tmp) / "Custom"
            custom_dir.mkdir()
            sent: list[dict] = []
            prepare_entered = asyncio.Event()
            release_prepare = asyncio.Event()
            prepare_calls = 0

            async def send_control(msg: dict) -> None:
                sent.append(msg)

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
                max_concurrent=1,
            )

            async def slow_prepare(offer):
                nonlocal prepare_calls
                prepare_calls += 1
                prepare_entered.set()
                await release_prepare.wait()
                return custom_dir / f".{offer.transfer_id}.part", offer.filename

            def commit_fn(offer, target_path: Path, sha256_hex: str) -> Path:
                dest = custom_dir / offer.filename
                target_path.replace(dest)
                return dest

            def cleanup_fn(offer, part_path: Path | None) -> None:
                if part_path is not None:
                    part_path.unlink(missing_ok=True)

            mgr.register_purpose_handler(
                "photo",
                prepare_target=slow_prepare,
                on_committed=commit_fn,
                on_cleanup=cleanup_fn,
            )

            t1 = asyncio.create_task(
                mgr.handle_control_message(
                    build_transfer_offer(
                        "tx-toctou-1",
                        "phone_to_desktop",
                        "photo",
                        "a.jpg",
                        "image/jpeg",
                        4,
                        photo_id="p1",
                    )
                )
            )
            await asyncio.wait_for(prepare_entered.wait(), timeout=2.0)

            # Duplicate ID while prepare_target is still awaiting must be rejected.
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-toctou-1",
                    "phone_to_desktop",
                    "photo",
                    "a.jpg",
                    "image/jpeg",
                    4,
                    photo_id="p1",
                )
            )
            # Distinct ID while slot is reserved by pending prepare_target must get "busy".
            await mgr.handle_control_message(
                build_transfer_offer(
                    "tx-toctou-2",
                    "phone_to_desktop",
                    "photo",
                    "b.jpg",
                    "image/jpeg",
                    4,
                    photo_id="p2",
                )
            )

            release_prepare.set()
            await asyncio.wait_for(t1, timeout=2.0)

            assert prepare_calls == 1
            accepts_by_id = {
                m["payload"]["transfer_id"]: m["payload"]
                for m in _find_messages(sent, "transfer_accept")
            }
            # tx-toctou-1 got a rejection for the duplicate and then accepted for the original.
            t1_accepts = [
                m["payload"]
                for m in _find_messages(sent, "transfer_accept")
                if m["payload"]["transfer_id"] == "tx-toctou-1"
            ]
            assert [a["reason"] for a in t1_accepts] == ["rejected", "ok"]
            assert accepts_by_id["tx-toctou-2"] == {
                "transfer_id": "tx-toctou-2",
                "accepted": False,
                "reason": "busy",
            }

    asyncio.run(run())


def test_local_cancel_outgoing_sends_cancel_before_close_and_ignores_peer_eof_failure() -> None:
    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp) / "Downloads"
            order: list[str] = []

            async def send_control(msg: dict) -> None:
                if msg.get("type") == "transfer_cancel":
                    order.append("transfer_cancel")

            mgr = TransferManager(
                downloads_dir=downloads,
                send_control=send_control,
                on_update=lambda _r: None,
            )

            tid = await mgr.queue_outgoing_bytes(
                b"x" * 1024,
                purpose="file",
                filename="large.bin",
                mime_type="application/octet-stream",
                transfer_id="tx-cancel-race",
            )
            await asyncio.sleep(0.02)

            class _OrderWriter:
                def __init__(self) -> None:
                    self._closing = False

                def is_closing(self) -> bool:
                    return self._closing

                def write(self, _data: bytes) -> None:
                    pass

                async def drain(self) -> None:
                    return None

                def close(self) -> None:
                    if not self._closing:
                        self._closing = True
                        order.append("writer_close")

                async def wait_closed(self) -> None:
                    return None

            entry = mgr._entries[tid]
            entry.writer = _OrderWriter()  # type: ignore[assignment]

            await mgr.cancel_transfer(tid, "user_cancelled")
            assert order == ["transfer_cancel", "writer_close"]

            # Peer reports EOF failure after seeing socket close before transfer_cancel.
            await mgr.handle_control_message(
                build_transfer_complete(
                    tid,
                    "failed",
                    512,
                    "",
                    "",
                    "Unexpected EOF while reading transfer frame length",
                )
            )
            rec = next(r for r in mgr.records() if r.transfer_id == tid)
            assert rec.state == "cancelled"
            assert rec.error == "user_cancelled"

    asyncio.run(run())
