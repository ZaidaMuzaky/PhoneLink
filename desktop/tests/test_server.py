import asyncio
import json
import ssl
from pathlib import Path

import pytest

from phonelink.net.avahi import AVAHI_ENTRY_GROUP_COLLISION, AVAHI_PROTO_INET, AvahiPublisher
from phonelink.net.server import ControlServer
from phonelink.net.sleep_monitor import SleepMonitor
from phonelink.protocol.framing import ProtocolError, encode_frame, read_frame
from phonelink.security.identity import DeviceIdentity, TrustStore, load_or_create_identity
from phonelink.security.pairing import PairingSession, PairingState, derive_verification_code


def _make_client_ssl_ctx(
    server_identity: DeviceIdentity,
    client_identity: DeviceIdentity | None = None,
    tmp_path: Path | None = None,
) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=server_identity.cert_pem.decode("utf-8"))
    if client_identity is not None:
        assert tmp_path is not None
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


async def test_server_rejects_unpinned_client_cert_and_certless_when_not_pairing(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    pairing = PairingSession()

    messages: list[dict] = []
    conn_events: list[tuple[bool, str | None]] = []

    async def on_message(msg: dict) -> None:
        messages.append(msg)

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        conn_events.append((connected, device_id))

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=0.1,
        idle_timeout=0.3,
        handshake_timeout=1.0,
        pair_fail_backoff=0.01,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        # 1. Unpinned client certificate must be rejected
        unpinned_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)
        rejected = False
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=unpinned_ctx)
            try:
                await _send_frame(
                    writer,
                    _envelope(
                        "hello",
                        {
                            "channel": "control",
                            "session_id": "s1",
                            "device_id": phone_id.sha256_hex,
                            "device_name": "Xiaomi 12",
                            "app_version": "0.1.0",
                            "capabilities": [],
                        },
                    ),
                )
                with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                    await asyncio.wait_for(read_frame(reader), timeout=0.5)
                rejected = True
            finally:
                writer.close()
                await writer.wait_closed()
        except (ssl.SSLError, ConnectionError, OSError):
            rejected = True
        assert rejected

        # 2. Cert-less socket when pairing is IDLE must be closed immediately
        certless_ctx = _make_client_ssl_ctx(desktop_id, None)
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                await asyncio.wait_for(read_frame(reader), timeout=0.5)
        finally:
            writer.close()
            await writer.wait_closed()

        assert messages == []
        assert conn_events == []
    finally:
        await server.stop()


async def test_server_qr_pairing_pins_live_context_closes_pairing_socket_and_reconnects_mtls(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    pairing = PairingSession()

    messages: list[dict] = []
    conn_events: list[tuple[bool, str | None]] = []

    async def on_message(msg: dict) -> None:
        messages.append(msg)

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        conn_events.append((connected, device_id))

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=0.1,
        idle_timeout=0.3,
        handshake_timeout=1.0,
        pair_fail_backoff=0.01,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        bundle = pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        token = json.loads(bundle.qr_json)["token"]

        # Cert-less pairing socket
        certless_ctx = _make_client_ssl_ctx(desktop_id, None)
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "qr",
                        "credential": token,
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "client_cert_pem": phone_id.cert_pem.decode("utf-8"),
                    },
                ),
            )
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["type"] == "pair_result"
            assert result["payload"]["accepted"] is True
            assert result["payload"]["reason"] == "paired"

            # Server MUST close the pairing socket immediately after sending pair_result
            with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                await asyncio.wait_for(read_frame(reader), timeout=0.5)
        finally:
            writer.close()
            await writer.wait_closed()

        assert trust.is_trusted(phone_id.sha256_hex)

        # Immediately reconnect using mTLS on the SAME live server without restart
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=mtls_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "hello",
                    {
                        "channel": "control",
                        "session_id": "sess-qr-1",
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "app_version": "0.1.0",
                        "capabilities": ["notifications"],
                    },
                ),
            )
            server_hello = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert server_hello["type"] == "hello"
            assert server_hello["payload"]["device_id"] == desktop_id.sha256_hex

            # Send a control frame and verify server receives it
            await _send_frame(writer, _envelope("device_status", {"battery": 88}))
            await asyncio.sleep(0.05)
            assert any(m["type"] == "device_status" and m["payload"]["battery"] == 88 for m in messages)
            assert (True, phone_id.sha256_hex) in conn_events
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.stop()


async def test_server_manual_pairing_waits_for_desktop_confirm(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    pairing = PairingSession()

    confirm_called = asyncio.Event()
    allow_confirm = asyncio.Event()
    seen_confirm_args: list[tuple[str, str, str]] = []

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        pass

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        seen_confirm_args.append((device_id, device_name, code))
        confirm_called.set()
        await allow_confirm.wait()
        return True

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=0.1,
        idle_timeout=0.3,
        handshake_timeout=1.0,
        pair_fail_backoff=0.01,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        bundle = pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        expected_sas = derive_verification_code(desktop_id.sha256_hex, phone_id.sha256_hex)

        certless_ctx = _make_client_ssl_ctx(desktop_id, None)
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "manual",
                        "credential": bundle.manual_code,
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "client_cert_pem": phone_id.cert_pem.decode("utf-8"),
                    },
                ),
            )
            confirm_msg = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert confirm_msg["type"] == "pair_confirm"
            assert confirm_msg["payload"]["verification_code"] == expected_sas

            await asyncio.wait_for(confirm_called.wait(), timeout=1.0)
            assert seen_confirm_args == [(phone_id.sha256_hex, "Xiaomi 12", expected_sas)]
            # Must NOT be pinned before desktop confirms
            assert not trust.is_trusted(phone_id.sha256_hex)

            # Now user clicks Confirm on desktop
            allow_confirm.set()
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["type"] == "pair_result"
            assert result["payload"]["accepted"] is True
            assert trust.is_trusted(phone_id.sha256_hex)
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.stop()


async def test_server_idle_timeout_disconnects_dead_client(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    disconnected = asyncio.Event()

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        if not connected and device_id == phone_id.sha256_hex:
            disconnected.set()

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=0.1,
        idle_timeout=0.3,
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
                        "channel": "control",
                        "session_id": "sess-idle",
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "app_version": "0.1.0",
                        "capabilities": [],
                    },
                ),
            )
            server_hello = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert server_hello["type"] == "hello"

            # Server sends ping at 0.1s; client ignores it and sends nothing
            ping = await asyncio.wait_for(read_frame(reader), timeout=0.25)
            assert ping["type"] == "ping"

            # Idle timeout (0.3s) disconnects dead client
            await asyncio.wait_for(disconnected.wait(), timeout=1.0)
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.stop()


async def test_server_newest_wins_replaces_old_connection_without_finally_clobber(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    conn_events: list[tuple[bool, str | None]] = []

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        conn_events.append((connected, device_id))

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=0.1,
        idle_timeout=0.5,
        handshake_timeout=1.0,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)

        # Open connection 1
        r1, w1 = await asyncio.open_connection("127.0.0.1", port, ssl=mtls_ctx)
        await _send_frame(
            w1,
            _envelope(
                "hello",
                {
                    "channel": "control",
                    "session_id": "sess-1",
                    "device_id": phone_id.sha256_hex,
                    "device_name": "Xiaomi 12",
                    "app_version": "0.1.0",
                    "capabilities": [],
                },
            ),
        )
        assert (await asyncio.wait_for(read_frame(r1), timeout=1.0))["type"] == "hello"

        # Open connection 2 for same (device_id, channel) -> supersedes conn 1
        r2, w2 = await asyncio.open_connection("127.0.0.1", port, ssl=mtls_ctx)
        try:
            await _send_frame(
                w2,
                _envelope(
                    "hello",
                    {
                        "channel": "control",
                        "session_id": "sess-2",
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "app_version": "0.1.0",
                        "capabilities": [],
                    },
                ),
            )
            assert (await asyncio.wait_for(read_frame(r2), timeout=1.0))["type"] == "hello"

            # Conn 1 must be closed by server
            with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                await asyncio.wait_for(read_frame(r1), timeout=0.5)

            # Give conn 1's finally block time to run
            await asyncio.sleep(0.05)

            # Conn 1's finally must NOT have clobbered conn 2 or emitted a disconnect!
            assert (False, phone_id.sha256_hex) not in conn_events

            # Sending via server.send() must still deliver to conn 2
            await server.send(_envelope("device_status", {"ok": True}))
            received = await asyncio.wait_for(read_frame(r2), timeout=1.0)
            while received["type"] == "ping":
                received = await asyncio.wait_for(read_frame(r2), timeout=1.0)
            assert received["type"] == "device_status"
            assert received["payload"] == {"ok": True}
        finally:
            w1.close()
            w2.close()
            await asyncio.gather(w1.wait_closed(), w2.wait_closed(), return_exceptions=True)
    finally:
        await server.stop()


async def test_server_reset_connections_closes_active_socket_on_sleep(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    disconnected = asyncio.Event()

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        if not connected and device_id == phone_id.sha256_hex:
            disconnected.set()

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=0.5,
        idle_timeout=2.0,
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
                        "channel": "control",
                        "session_id": "sess-sleep",
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "app_version": "0.1.0",
                        "capabilities": [],
                    },
                ),
            )
            assert (await asyncio.wait_for(read_frame(reader), timeout=1.0))["type"] == "hello"

            await server.reset_connections()
            await asyncio.wait_for(disconnected.wait(), timeout=1.0)

            with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                await asyncio.wait_for(read_frame(reader), timeout=0.5)
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.stop()


async def test_server_failed_pairing_enforces_backoff_and_closes_socket(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    pairing = PairingSession()

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        pass

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        pair_fail_backoff=0.1,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        certless_ctx = _make_client_ssl_ctx(desktop_id, None)
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            t0 = asyncio.get_running_loop().time()
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "qr",
                        "credential": "wrong-token",
                        "device_id": phone_id.sha256_hex,
                        "device_name": "Xiaomi 12",
                        "client_cert_pem": phone_id.cert_pem.decode("utf-8"),
                    },
                ),
            )
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            elapsed = asyncio.get_running_loop().time() - t0
            assert elapsed >= 0.09
            assert result["type"] == "pair_result"
            assert result["payload"]["accepted"] is False
            assert result["payload"]["reason"] == "invalid_token"
            with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                await asyncio.wait_for(read_frame(reader), timeout=0.5)
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.stop()


async def test_sleep_monitor_marshals_prepare_for_sleep_to_asyncio_loop():
    loop = asyncio.get_running_loop()
    events: list[bool] = []
    event_received = asyncio.Event()

    async def on_sleep_or_wake(going_to_sleep: bool) -> None:
        events.append(going_to_sleep)
        event_received.set()

    class FakeBus:
        def __init__(self) -> None:
            self.callback = None
            self.unsubscribed: list[int] = []

        def signal_subscribe(self, sender, interface_name, member, object_path, arg0, flags, callback, *user_data):
            assert sender == "org.freedesktop.login1"
            assert interface_name == "org.freedesktop.login1.Manager"
            assert member == "PrepareForSleep"
            assert object_path == "/org/freedesktop/login1"
            self.callback = callback
            return 42

        def signal_unsubscribe(self, sub_id: int) -> None:
            self.unsubscribed.append(sub_id)

    class FakeVariant:
        def __init__(self, value: bool) -> None:
            self._value = value

        def unpack(self):
            return (self._value,)

    bus = FakeBus()
    monitor = SleepMonitor(loop, on_sleep_or_wake, bus=bus)
    monitor.start()
    assert bus.callback is not None

    bus.callback(bus, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", FakeVariant(True))
    await asyncio.wait_for(event_received.wait(), timeout=1.0)
    assert events == [True]

    monitor.stop()
    assert bus.unsubscribed == [42]


def test_avahi_publisher_registers_handles_collision_and_frees():
    calls: list[tuple[str, str, object]] = []

    class FakeBus:
        def __init__(self) -> None:
            self.signal_cb = None
            self.unsubscribed: list[int] = []

        def call_sync(self, bus_name, object_path, interface_name, method_name, parameters, reply_type, flags, timeout_msec, cancellable):
            unpacked = parameters.unpack() if parameters is not None else None
            calls.append((interface_name, method_name, unpacked))
            if method_name == "EntryGroupNew":
                class Reply:
                    def unpack(self):
                        return ("/Client1/EntryGroup1",)
                return Reply()
            if method_name == "GetAlternativeServiceName":
                class Reply:
                    def unpack(self):
                        return (f"{unpacked[0]} #2",)
                return Reply()
            return None

        def signal_subscribe(self, sender, interface_name, member, object_path, arg0, flags, callback, *user_data):
            self.signal_cb = callback
            return 7

        def signal_unsubscribe(self, sub_id: int) -> None:
            self.unsubscribed.append(sub_id)

    class FakeStateVariant:
        def unpack(self):
            return (AVAHI_ENTRY_GROUP_COLLISION, "collision")

    bus = FakeBus()
    pub = AvahiPublisher(
        service_name="fedora-laptop",
        port=54870,
        txt_records=[b"v=1", b"host=fedora-laptop", b"fp=0123456789abcdef"],
        bus=bus,
    )
    pub.start()
    assert any(
        m == "AddService" and args[1] == AVAHI_PROTO_INET and args[3] == "fedora-laptop"
        for _, m, args in calls
    )
    assert any(m == "Commit" for _, m, _ in calls)

    # Trigger collision -> Reset + GetAlternativeServiceName + AddService + Commit
    assert bus.signal_cb is not None
    bus.signal_cb(bus, "org.freedesktop.Avahi", "/Client1/EntryGroup1", "org.freedesktop.Avahi.EntryGroup", "StateChanged", FakeStateVariant())
    assert any(m == "Reset" for _, m, _ in calls)
    assert any(
        m == "AddService" and args[1] == AVAHI_PROTO_INET and args[3] == "fedora-laptop #2"
        for _, m, args in calls
    )

    pub.stop()
    assert any(m == "Free" for _, m, _ in calls)
    assert bus.unsubscribed == [7]


async def test_server_mismatched_device_id_in_pairing_does_not_wedge_or_prompt_manual_confirm(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    pairing = PairingSession()

    confirm_called = False

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        pass

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        nonlocal confirm_called
        confirm_called = True
        return True

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        pair_fail_backoff=0.01,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        certless_ctx = _make_client_ssl_ctx(desktop_id, None)

        # 1. QR pairing with mismatched device_id must NOT wedge in PENDING_CONFIRM
        bundle = pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        token = json.loads(bundle.qr_json)["token"]
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "qr",
                        "credential": token,
                        "device_id": "0" * 64,
                        "device_name": "Xiaomi 12",
                        "client_cert_pem": phone_id.cert_pem.decode("utf-8"),
                    },
                ),
            )
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["type"] == "pair_result"
            assert result["payload"]["accepted"] is False
            assert result["payload"]["reason"] == "invalid_device_id"
        finally:
            writer.close()
            await writer.wait_closed()

        assert pairing.state == PairingState.IDLE
        assert not trust.is_trusted(phone_id.sha256_hex)

        # 2. Manual pairing with mismatched device_id must reject BEFORE on_manual_confirm_request and NOT wedge
        bundle = pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "manual",
                        "credential": bundle.manual_code,
                        "device_id": "f" * 64,
                        "device_name": "Xiaomi 12",
                        "client_cert_pem": phone_id.cert_pem.decode("utf-8"),
                    },
                ),
            )
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["type"] == "pair_result"
            assert result["payload"]["accepted"] is False
            assert result["payload"]["reason"] == "invalid_device_id"
        finally:
            writer.close()
            await writer.wait_closed()

        assert confirm_called is False
        assert pairing.state == PairingState.IDLE
        assert not trust.is_trusted(phone_id.sha256_hex)
    finally:
        await server.stop()


def test_avahi_publisher_start_cleans_up_on_register_failure():
    calls: list[str] = []
    fail_once = {"add_service": True}

    class FakeBus:
        def __init__(self) -> None:
            self.unsubscribed: list[int] = []
            self._next_sub = 10

        def call_sync(self, bus_name, object_path, interface_name, method_name, parameters, reply_type, flags, timeout_msec, cancellable):
            calls.append(method_name)
            if method_name == "EntryGroupNew":
                class Reply:
                    def unpack(self):
                        return ("/Client1/EntryGroup1",)
                return Reply()
            if method_name == "AddService" and fail_once["add_service"]:
                fail_once["add_service"] = False
                raise RuntimeError("AddService failed")
            return None

        def signal_subscribe(self, sender, interface_name, member, object_path, arg0, flags, callback, *user_data):
            sub_id = self._next_sub
            self._next_sub += 1
            return sub_id

        def signal_unsubscribe(self, sub_id: int) -> None:
            self.unsubscribed.append(sub_id)

    bus = FakeBus()
    pub = AvahiPublisher(
        service_name="fedora-laptop",
        port=54870,
        txt_records=[b"v=1"],
        bus=bus,
    )

    with pytest.raises(RuntimeError, match="AddService failed"):
        pub.start()

    # Partial init must be cleaned up (unsubscribed + Freed)
    assert bus.unsubscribed == [10]
    assert "Free" in calls

    # Retry must actually re-register (not silently no-op)
    pub.start()
    assert calls.count("EntryGroupNew") == 2
    assert calls.count("Commit") == 1
    pub.stop()
    assert bus.unsubscribed == [10, 11]


async def test_server_on_pairing_complete_fires_after_qr_and_manual_pairing(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_qr = load_or_create_identity(tmp_path / "phone_qr")
    phone_manual = load_or_create_identity(tmp_path / "phone_manual")
    trust = TrustStore(tmp_path / "trusted.json")
    pairing = PairingSession()

    pairing_complete_snapshots: list[int] = []

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        pass

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return True

    async def on_pairing_complete() -> None:
        pairing_complete_snapshots.append(len(trust.list_devices()))

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        on_pairing_complete=on_pairing_complete,
        pair_fail_backoff=0.01,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        certless_ctx = _make_client_ssl_ctx(desktop_id, None)

        # 1. Failed QR attempt must NOT trigger on_pairing_complete
        bundle = pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "qr",
                        "credential": "wrong-token",
                        "device_id": phone_qr.sha256_hex,
                        "device_name": "Xiaomi QR",
                        "client_cert_pem": phone_qr.cert_pem.decode("utf-8"),
                    },
                ),
            )
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["payload"]["accepted"] is False
        finally:
            writer.close()
            await writer.wait_closed()
        assert pairing_complete_snapshots == []

        # 2. Successful QR pairing triggers on_pairing_complete AFTER trust_store.pin()
        token = json.loads(bundle.qr_json)["token"]
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "qr",
                        "credential": token,
                        "device_id": phone_qr.sha256_hex,
                        "device_name": "Xiaomi QR",
                        "client_cert_pem": phone_qr.cert_pem.decode("utf-8"),
                    },
                ),
            )
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["payload"]["accepted"] is True
        finally:
            writer.close()
            await writer.wait_closed()
        assert pairing_complete_snapshots == [1]

        # 3. Successful manual pairing triggers on_pairing_complete AFTER trust_store.pin()
        bundle2 = pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "manual",
                        "credential": bundle2.manual_code,
                        "device_id": phone_manual.sha256_hex,
                        "device_name": "Xiaomi Manual",
                        "client_cert_pem": phone_manual.cert_pem.decode("utf-8"),
                    },
                ),
            )
            confirm_msg = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert confirm_msg["type"] == "pair_confirm"
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["payload"]["accepted"] is True
        finally:
            writer.close()
            await writer.wait_closed()
        assert pairing_complete_snapshots == [1, 2]
    finally:
        await server.stop()


def _make_minimal_android_identity(cn: str = "PhoneLink Android Client") -> DeviceIdentity:
    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    private_key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    subj = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subj)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .sign(private_key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return DeviceIdentity(
        cert_pem=cert_pem,
        key_pem=key_pem,
        sha256_hex=cert.fingerprint(hashes.SHA256()).hex().lower(),
    )


async def test_server_accepts_multiple_pinned_minimal_client_certs_with_same_cn(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_old = _make_minimal_android_identity("PhoneLink Android Client")
    phone_new = _make_minimal_android_identity("PhoneLink Android Client")
    phone_live = _make_minimal_android_identity("PhoneLink Android Client")
    phone_unpinned = _make_minimal_android_identity("PhoneLink Android Client")

    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_old.sha256_hex, "Xiaomi Old", phone_old.cert_pem)
    trust.pin(phone_new.sha256_hex, "Xiaomi New", phone_new.cert_pem)
    pairing = PairingSession()

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        pass

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=0.5,
        idle_timeout=2.0,
        handshake_timeout=1.0,
        pair_fail_backoff=0.01,
    )
    port = await server.start(host="127.0.0.1", port=0)
    try:
        async def _connect_and_hello(client_id: DeviceIdentity, session_id: str) -> None:
            ctx = _make_client_ssl_ctx(desktop_id, client_id, tmp_path)
            reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=ctx)
            try:
                await _send_frame(
                    writer,
                    _envelope(
                        "hello",
                        {
                            "channel": "control",
                            "session_id": session_id,
                            "device_id": client_id.sha256_hex,
                            "device_name": "Xiaomi 12",
                            "app_version": "0.1.0",
                            "capabilities": [],
                        },
                    ),
                )
                server_hello = await asyncio.wait_for(read_frame(reader), timeout=1.0)
                assert server_hello["type"] == "hello"
                assert server_hello["payload"]["device_id"] == desktop_id.sha256_hex
            finally:
                writer.close()
                await asyncio.gather(writer.wait_closed(), return_exceptions=True)

        await _connect_and_hello(phone_old, "sess-old")
        await _connect_and_hello(phone_new, "sess-new")

        # Live QR pairing with another minimal identity sharing the same CN
        bundle = pairing.start(desktop_id, port=port, host="fedora-test", ips=["127.0.0.1"])
        token = json.loads(bundle.qr_json)["token"]
        certless_ctx = _make_client_ssl_ctx(desktop_id, None)
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=certless_ctx)
        try:
            await _send_frame(
                writer,
                _envelope(
                    "pair_request",
                    {
                        "mode": "qr",
                        "credential": token,
                        "device_id": phone_live.sha256_hex,
                        "device_name": "Xiaomi Live",
                        "client_cert_pem": phone_live.cert_pem.decode("utf-8"),
                    },
                ),
            )
            result = await asyncio.wait_for(read_frame(reader), timeout=1.0)
            assert result["type"] == "pair_result"
            assert result["payload"]["accepted"] is True
        finally:
            writer.close()
            await asyncio.gather(writer.wait_closed(), return_exceptions=True)

        await _connect_and_hello(phone_live, "sess-live")

        # Unpinned client cert with same CN must still be rejected
        unpinned_ctx = _make_client_ssl_ctx(desktop_id, phone_unpinned, tmp_path)
        rejected = False
        try:
            r_unp, w_unp = await asyncio.open_connection("127.0.0.1", port, ssl=unpinned_ctx)
            try:
                await _send_frame(
                    w_unp,
                    _envelope(
                        "hello",
                        {
                            "channel": "control",
                            "session_id": "sess-unpinned",
                            "device_id": phone_unpinned.sha256_hex,
                            "device_name": "Rogue",
                            "app_version": "0.1.0",
                            "capabilities": [],
                        },
                    ),
                )
                with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
                    await asyncio.wait_for(read_frame(r_unp), timeout=1.0)
                rejected = True
            finally:
                w_unp.close()
                await asyncio.gather(w_unp.wait_closed(), return_exceptions=True)
        except (ssl.SSLError, ConnectionError, OSError):
            rejected = True
        assert rejected
    finally:
        await server.stop()


async def test_server_stop_closes_active_connections_without_hanging(tmp_path: Path):
    desktop_id = load_or_create_identity(tmp_path / "desktop")
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(tmp_path / "trusted.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)
    pairing = PairingSession()

    async def on_message(msg: dict) -> None:
        pass

    async def on_conn_change(connected: bool, device_id: str | None) -> None:
        pass

    async def on_manual_confirm(device_id: str, device_name: str, code: str) -> bool:
        return False

    server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=pairing,
        on_message=on_message,
        on_connection_change=on_conn_change,
        on_manual_confirm_request=on_manual_confirm,
        ping_interval=10.0,
        idle_timeout=30.0,
        handshake_timeout=1.0,
    )
    port = await server.start(host="127.0.0.1", port=0)
    mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=mtls_ctx)
    try:
        await _send_frame(
            writer,
            _envelope(
                "hello",
                {
                    "channel": "control",
                    "session_id": "sess-stop",
                    "device_id": phone_id.sha256_hex,
                    "device_name": "Xiaomi 12",
                    "app_version": "0.1.0",
                    "capabilities": [],
                },
            ),
        )
        server_hello = await asyncio.wait_for(read_frame(reader), timeout=1.0)
        assert server_hello["type"] == "hello"

        await asyncio.wait_for(server.stop(), timeout=1.0)

        with pytest.raises((ProtocolError, ConnectionError, ssl.SSLError)):
            await asyncio.wait_for(read_frame(reader), timeout=1.0)
    finally:
        writer.close()
        await asyncio.gather(writer.wait_closed(), return_exceptions=True)
