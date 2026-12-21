"""Real loopback TLS 1.3 tests for ControlServer binary media channel isolation."""

from __future__ import annotations

import asyncio
import ssl
from pathlib import Path

import pytest

from phonelink.net.server import ControlServer
from phonelink.protocol.framing import ProtocolError, encode_frame, read_frame
from phonelink.protocol.media_framing import (
    MEDIA_FLAG_CONFIG,
    MEDIA_FLAG_KEYFRAME,
    MediaPacket,
    encode_media_frame,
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


def _envelope(msg_type: str, payload: dict, msg_id: str = "11111111-1111-4111-8111-111111111111") -> dict:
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
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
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
                "capabilities": ["screen"],
            },
        ),
    )
    server_hello = await asyncio.wait_for(read_frame(reader), timeout=1.0)
    assert server_hello["type"] == "hello"
    assert server_hello["payload"]["channel"] == channel
    return reader, writer


async def test_media_channel_delivers_frames_and_isolates_control_lifecycle(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    control_messages: list[dict] = []
    control_events: list[tuple[bool, str | None]] = []
    media_events: list[tuple[bool, str | None]] = []
    media_packets: list[tuple[str, MediaPacket]] = []
    got_two_packets = asyncio.Event()

    async def on_message(msg: dict) -> None:
        control_messages.append(msg)

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        control_events.append((connected, device_id))

    async def on_media_conn_change(connected: bool, device_id: str | None) -> None:
        media_events.append((connected, device_id))

    async def on_media_frame(device_id: str, packet: MediaPacket) -> None:
        media_packets.append((device_id, packet))
        if len(media_packets) >= 2:
            got_two_packets.set()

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
        ping_interval=0.1,
        idle_timeout=2.0,
        media_idle_timeout=2.0,
        handshake_timeout=1.0,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)

        # Open control connection first
        cr, cw = await _open_channel(port, mtls_ctx, phone_id.sha256_hex, "control", "ctrl-1")
        assert control_events == [(True, phone_id.sha256_hex)]

        # Open media connection; must NOT trigger control on_connection_change or on_message
        mr1, mw1 = await _open_channel(port, mtls_ctx, phone_id.sha256_hex, "media", "med-1")
        assert media_events == [(True, phone_id.sha256_hex)]
        assert control_events == [(True, phone_id.sha256_hex)]
        assert all(m["payload"].get("channel") != "media" for m in control_messages)

        # Send config + keyframe binary frames over media channel
        cfg_bytes = b"\x00\x00\x00\x01\x67\x42\x00\x1f"
        idr_bytes = b"\x00\x00\x00\x01\x65\x88\x84\x00"
        mw1.write(encode_media_frame(MEDIA_FLAG_CONFIG, 1000, cfg_bytes))
        mw1.write(encode_media_frame(MEDIA_FLAG_KEYFRAME, 2000, idr_bytes))
        await mw1.drain()

        await asyncio.wait_for(got_two_packets.wait(), timeout=1.0)
        assert media_packets == [
            (phone_id.sha256_hex, MediaPacket(flags=MEDIA_FLAG_CONFIG, pts_us=1000, data=cfg_bytes)),
            (phone_id.sha256_hex, MediaPacket(flags=MEDIA_FLAG_KEYFRAME, pts_us=2000, data=idr_bytes)),
        ]

        # Open a second media connection (supersedes mr1/mw1) without clobbering media or control
        mr2, mw2 = await _open_channel(port, mtls_ctx, phone_id.sha256_hex, "media", "med-2")
        with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
            await asyncio.wait_for(read_frame(mr1), timeout=0.5)
        await asyncio.sleep(0.05)

        assert (False, phone_id.sha256_hex) not in media_events
        assert (False, phone_id.sha256_hex) not in control_events

        # Closing media connections must leave control alive
        server.close_media_connections()
        with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
            await asyncio.wait_for(read_frame(mr2), timeout=0.5)
        await asyncio.sleep(0.05)

        assert (False, phone_id.sha256_hex) in media_events
        assert (False, phone_id.sha256_hex) not in control_events

        # Control channel still sends and receives cleanly
        await server.send(_envelope("device_status", {"battery": 77}))
        received = await asyncio.wait_for(read_frame(cr), timeout=1.0)
        while received["type"] == "ping":
            received = await asyncio.wait_for(read_frame(cr), timeout=1.0)
        assert received["type"] == "device_status"
        assert received["payload"] == {"battery": 77}

        for w in (mw1, mw2, cw):
            w.close()
        await asyncio.gather(mw1.wait_closed(), mw2.wait_closed(), cw.wait_closed(), return_exceptions=True)
    finally:
        await server.stop()


async def test_media_channel_does_not_receive_server_pings(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    control_events: list[tuple[bool, str | None]] = []
    media_disconnected = asyncio.Event()

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        control_events.append((connected, device_id))

    async def on_media_conn_change(connected: bool, device_id: str | None) -> None:
        if not connected and device_id == phone_id.sha256_hex:
            media_disconnected.set()

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        on_media_connection_change=on_media_conn_change,
        ping_interval=0.05,
        idle_timeout=1.0,
        media_idle_timeout=0.3,
        handshake_timeout=1.0,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)
        mr, mw = await _open_channel(port, mtls_ctx, phone_id.sha256_hex, "media", "med-no-ping")
        try:
            # Server must NOT send JSON ping frames on the binary media socket
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(read_frame(mr), timeout=0.15)
            # Media idle timeout must disconnect the media socket without touching control callbacks
            await asyncio.wait_for(media_disconnected.wait(), timeout=1.0)
            assert control_events == []
        finally:
            mw.close()
            await mw.wait_closed()
    finally:
        await server.stop()
