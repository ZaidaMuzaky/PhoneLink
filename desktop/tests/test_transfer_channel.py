"""Real loopback TLS 1.3 tests for ControlServer isolated transfer channel."""

from __future__ import annotations

import asyncio
import hashlib
import ssl
from pathlib import Path

import pytest

from phonelink.net.server import ControlServer
from phonelink.protocol.framing import ProtocolError, encode_frame, read_frame
from phonelink.protocol.media_framing import (
    MEDIA_FLAG_KEYFRAME,
    MediaPacket,
    encode_media_frame,
)
from phonelink.protocol.transfer_framing import (
    TRANSFER_FLAG_ABORT,
    TRANSFER_FLAG_DATA,
    TRANSFER_FLAG_EOF,
    encode_transfer_frame,
    read_transfer_frame,
)
from phonelink.security.identity import DeviceIdentity, TrustStore, load_or_create_identity
from phonelink.security.pairing import PairingSession


def _make_client_ssl_ctx(
    server_identity: DeviceIdentity,
    client_identity: DeviceIdentity,
    tmp_path: Path,
) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=server_identity.cert_pem.decode("utf-8"))
    cert_file = tmp_path / f"client_{client_identity.sha256_hex[:8]}.pem"
    key_file = tmp_path / f"client_{client_identity.sha256_hex[:8]}.key"
    cert_file.write_bytes(client_identity.cert_pem)
    key_file.write_bytes(client_identity.key_pem)
    ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    return ctx


def _envelope(
    msg_type: str,
    payload: dict,
    msg_id: str = "11111111-1111-4111-8111-111111111111",
) -> dict:
    return {
        "v": 1,
        "id": msg_id,
        "type": msg_type,
        "ts": 1733068800000,
        "payload": payload,
    }


async def _send_frame(writer: asyncio.StreamWriter, message: dict) -> None:
    writer.write(encode_frame(message))
    await writer.drain()


async def _open_channel(
    port: int,
    ctx: ssl.SSLContext,
    device_id: str,
    channel: str,
    session_id: str,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, dict]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=ctx)
    await _send_frame(
        writer,
        _envelope(
            "hello",
            {
                "channel": channel,
                "session_id": session_id,
                "device_id": device_id,
                "device_name": "Xiaomi 12",
                "app_version": "0.1.0",
                "capabilities": ["screen", "files"],
            },
        ),
    )
    server_hello = await asyncio.wait_for(read_frame(reader), timeout=1.0)
    assert server_hello["type"] == "hello"
    assert server_hello["payload"]["channel"] == channel
    assert server_hello["payload"]["session_id"] == session_id
    return reader, writer, server_hello


async def test_transfer_socket_does_not_affect_control_or_media(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    control_messages: list[dict] = []
    control_events: list[tuple[bool, str | None]] = []
    media_events: list[tuple[bool, str | None]] = []
    media_packets: list[tuple[str, MediaPacket]] = []
    transfer_calls: list[tuple[str, str, bytes]] = []
    transfer_done = asyncio.Event()
    media_got_packet = asyncio.Event()

    async def on_message(msg: dict) -> None:
        control_messages.append(msg)

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        control_events.append((connected, device_id))

    async def on_media_conn_change(connected: bool, device_id: str | None) -> None:
        media_events.append((connected, device_id))

    async def on_media_frame(device_id: str, packet: MediaPacket) -> None:
        media_packets.append((device_id, packet))
        media_got_packet.set()

    async def on_transfer_connected(
        device_id: str,
        transfer_id: str,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            pkt = await asyncio.wait_for(read_transfer_frame(reader), timeout=1.0)
            if pkt.flags == TRANSFER_FLAG_DATA:
                eof = await asyncio.wait_for(read_transfer_frame(reader), timeout=1.0)
                assert eof.flags == TRANSFER_FLAG_EOF
                assert eof.data == hashlib.sha256(pkt.data).digest()
                transfer_calls.append((device_id, transfer_id, pkt.data))
            else:
                assert pkt.flags == TRANSFER_FLAG_ABORT
                transfer_calls.append((device_id, transfer_id, b""))
        finally:
            if len(transfer_calls) >= 2:
                transfer_done.set()

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        on_media_frame=on_media_frame,
        on_media_connection_change=on_media_conn_change,
        on_transfer_connected=on_transfer_connected,
        ping_interval=0.1,
        idle_timeout=2.0,
        media_idle_timeout=2.0,
        transfer_idle_timeout=2.0,
        handshake_timeout=1.0,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)

        cr, cw, ctrl_hello = await _open_channel(
            port, mtls_ctx, phone_id.sha256_hex, "control", "ctrl-1"
        )
        assert "files" in ctrl_hello["payload"]["capabilities"]
        assert control_events == [(True, phone_id.sha256_hex)]

        mr, mw, _ = await _open_channel(port, mtls_ctx, phone_id.sha256_hex, "media", "med-1")
        assert media_events == [(True, phone_id.sha256_hex)]

        # Open two concurrent transfer sockets; one completes, one aborts.
        tr1, tw1, t_hello1 = await _open_channel(
            port, mtls_ctx, phone_id.sha256_hex, "transfer", "tx-ok-1"
        )
        tr2, tw2, _ = await _open_channel(
            port, mtls_ctx, phone_id.sha256_hex, "transfer", "tx-abort-2"
        )
        assert "files" in t_hello1["payload"]["capabilities"]

        sample = b"hello transfer channel"
        tw1.write(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, sample))
        tw1.write(encode_transfer_frame(TRANSFER_FLAG_EOF, len(sample), hashlib.sha256(sample).digest()))
        tw2.write(encode_transfer_frame(TRANSFER_FLAG_ABORT, 0, b""))
        await asyncio.gather(tw1.drain(), tw2.drain())

        await asyncio.wait_for(transfer_done.wait(), timeout=1.0)
        assert sorted(transfer_calls) == sorted(
            [
                (phone_id.sha256_hex, "tx-ok-1", sample),
                (phone_id.sha256_hex, "tx-abort-2", b""),
            ]
        )

        # Wait for transfer socket close callbacks to finish settling.
        await asyncio.sleep(0.05)

        # Neither control nor media received disconnect events or transfer hello messages.
        assert (False, phone_id.sha256_hex) not in control_events
        assert (False, phone_id.sha256_hex) not in media_events
        assert all(m["payload"].get("channel") != "transfer" for m in control_messages)

        # Media and control still function cleanly.
        idr = b"\x00\x00\x00\x01\x65\x88\x84\x00"
        mw.write(encode_media_frame(MEDIA_FLAG_KEYFRAME, 5000, idr))
        await mw.drain()
        await asyncio.wait_for(media_got_packet.wait(), timeout=1.0)
        assert media_packets[0][1].data == idr

        await server.send(_envelope("device_status", {"battery": 88}))
        received = await asyncio.wait_for(read_frame(cr), timeout=1.0)
        while received["type"] == "ping":
            received = await asyncio.wait_for(read_frame(cr), timeout=1.0)
        assert received["type"] == "device_status"
        assert received["payload"] == {"battery": 88}

        for w in (tw1, tw2, mw, cw):
            w.close()
        await asyncio.gather(
            tw1.wait_closed(),
            tw2.wait_closed(),
            mw.wait_closed(),
            cw.wait_closed(),
            return_exceptions=True,
        )
    finally:
        await server.stop()


@pytest.mark.parametrize(
    "bad_session_id",
    ["", "../escape", "bad id", "tx/sub", "a" * 129, "tx$1"],
)
async def test_transfer_channel_rejects_invalid_session_id(tmp_path: Path, bad_session_id: str):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    callback_called = False
    control_events: list[tuple[bool, str | None]] = []

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        control_events.append((connected, device_id))

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    async def on_transfer_connected(
        device_id: str,
        transfer_id: str,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        nonlocal callback_called
        callback_called = True

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        on_transfer_connected=on_transfer_connected,
        handshake_timeout=1.0,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=mtls_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "hello",
                    {
                        "channel": "transfer",
                        "session_id": bad_session_id,
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "app_version": "0.1.0",
                        "capabilities": ["files"],
                    },
                ),
            )
            with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                await asyncio.wait_for(read_frame(reader), timeout=0.5)
            await asyncio.sleep(0.05)
            assert not callback_called
            assert control_events == []
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.stop()


async def test_transfer_channel_does_not_receive_server_pings(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    transfer_ready = asyncio.Event()
    transfer_cancelled = asyncio.Event()

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        pass

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    async def on_transfer_connected(
        device_id: str,
        transfer_id: str,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        transfer_ready.set()
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            transfer_cancelled.set()
            raise

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        on_transfer_connected=on_transfer_connected,
        ping_interval=0.05,
        handshake_timeout=1.0,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)
        tr, tw, _ = await _open_channel(
            port, mtls_ctx, phone_id.sha256_hex, "transfer", "tx-no-ping"
        )
        try:
            await asyncio.wait_for(transfer_ready.wait(), timeout=1.0)
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(read_frame(tr), timeout=0.15)
            await server.reset_connections()
            await asyncio.wait_for(transfer_cancelled.wait(), timeout=1.0)
        finally:
            tw.close()
            await tw.wait_closed()
    finally:
        await server.stop()
