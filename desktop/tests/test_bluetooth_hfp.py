"""Tests for BluetoothHfpMonitor, PipeWire org.pipewire.Telephony correlation, and SendTones DTMF."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from phonelink.calls import (
    BLUEZ_BUS_NAME,
    BLUEZ_DEVICE_IFACE,
    HFP_AG_UUID,
    PIPEWIRE_AG_IFACE,
    PIPEWIRE_AG_TRANSPORT_IFACE,
    PIPEWIRE_TELEPHONY_BUS_NAME,
    PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH,
    WIREPLUMBER_HFP_DROPIN_CONTENT,
    BluetoothHfpMonitor,
    HfpAudioStatus,
    resolve_hfp_status,
)

DESKTOP_ROOT = Path(__file__).resolve().parent.parent


class _FakeVariant:
    def __init__(self, value):
        self._value = value

    def unpack(self):
        return self._value


class _FakeResult:
    def __init__(self, value=None, error: Exception | None = None):
        self._value = value
        self._error = error

    def get_value(self):
        return self._value

    def get_error(self):
        return self._error


class _FakeDBusConnection:
    """Minimal Gio.DBusConnection double for unit testing without GLib/gi."""

    def __init__(self, managed_objects: dict | None = None, *, get_objects_error: Exception | None = None):
        self.managed_objects = managed_objects if managed_objects is not None else {}
        self.get_objects_error = get_objects_error
        self.calls: list[dict] = []
        self.subscriptions: dict[int, dict] = {}
        self.unsubscribed: list[int] = []
        self._next_sub_id = 1
        self.send_tones_error: Exception | None = None
        self.call_sync_error: Exception | None = None

    def signal_subscribe(
        self,
        sender,
        interface_name,
        member,
        object_path,
        arg0,
        flags,
        callback,
    ) -> int:
        sub_id = self._next_sub_id
        self._next_sub_id += 1
        self.subscriptions[sub_id] = {
            "sender": sender,
            "interface_name": interface_name,
            "member": member,
            "object_path": object_path,
            "arg0": arg0,
            "flags": flags,
            "callback": callback,
        }
        return sub_id

    def signal_unsubscribe(self, sub_id: int) -> None:
        self.unsubscribed.append(sub_id)
        self.subscriptions.pop(sub_id, None)

    def emit_signal(self, sender, interface_name, member, object_path, parameters) -> None:
        for sub in list(self.subscriptions.values()):
            if sub["interface_name"] != interface_name or sub["member"] != member:
                continue
            if sub["object_path"] is not None and sub["object_path"] != object_path:
                continue
            if sub["arg0"] is not None:
                if not isinstance(parameters, (tuple, list)) or not parameters or parameters[0] != sub["arg0"]:
                    continue
            sub["callback"](self, sender, object_path, interface_name, member, _FakeVariant(parameters))

    def call(
        self,
        bus_name,
        object_path,
        interface_name,
        method_name,
        parameters,
        reply_type,
        flags,
        timeout_msec,
        cancellable,
        callback,
    ) -> None:
        self.calls.append(
            {
                "bus_name": bus_name,
                "object_path": object_path,
                "interface_name": interface_name,
                "method_name": method_name,
                "parameters": parameters,
                "reply_type": reply_type,
                "flags": flags,
                "timeout_msec": timeout_msec,
            }
        )
        if self.call_sync_error is not None and method_name == "SendTones":
            raise self.call_sync_error
        if method_name == "GetManagedObjects":
            if self.get_objects_error is not None:
                res = _FakeResult(error=self.get_objects_error)
            else:
                res = _FakeResult(value=_FakeVariant((self.managed_objects,)))
        elif method_name == "SendTones":
            if self.send_tones_error is not None:
                res = _FakeResult(error=self.send_tones_error)
            else:
                res = _FakeResult(value=_FakeVariant(()))
        else:
            res = _FakeResult(value=_FakeVariant(()))
        if callback is not None:
            callback(self, res)

    def call_finish(self, result: _FakeResult):
        err = result.get_error()
        if err is not None:
            raise err
        return result.get_value()


def _bluez_device(
    address: str,
    name: str,
    *,
    alias: str = "",
    connected: bool = True,
    uuids: list[str] | None = None,
) -> dict:
    return {
        BLUEZ_DEVICE_IFACE: {
            "Address": address,
            "Name": name,
            "Alias": alias or name,
            "Connected": connected,
            "UUIDs": uuids if uuids is not None else [HFP_AG_UUID],
        }
    }


def _pipewire_ag(
    address: str,
    *,
    transport_state: str | None = "idle",
    codec: int = 0,
) -> dict:
    ifaces: dict = {
        PIPEWIRE_AG_IFACE: {
            "Address": address,
            "SpeakerVolume": 15,
            "MicrophoneVolume": 15,
        }
    }
    if transport_state is not None:
        ifaces[PIPEWIRE_AG_TRANSPORT_IFACE] = {
            "State": transport_state,
            "Codec": codec,
            "RejectSCO": False,
        }
    return ifaces


def test_module_import_does_not_import_gi():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import phonelink.calls; import phonelink.calls.bluetooth_hfp; "
            "assert 'gi' not in sys.modules, 'gi was imported eagerly!'",
        ],
        cwd=str(DESKTOP_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"


def test_constants_and_wireplumber_dropin():
    assert HFP_AG_UUID == "0000111f-0000-1000-8000-00805f9b34fb"
    assert BLUEZ_BUS_NAME == "org.bluez"
    assert BLUEZ_DEVICE_IFACE == "org.bluez.Device1"
    assert PIPEWIRE_TELEPHONY_BUS_NAME == "org.pipewire.Telephony"
    assert PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH == "/org/pipewire/Telephony"
    assert PIPEWIRE_AG_IFACE == "org.pipewire.Telephony.AudioGateway1"
    assert PIPEWIRE_AG_TRANSPORT_IFACE == "org.pipewire.Telephony.AudioGatewayTransport1"
    assert "monitor.bluez.properties = {" in WIREPLUMBER_HFP_DROPIN_CONTENT
    assert 'bluez5.roles = [ a2dp_sink a2dp_source bap_sink bap_source hsp_hs hsp_ag hfp_hf hfp_ag ]' in WIREPLUMBER_HFP_DROPIN_CONTENT
    assert 'bluez5.hfphsp-backend = "native"' in WIREPLUMBER_HFP_DROPIN_CONTENT
    assert "bluez5.enable-msbc = true" in WIREPLUMBER_HFP_DROPIN_CONTENT
    assert "bluez5.telephony-dbus-service = true" in WIREPLUMBER_HFP_DROPIN_CONTENT


def test_resolve_hfp_status_empty_or_non_hfp_returns_audio_on_phone():
    assert resolve_hfp_status({}, {}) == HfpAudioStatus()
    assert HfpAudioStatus().status_label == "Audio on phone"

    # Disconnected HFP device and connected non-HFP device are ignored.
    bluez = {
        "/org/bluez/hci0/dev_11_22": _bluez_device("11:22:33:44:55:66", "Old Phone", connected=False),
        "/org/bluez/hci0/dev_AA_BB": _bluez_device(
            "AA:BB:CC:DD:EE:FF",
            "Headphones",
            connected=True,
            uuids=["0000110b-0000-1000-8000-00805f9b34fb"],
        ),
    }
    status = resolve_hfp_status({}, bluez)
    assert status == HfpAudioStatus()
    assert status.status_label == "Audio on phone"


def test_resolve_hfp_status_pipewire_idle_and_active_correlated_with_bluez():
    bluez = {
        "/org/bluez/hci0/dev_FC_D9_08_74_6D_8C": _bluez_device(
            "fc:d9:08:74:6d:8c",
            "Xiaomi 12",
            alias="My Xiaomi 12",
            connected=True,
        ),
    }
    idle_pw = {
        "/org/pipewire/Telephony/ag1": _pipewire_ag("FC:D9:08:74:6D:8C", transport_state="idle", codec=0),
    }
    st_idle = resolve_hfp_status(idle_pw, bluez)
    assert st_idle == HfpAudioStatus(
        bt_connected=True,
        hfp_available=True,
        sco_active=False,
        dtmf_supported=True,
        device_address="FC:D9:08:74:6D:8C",
        device_name="My Xiaomi 12",
        gateway_path="/org/pipewire/Telephony/ag1",
        transport_state="idle",
        codec=0,
    )
    assert st_idle.status_label == "BT Audio Connected"

    active_pw = {
        "/org/pipewire/Telephony/ag1": _pipewire_ag("FC:D9:08:74:6D:8C", transport_state="active", codec=2),
    }
    st_active = resolve_hfp_status(active_pw, bluez)
    assert st_active.sco_active is True
    assert st_active.dtmf_supported is True
    assert st_active.transport_state == "active"
    assert st_active.codec == 2
    assert st_active.status_label == "BT Audio Active"


def test_resolve_hfp_status_child_transport_path():
    bluez = {
        "/org/bluez/hci0/dev_FC_D9": _bluez_device("FC:D9:08:74:6D:8C", "Xiaomi 12"),
    }
    telephony = {
        "/org/pipewire/Telephony/ag1": {PIPEWIRE_AG_IFACE: {"Address": "FC:D9:08:74:6D:8C"}},
        "/org/pipewire/Telephony/ag1/transport0": {
            PIPEWIRE_AG_TRANSPORT_IFACE: {"State": "streaming", "Codec": 1}
        },
    }
    st = resolve_hfp_status(telephony, bluez)
    assert st.sco_active is True
    assert st.transport_state == "streaming"
    assert st.codec == 1
    assert st.gateway_path == "/org/pipewire/Telephony/ag1"
    assert st.status_label == "BT Audio Active"


def test_resolve_hfp_status_preferred_device_selection():
    bluez = {
        "/org/bluez/hci0/dev_1": _bluez_device("11:11:11:11:11:11", "Pixel 9"),
        "/org/bluez/hci0/dev_2": _bluez_device("22:22:22:22:22:22", "Xiaomi 12"),
    }
    telephony = {
        "/org/pipewire/Telephony/ag1": _pipewire_ag("11:11:11:11:11:11", transport_state="active", codec=2),
        "/org/pipewire/Telephony/ag2": _pipewire_ag("22:22:22:22:22:22", transport_state="idle", codec=0),
    }

    # Without preference, active SCO wins.
    st_default = resolve_hfp_status(telephony, bluez)
    assert st_default.device_name == "Pixel 9"

    # With preferred device name, matching phone wins even if idle.
    st_pref = resolve_hfp_status(telephony, bluez, preferred_device_name="xiaomi 12")
    assert st_pref.device_name == "Xiaomi 12"
    assert st_pref.gateway_path == "/org/pipewire/Telephony/ag2"


def test_resolve_hfp_status_bluez_only_fallback_disables_dtmf():
    bluez = {
        "/org/bluez/hci0/dev_FC_D9": _bluez_device("FC:D9:08:74:6D:8C", "Xiaomi 12"),
    }
    st = resolve_hfp_status({}, bluez)
    assert st == HfpAudioStatus(
        bt_connected=True,
        hfp_available=False,
        sco_active=False,
        dtmf_supported=False,
        device_address="FC:D9:08:74:6D:8C",
        device_name="Xiaomi 12",
        gateway_path="",
        transport_state="disconnected",
        codec=0,
    )
    assert st.status_label == "BT Audio Connected"


def test_monitor_send_dtmf_validation_success_disconnected_and_error():
    results: list[tuple[bool, str]] = []

    # Disconnected monitor rejects DTMF without calling D-Bus.
    empty_bus = _FakeDBusConnection()
    mon_empty = BluetoothHfpMonitor(session_bus=empty_bus, system_bus=_FakeDBusConnection())
    mon_empty.start()
    assert mon_empty.send_dtmf("5", on_result=lambda ok, reason: results.append((ok, reason))) is False
    assert results[-1][0] is False
    assert not any(c["method_name"] == "SendTones" for c in empty_bus.calls)

    # Connected monitor with AudioGateway1 invokes SendTones asynchronously.
    session_bus = _FakeDBusConnection(
        managed_objects={
            "/org/pipewire/Telephony/ag1": _pipewire_ag("FC:D9:08:74:6D:8C", transport_state="active", codec=2),
        }
    )
    system_bus = _FakeDBusConnection(
        managed_objects={
            "/org/bluez/hci0/dev_FC_D9": _bluez_device("FC:D9:08:74:6D:8C", "Xiaomi 12"),
        }
    )
    mon = BluetoothHfpMonitor(session_bus=session_bus, system_bus=system_bus)
    mon.start()
    assert mon.status.dtmf_supported is True

    # Invalid digits rejected before D-Bus call.
    for bad in ("", "12", "a", "A", " "):
        results.clear()
        assert mon.send_dtmf(bad, on_result=lambda ok, reason: results.append((ok, reason))) is False
        assert results == [(False, "invalid_digit")]
    assert not any(c["method_name"] == "SendTones" for c in session_bus.calls)

    # Valid digits succeed.
    for digit in ("0", "9", "*", "#"):
        results.clear()
        ok = mon.send_dtmf(digit, on_result=lambda s, r: results.append((s, r)))
        assert ok is True
        assert results == [(True, "ok")]
        last = session_bus.calls[-1]
        assert last["bus_name"] == PIPEWIRE_TELEPHONY_BUS_NAME
        assert last["object_path"] == "/org/pipewire/Telephony/ag1"
        assert last["interface_name"] == PIPEWIRE_AG_IFACE
        assert last["method_name"] == "SendTones"
        unpacked = last["parameters"].unpack() if hasattr(last["parameters"], "unpack") else last["parameters"]
        assert unpacked == (digit,)

    # Async D-Bus error reported via on_result without raising.
    session_bus.send_tones_error = RuntimeError("org.freedesktop.DBus.Error.Failed")
    results.clear()
    assert mon.send_dtmf("1", on_result=lambda s, r: results.append((s, r))) is True
    assert results[0][0] is False
    assert "Failed" in results[0][1]

    # Sync D-Bus raise caught and reported gracefully.
    session_bus.call_sync_error = RuntimeError("bus closed")
    results.clear()
    assert mon.send_dtmf("2", on_result=lambda s, r: results.append((s, r))) is False
    assert results[0][0] is False
    assert "bus closed" in results[0][1]


def test_monitor_live_signals_and_stop_unsubscribes():
    updates: list[HfpAudioStatus] = []
    session_bus = _FakeDBusConnection()
    system_bus = _FakeDBusConnection()
    mon = BluetoothHfpMonitor(
        on_status_changed=updates.append,
        session_bus=session_bus,
        system_bus=system_bus,
    )
    mon.start()
    assert mon.status == HfpAudioStatus()
    assert updates == []

    # BlueZ connects HFP AG phone.
    system_bus.emit_signal(
        BLUEZ_BUS_NAME,
        "org.freedesktop.DBus.ObjectManager",
        "InterfacesAdded",
        "/",
        ("/org/bluez/hci0/dev_FC_D9", _bluez_device("FC:D9:08:74:6D:8C", "Xiaomi 12")),
    )
    assert mon.status.bt_connected is True
    assert mon.status.hfp_available is False
    assert mon.status.dtmf_supported is False
    assert mon.status.status_label == "BT Audio Connected"

    # PipeWire publishes AudioGateway1 + idle transport.
    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.ObjectManager",
        "InterfacesAdded",
        PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH,
        ("/org/pipewire/Telephony/ag1", _pipewire_ag("FC:D9:08:74:6D:8C", transport_state="idle", codec=0)),
    )
    assert mon.status.hfp_available is True
    assert mon.status.dtmf_supported is True
    assert mon.status.sco_active is False

    # Transport transitions idle -> active (mSBC codec=2).
    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.Properties",
        "PropertiesChanged",
        "/org/pipewire/Telephony/ag1",
        (PIPEWIRE_AG_TRANSPORT_IFACE, {"State": "active", "Codec": 2}, []),
    )
    assert mon.status.sco_active is True
    assert mon.status.codec == 2
    assert mon.status.status_label == "BT Audio Active"

    # PipeWire removes AudioGateway1 -> falls back to BlueZ-only connected.
    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.ObjectManager",
        "InterfacesRemoved",
        PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH,
        ("/org/pipewire/Telephony/ag1", [PIPEWIRE_AG_IFACE, PIPEWIRE_AG_TRANSPORT_IFACE]),
    )
    assert mon.status.bt_connected is True
    assert mon.status.hfp_available is False
    assert mon.status.dtmf_supported is False
    assert mon.status.status_label == "BT Audio Connected"

    # BlueZ PropertiesChanged sets Connected=False -> Audio on phone.
    system_bus.emit_signal(
        BLUEZ_BUS_NAME,
        "org.freedesktop.DBus.Properties",
        "PropertiesChanged",
        "/org/bluez/hci0/dev_FC_D9",
        (BLUEZ_DEVICE_IFACE, {"Connected": False}, []),
    )
    assert mon.status == HfpAudioStatus()
    assert mon.status.status_label == "Audio on phone"

    # stop() unsubscribes all signals cleanly and is idempotent.
    expected_session_subs = set(session_bus.subscriptions.keys())
    expected_system_subs = set(system_bus.subscriptions.keys())
    mon.stop()
    assert expected_session_subs.issubset(set(session_bus.unsubscribed))
    assert expected_system_subs.issubset(set(system_bus.unsubscribed))
    assert session_bus.subscriptions == {}
    assert system_bus.subscriptions == {}
    mon.stop()


def test_monitor_degrades_gracefully_when_services_unavailable():
    session_bus = _FakeDBusConnection(get_objects_error=RuntimeError("ServiceUnknown"))
    system_bus = _FakeDBusConnection(get_objects_error=RuntimeError("ServiceUnknown"))
    mon = BluetoothHfpMonitor(session_bus=session_bus, system_bus=system_bus)
    mon.start()
    assert mon.status == HfpAudioStatus()
    assert mon.status.status_label == "Audio on phone"


def test_resolve_hfp_status_ignores_audio_gateway_with_empty_address():
    telephony = {
        "/org/pipewire/Telephony/ag_ghost": {
            PIPEWIRE_AG_IFACE: {"SpeakerVolume": 10},
            PIPEWIRE_AG_TRANSPORT_IFACE: {"State": "active", "Codec": 2},
        },
        "/org/pipewire/Telephony/ag_blank": {
            PIPEWIRE_AG_IFACE: {"Address": "   "},
        },
    }
    status = resolve_hfp_status(telephony, {})
    assert status == HfpAudioStatus()
    assert status.status_label == "Audio on phone"


def test_monitor_ignores_stray_properties_changed_on_unknown_or_removed_gateway():
    updates: list[HfpAudioStatus] = []
    session_bus = _FakeDBusConnection()
    system_bus = _FakeDBusConnection()
    mon = BluetoothHfpMonitor(
        on_status_changed=updates.append,
        session_bus=session_bus,
        system_bus=system_bus,
    )
    mon.start()

    # Stray PropertiesChanged before InterfacesAdded must not create a ghost gateway.
    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.Properties",
        "PropertiesChanged",
        "/org/pipewire/Telephony/ag1",
        (PIPEWIRE_AG_IFACE, {"SpeakerVolume": 12}, []),
    )
    assert mon.status == HfpAudioStatus()
    assert mon.status.dtmf_supported is False
    assert updates == []

    # Add and then remove ag1, then send a stray PropertiesChanged after removal.
    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.ObjectManager",
        "InterfacesAdded",
        PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH,
        ("/org/pipewire/Telephony/ag1", _pipewire_ag("FC:D9:08:74:6D:8C", transport_state="idle")),
    )
    assert mon.status.hfp_available is True
    assert mon.status.dtmf_supported is True

    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.ObjectManager",
        "InterfacesRemoved",
        PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH,
        ("/org/pipewire/Telephony/ag1", [PIPEWIRE_AG_IFACE, PIPEWIRE_AG_TRANSPORT_IFACE]),
    )
    assert mon.status == HfpAudioStatus()
    updates.clear()

    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.Properties",
        "PropertiesChanged",
        "/org/pipewire/Telephony/ag1",
        (PIPEWIRE_AG_IFACE, {"SpeakerVolume": 8}, []),
    )
    session_bus.emit_signal(
        PIPEWIRE_TELEPHONY_BUS_NAME,
        "org.freedesktop.DBus.Properties",
        "PropertiesChanged",
        "/org/pipewire/Telephony/ag1",
        (PIPEWIRE_AG_TRANSPORT_IFACE, {"State": "active", "Codec": 2}, []),
    )
    assert mon.status == HfpAudioStatus()
    assert mon.status.dtmf_supported is False
    assert updates == []


def test_monitor_name_owner_changed_clears_stale_state_and_reloads_on_restart():
    updates: list[HfpAudioStatus] = []
    session_bus = _FakeDBusConnection(
        managed_objects={
            "/org/pipewire/Telephony/ag1": _pipewire_ag("FC:D9:08:74:6D:8C", transport_state="active", codec=2),
        }
    )
    system_bus = _FakeDBusConnection(
        managed_objects={
            "/org/bluez/hci0/dev_FC_D9": _bluez_device("FC:D9:08:74:6D:8C", "Xiaomi 12"),
        }
    )
    mon = BluetoothHfpMonitor(
        on_status_changed=updates.append,
        session_bus=session_bus,
        system_bus=system_bus,
    )
    mon.start()
    assert mon.status.dtmf_supported is True
    assert mon.status.hfp_available is True
    assert mon.status.sco_active is True

    # Verify NameOwnerChanged subscriptions match org.freedesktop.DBus contract.
    session_noc = [
        sub for sub in session_bus.subscriptions.values()
        if sub["member"] == "NameOwnerChanged"
    ]
    assert len(session_noc) == 1
    assert session_noc[0]["sender"] == "org.freedesktop.DBus"
    assert session_noc[0]["interface_name"] == "org.freedesktop.DBus"
    assert session_noc[0]["object_path"] == "/org/freedesktop/DBus"
    assert session_noc[0]["arg0"] == PIPEWIRE_TELEPHONY_BUS_NAME

    system_noc = [
        sub for sub in system_bus.subscriptions.values()
        if sub["member"] == "NameOwnerChanged"
    ]
    assert len(system_noc) == 1
    assert system_noc[0]["sender"] == "org.freedesktop.DBus"
    assert system_noc[0]["interface_name"] == "org.freedesktop.DBus"
    assert system_noc[0]["object_path"] == "/org/freedesktop/DBus"
    assert system_noc[0]["arg0"] == BLUEZ_BUS_NAME

    # Unrelated bus name owner change must be ignored.
    session_bus.emit_signal(
        "org.freedesktop.DBus",
        "org.freedesktop.DBus",
        "NameOwnerChanged",
        "/org/freedesktop/DBus",
        ("org.example.Unrelated", ":1.10", ""),
    )
    assert mon.status.dtmf_supported is True

    # wireplumber exits: clears stale AudioGateway1 immediately, falls back to BlueZ-only.
    session_bus.managed_objects = {}
    session_bus.emit_signal(
        "org.freedesktop.DBus",
        "org.freedesktop.DBus",
        "NameOwnerChanged",
        "/org/freedesktop/DBus",
        (PIPEWIRE_TELEPHONY_BUS_NAME, ":1.42", ""),
    )
    assert mon.status.dtmf_supported is False
    assert mon.status.hfp_available is False
    assert mon.status.sco_active is False
    assert mon.status.bt_connected is True
    assert mon.status.status_label == "BT Audio Connected"

    # wireplumber restarts with a fresh owner and new AudioGateway1 object path.
    session_bus.managed_objects = {
        "/org/pipewire/Telephony/ag2": _pipewire_ag("FC:D9:08:74:6D:8C", transport_state="idle", codec=0),
    }
    session_bus.emit_signal(
        "org.freedesktop.DBus",
        "org.freedesktop.DBus",
        "NameOwnerChanged",
        "/org/freedesktop/DBus",
        (PIPEWIRE_TELEPHONY_BUS_NAME, "", ":1.99"),
    )
    assert mon.status.hfp_available is True
    assert mon.status.dtmf_supported is True
    assert mon.status.sco_active is False
    assert mon.status.gateway_path == "/org/pipewire/Telephony/ag2"

    # bluez restarts: clears stale BlueZ state and reloads cleanly with fresh device alias.
    system_bus.managed_objects = {}
    system_bus.emit_signal(
        "org.freedesktop.DBus",
        "org.freedesktop.DBus",
        "NameOwnerChanged",
        "/org/freedesktop/DBus",
        (BLUEZ_BUS_NAME, ":1.5", ""),
    )
    assert mon.status.device_name == "FC:D9:08:74:6D:8C"
    assert mon.status.hfp_available is True

    system_bus.managed_objects = {
        "/org/bluez/hci0/dev_FC_D9": _bluez_device(
            "FC:D9:08:74:6D:8C",
            "Xiaomi 12",
            alias="Xiaomi 12 Pro",
        ),
    }
    system_bus.emit_signal(
        "org.freedesktop.DBus",
        "org.freedesktop.DBus",
        "NameOwnerChanged",
        "/org/freedesktop/DBus",
        (BLUEZ_BUS_NAME, "", ":1.77"),
    )
    assert mon.status.device_name == "Xiaomi 12 Pro"
    assert mon.status.hfp_available is True

    # Direct stop unsubscribes NameOwnerChanged too.
    mon.stop()
    assert session_bus.subscriptions == {}
    assert system_bus.subscriptions == {}

