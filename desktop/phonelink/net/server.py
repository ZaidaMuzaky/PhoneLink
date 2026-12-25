"""Framed TLS 1.3 control server with pairing, mTLS pinning, heartbeat, and newest-wins lifecycle."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import socket
import ssl
import tempfile
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from phonelink.protocol.framing import ProtocolError, encode_frame, make_message, read_frame
from phonelink.protocol.media_framing import MediaPacket, read_media_frame
from phonelink.security.identity import DeviceIdentity, TrustStore
from phonelink.security.pairing import PairingSession, PairingState
from phonelink.transfer.naming import is_valid_transfer_id

APP_VERSION = "0.1.0"
DEFAULT_CAPABILITIES = [
    "notifications",
    "device_status",
    "quick_toggles",
    "media",
    "screen",
    "files",
    "clipboard",
    "photos",
    "sms",
    "calls",
]


@dataclass
class _ClientConnection:
    device_id: str
    channel: str
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send_message(self, message: dict) -> None:
        frame = encode_frame(message)
        async with self.write_lock:
            self.writer.write(frame)
            await self.writer.drain()

    def close(self) -> None:
        if not self.writer.is_closing():
            self.writer.close()


class ControlServer:
    """Asyncio TLS 1.3 server handling both single-use pairing and authenticated mTLS channels."""

    def __init__(
        self,
        identity: DeviceIdentity,
        trust_store: TrustStore,
        pairing: PairingSession,
        on_message: Callable[[dict], Awaitable[None]],
        on_connection_change: Callable[[bool, str | None], Awaitable[None]],
        on_manual_confirm_request: Callable[[str, str, str], Awaitable[bool]],
        on_pairing_complete: Callable[[], Awaitable[None]] | None = None,
        ping_interval: float = 30.0,
        idle_timeout: float = 90.0,
        handshake_timeout: float = 10.0,
        pair_fail_backoff: float = 0.5,
        host_name: str | None = None,
        on_media_frame: Callable[[str, MediaPacket], Awaitable[None]] | None = None,
        on_media_connection_change: Callable[[bool, str | None], Awaitable[None]] | None = None,
        media_idle_timeout: float = 30.0,
        on_transfer_connected: (
            Callable[[str, str, asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]] | None
        ) = None,
        transfer_idle_timeout: float = 60.0,
    ) -> None:
        self._identity = identity
        self._trust_store = trust_store
        self._pairing = pairing
        self._on_message = on_message
        self._on_connection_change = on_connection_change
        self._on_manual_confirm_request = on_manual_confirm_request
        self._on_pairing_complete = on_pairing_complete
        self._ping_interval = ping_interval
        self._idle_timeout = idle_timeout
        self._handshake_timeout = handshake_timeout
        self._pair_fail_backoff = pair_fail_backoff
        self._host_name = host_name or socket.gethostname()
        self._on_media_frame = on_media_frame
        self._on_media_connection_change = on_media_connection_change
        self._media_idle_timeout = media_idle_timeout
        self._on_transfer_connected = on_transfer_connected
        # Stored/exposed for callers; per-frame idle timeouts are enforced inside
        # on_transfer_connected so long-running active transfers are not killed by
        # a whole-callback timeout.
        self._transfer_idle_timeout = transfer_idle_timeout

        self._ssl_ctx: ssl.SSLContext | None = None
        self._server: asyncio.AbstractServer | None = None
        self._active: dict[tuple[str, str], _ClientConnection] = {}
        self._client_tasks: set[asyncio.Task[None]] = set()
        self._transfer_tasks: set[asyncio.Task[None]] = set()
        self._transfer_writers: set[asyncio.StreamWriter] = set()

    def _build_ssl_context(self) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.verify_mode = ssl.CERT_OPTIONAL
        # Match pinned self-signed leaf certs directly even when multiple Android devices
        # share the same Subject CN without SKI/AKI extensions (OpenSSL 4.x strict lookup).
        ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN

        with tempfile.TemporaryDirectory(prefix="phonelink-tls-") as tmpdir:
            tmp_path = Path(tmpdir)
            cert_file = tmp_path / "cert.pem"
            key_file = tmp_path / "key.pem"
            cert_file.write_bytes(self._identity.cert_pem)
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(self._identity.key_pem)
            ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))

        pinned_pems = self._trust_store.all_pinned_pems()
        if pinned_pems.strip():
            ctx.load_verify_locations(cadata=pinned_pems)
        return ctx

    def _pin_live_cert(self, cert_pem_str: str) -> None:
        if self._ssl_ctx is not None and cert_pem_str.strip():
            self._ssl_ctx.load_verify_locations(cadata=cert_pem_str)

    async def start(self, host: str = "0.0.0.0", port: int = 54870) -> int:
        """Start listening on `(host, port)` with TLS 1.3 and return the actual bound port."""
        self._ssl_ctx = self._build_ssl_context()
        self._server = await asyncio.start_server(
            self._on_client_connected,
            host=host,
            port=port,
            ssl=self._ssl_ctx,
        )
        sockets = self._server.sockets
        if not sockets:
            raise RuntimeError("ControlServer failed to bind a listening socket")
        return int(sockets[0].getsockname()[1])

    def _on_client_connected(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._client_tasks.add(task)
        task.add_done_callback(self._client_tasks.discard)

    async def _close_writer(self, writer: asyncio.StreamWriter) -> None:
        if not writer.is_closing():
            writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        ssl_obj = writer.get_extra_info("ssl_object")
        peer_der = ssl_obj.getpeercert(binary_form=True) if ssl_obj is not None else None

        if peer_der is None:
            await self._handle_pairing_socket(reader, writer)
            return

        peer_fp = hashlib.sha256(peer_der).hexdigest().lower()
        if not self._trust_store.is_trusted(peer_fp):
            await self._close_writer(writer)
            return

        await self._handle_mtls_socket(peer_fp, reader, writer)

    async def _send_pair_result(
        self,
        writer: asyncio.StreamWriter,
        *,
        accepted: bool,
        reason: str,
    ) -> None:
        msg = make_message(
            "pair_result",
            {
                "accepted": accepted,
                "reason": reason,
                "host_name": self._host_name,
            },
        )
        writer.write(encode_frame(msg))
        await writer.drain()

    async def _handle_pairing_socket(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        conn_id: str | None = None
        try:
            if self._pairing.state not in (PairingState.ACTIVE, PairingState.PENDING_CONFIRM):
                return

            try:
                frame = await asyncio.wait_for(read_frame(reader), timeout=self._handshake_timeout)
            except (asyncio.TimeoutError, ProtocolError, ConnectionError, OSError):
                return

            if frame["type"] != "pair_request":
                return

            payload = frame["payload"]
            mode = payload.get("mode")
            credential = payload.get("credential")
            device_id = payload.get("device_id")
            device_name = payload.get("device_name") or "Android Device"
            client_cert_pem_str = payload.get("client_cert_pem")
            client_cert_pem = (
                client_cert_pem_str.encode("utf-8")
                if isinstance(client_cert_pem_str, str)
                else b""
            )
            conn_id = str(uuid.uuid4())

            if mode == "qr":
                ok, reason = self._pairing.begin_qr_pairing(
                    conn_id,
                    credential if isinstance(credential, str) else "",
                    client_cert_pem,
                )
                if not ok:
                    await asyncio.sleep(self._pair_fail_backoff)
                    await self._send_pair_result(writer, accepted=False, reason=reason)
                    return

                completed = self._pairing.complete_pairing(
                    self._trust_store,
                    conn_id,
                    device_id if isinstance(device_id, str) else "",
                    str(device_name),
                    desktop_confirmed=True,
                )
                if not completed:
                    if self._pairing.pending_conn_id == conn_id:
                        self._pairing.cancel()
                    await asyncio.sleep(self._pair_fail_backoff)
                    await self._send_pair_result(writer, accepted=False, reason="invalid_device_id")
                    return

                self._pin_live_cert(client_cert_pem_str)
                if self._on_pairing_complete is not None:
                    with contextlib.suppress(Exception):
                        await self._on_pairing_complete()
                await self._send_pair_result(writer, accepted=True, reason="paired")
                return

            if mode == "manual":
                ok, sas_code = self._pairing.begin_manual_pairing(
                    conn_id,
                    credential if isinstance(credential, str) else "",
                    client_cert_pem,
                )
                if not ok or sas_code is None:
                    await asyncio.sleep(self._pair_fail_backoff)
                    await self._send_pair_result(writer, accepted=False, reason="rejected")
                    return

                pending_fp = self._pairing.pending_client_fp
                if not isinstance(device_id, str) or pending_fp is None or device_id.lower() != pending_fp:
                    if self._pairing.pending_conn_id == conn_id:
                        self._pairing.cancel()
                    await asyncio.sleep(self._pair_fail_backoff)
                    await self._send_pair_result(writer, accepted=False, reason="invalid_device_id")
                    return

                confirm_frame = make_message(
                    "pair_confirm",
                    {
                        "verification_code": sas_code,
                        "device_name": self._host_name,
                    },
                )
                writer.write(encode_frame(confirm_frame))
                await writer.drain()

                try:
                    approved = await self._on_manual_confirm_request(
                        pending_fp,
                        str(device_name),
                        sas_code,
                    )
                except Exception:
                    approved = False

                if not approved:
                    if self._pairing.pending_conn_id == conn_id:
                        self._pairing.cancel()
                    await self._send_pair_result(writer, accepted=False, reason="declined")
                    return

                completed = self._pairing.complete_pairing(
                    self._trust_store,
                    conn_id,
                    pending_fp,
                    str(device_name),
                    desktop_confirmed=True,
                )
                if not completed:
                    if self._pairing.pending_conn_id == conn_id:
                        self._pairing.cancel()
                    await asyncio.sleep(self._pair_fail_backoff)
                    await self._send_pair_result(writer, accepted=False, reason="expired_or_invalid")
                    return

                self._pin_live_cert(client_cert_pem_str)
                if self._on_pairing_complete is not None:
                    with contextlib.suppress(Exception):
                        await self._on_pairing_complete()
                await self._send_pair_result(writer, accepted=True, reason="paired")
                return

            await asyncio.sleep(self._pair_fail_backoff)
            await self._send_pair_result(writer, accepted=False, reason="invalid_mode")
        except (ConnectionError, OSError, ssl.SSLError, ProtocolError):
            pass
        finally:
            if (
                conn_id is not None
                and self._pairing.state == PairingState.PENDING_CONFIRM
                and self._pairing.pending_conn_id == conn_id
            ):
                self._pairing.cancel()
            # Pairing socket MUST ALWAYS be closed immediately after pair_result or failure.
            await self._close_writer(writer)

    async def _ping_loop(self, conn: _ClientConnection) -> None:
        try:
            while True:
                await asyncio.sleep(self._ping_interval)
                await conn.send_message(make_message("ping", {}))
        except (asyncio.CancelledError, ConnectionError, OSError, ssl.SSLError, ProtocolError):
            pass

    async def _handle_mtls_socket(
        self,
        peer_fp: str,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        conn: _ClientConnection | None = None
        key: tuple[str, str] | None = None
        channel: str | None = None
        ping_task: asyncio.Task[None] | None = None

        try:
            hello = await asyncio.wait_for(read_frame(reader), timeout=self._handshake_timeout)
            if hello["type"] != "hello":
                return

            payload = hello["payload"]
            channel = payload.get("channel")
            if channel not in ("control", "media", "transfer"):
                return

            claimed_id = payload.get("device_id")
            if isinstance(claimed_id, str) and claimed_id.lower() != peer_fp:
                return

            if channel == "transfer":
                session_id = payload.get("session_id")
                if not isinstance(session_id, str) or not is_valid_transfer_id(session_id):
                    return

                server_hello = make_message(
                    "hello",
                    {
                        "channel": "transfer",
                        "session_id": session_id,
                        "device_id": self._identity.sha256_hex,
                        "device_name": self._host_name,
                        "app_version": APP_VERSION,
                        "capabilities": list(DEFAULT_CAPABILITIES),
                    },
                )
                writer.write(encode_frame(server_hello))
                await writer.drain()

                if self._on_transfer_connected is None:
                    return

                current_task = asyncio.current_task()
                if current_task is not None:
                    self._transfer_tasks.add(current_task)
                self._transfer_writers.add(writer)
                try:
                    await self._on_transfer_connected(peer_fp, session_id, reader, writer)
                finally:
                    if current_task is not None:
                        self._transfer_tasks.discard(current_task)
                    self._transfer_writers.discard(writer)
                return

            conn = _ClientConnection(
                device_id=peer_fp,
                channel=channel,
                reader=reader,
                writer=writer,
            )
            key = (peer_fp, channel)

            old_conn = self._active.get(key)
            self._active[key] = conn
            if old_conn is not None and old_conn is not conn:
                old_conn.close()

            server_hello = make_message(
                "hello",
                {
                    "channel": channel,
                    "session_id": str(payload.get("session_id") or uuid.uuid4()),
                    "device_id": self._identity.sha256_hex,
                    "device_name": self._host_name,
                    "app_version": APP_VERSION,
                    "capabilities": list(DEFAULT_CAPABILITIES),
                },
            )
            await conn.send_message(server_hello)

            if channel == "media":
                if self._on_media_connection_change is not None:
                    await self._on_media_connection_change(True, peer_fp)

                while True:
                    packet = await asyncio.wait_for(
                        read_media_frame(reader),
                        timeout=self._media_idle_timeout,
                    )
                    if self._on_media_frame is not None:
                        await self._on_media_frame(peer_fp, packet)
            else:
                await self._on_connection_change(True, peer_fp)
                await self._on_message(hello)

                ping_task = asyncio.create_task(self._ping_loop(conn))

                while True:
                    msg = await asyncio.wait_for(read_frame(reader), timeout=self._idle_timeout)
                    msg_type = msg["type"]
                    if msg_type == "ping":
                        await conn.send_message(make_message("pong", {}))
                    elif msg_type == "pong":
                        continue
                    else:
                        await self._on_message(msg)
        except (asyncio.TimeoutError, ProtocolError, ConnectionError, OSError, ssl.SSLError, asyncio.CancelledError):
            pass
        finally:
            if ping_task is not None:
                ping_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await ping_task

            await self._close_writer(writer)

            if key is not None and conn is not None and self._active.get(key) is conn:
                del self._active[key]
                if channel == "media":
                    if self._on_media_connection_change is not None:
                        with contextlib.suppress(Exception):
                            await self._on_media_connection_change(False, peer_fp)
                else:
                    with contextlib.suppress(Exception):
                        await self._on_connection_change(False, peer_fp)

    async def send(
        self,
        message: dict,
        *,
        channel: str = "control",
        device_id: str | None = None,
    ) -> None:
        """Send a framed control message to the active connection(s) on `channel`."""
        targets = [
            conn
            for (dev_id, ch), conn in list(self._active.items())
            if ch == channel and (device_id is None or dev_id == device_id.lower())
        ]
        if not targets:
            raise ConnectionError("No active connection")
        for conn in targets:
            await conn.send_message(message)

    def close_media_connections(self) -> None:
        """Close active media-channel connections without touching control connections."""
        for (_dev_id, ch), conn in list(self._active.items()):
            if ch == "media":
                conn.close()

    async def reset_connections(self) -> None:
        """Close all active client connections (e.g. on system suspend/wake)."""
        conns = list(self._active.values())
        for conn in conns:
            conn.close()
        for writer in list(self._transfer_writers):
            if not writer.is_closing():
                writer.close()
        tasks = list(self._client_tasks | self._transfer_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def stop(self) -> None:
        """Stop accepting new connections and close all active sockets."""
        if self._server is not None:
            self._server.close()
            if hasattr(self._server, "close_clients"):
                self._server.close_clients()
        await self.reset_connections()
        if self._server is not None:
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
            self._server = None
