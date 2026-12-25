"""PipeWire `org.pipewire.Telephony` + BlueZ `Device1` HFP monitor with lazy `gi` imports."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from phonelink.state.models import CALL_DTMF_DIGITS

_LOGGER = logging.getLogger(__name__)

HFP_AG_UUID = "0000111f-0000-1000-8000-00805f9b34fb"
BLUEZ_BUS_NAME = "org.bluez"
BLUEZ_DEVICE_IFACE = "org.bluez.Device1"
PIPEWIRE_TELEPHONY_BUS_NAME = "org.pipewire.Telephony"
PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH = "/org/pipewire/Telephony"
PIPEWIRE_AG_IFACE = "org.pipewire.Telephony.AudioGateway1"
PIPEWIRE_AG_TRANSPORT_IFACE = "org.pipewire.Telephony.AudioGatewayTransport1"

_DBUS_BUS_NAME = "org.freedesktop.DBus"
_DBUS_OBJECT_PATH = "/org/freedesktop/DBus"
_DBUS_IFACE = "org.freedesktop.DBus"
_OBJECT_MANAGER_IFACE = "org.freedesktop.DBus.ObjectManager"
_PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"
_ACTIVE_TRANSPORT_STATES = frozenset({"active", "streaming"})

WIREPLUMBER_HFP_DROPIN_CONTENT = (
    "monitor.bluez.properties = {\n"
    "  bluez5.roles = [ a2dp_sink a2dp_source bap_sink bap_source hsp_hs hsp_ag hfp_hf hfp_ag ]\n"
    '  bluez5.hfphsp-backend = "native"\n'
    "  bluez5.enable-msbc = true\n"
    "  bluez5.telephony-dbus-service = true\n"
    "}\n"
)


class _StringTupleVariant:
    """Minimal fallback variant for fake D-Bus test doubles when `gi` is unavailable."""

    def __init__(self, value: str) -> None:
        self._value = (value,)

    def unpack(self) -> tuple[str]:
        return self._value

    def get_type_string(self) -> str:
        return "(s)"


def _unpack_value(value: Any) -> Any:
    """Recursively unwrap GLib.Variant-like objects without importing `gi`."""
    if hasattr(value, "unpack") and callable(value.unpack):
        value = value.unpack()
    if isinstance(value, dict):
        return {_unpack_value(k): _unpack_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unpack_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_unpack_value(item) for item in value)
    return value


def _normalize_address(raw: Any) -> str:
    return str(raw or "").strip().upper()


def _safe_int(raw: Any, default: int = 0) -> int:
    if isinstance(raw, bool):
        return default
    if isinstance(raw, int):
        return raw
    return default


@dataclass(frozen=True)
class HfpAudioStatus:
    """Current Bluetooth HFP audio routing and PipeWire DTMF capability snapshot."""

    bt_connected: bool = False
    hfp_available: bool = False
    sco_active: bool = False
    dtmf_supported: bool = False
    device_address: str = ""
    device_name: str = ""
    gateway_path: str = ""
    transport_state: str = "disconnected"
    codec: int = 0

    @property
    def status_label(self) -> str:
        """Human-readable call audio routing label for the desktop UI."""
        if self.sco_active:
            return "BT Audio Active"
        if self.hfp_available or self.bt_connected:
            return "BT Audio Connected"
        return "Audio on phone"


def _match_preference_rank(preferred_lower: str, names: tuple[str, ...]) -> int:
    """Return 2 for exact match, 1 for substring match, 0 otherwise."""
    if not preferred_lower:
        return 0
    best = 0
    for candidate in names:
        cand_lower = candidate.strip().lower()
        if not cand_lower:
            continue
        if cand_lower == preferred_lower:
            return 2
        if preferred_lower in cand_lower or cand_lower in preferred_lower:
            best = max(best, 1)
    return best


def _find_transport_for_gateway(
    ag_path: str,
    transports: list[tuple[str, dict[str, Any]]],
) -> dict[str, Any] | None:
    """Find the AudioGatewayTransport1 props associated with `ag_path`."""
    for tr_path, tr_props in transports:
        if tr_path == ag_path:
            return tr_props
    prefix = ag_path.rstrip("/") + "/"
    child_matches = [tr_props for tr_path, tr_props in transports if tr_path.startswith(prefix)]
    if not child_matches:
        return None
    for tr_props in child_matches:
        state = str(tr_props.get("State", "") or "").strip().lower()
        if state in _ACTIVE_TRANSPORT_STATES:
            return tr_props
    return child_matches[0]


def resolve_hfp_status(
    telephony_objects: dict[str, Any],
    bluez_objects: dict[str, Any],
    preferred_device_name: str = "",
) -> HfpAudioStatus:
    """Correlate PipeWire `org.pipewire.Telephony` and BlueZ `Device1` managed objects."""
    preferred_lower = str(preferred_device_name or "").strip().lower()

    bluez_by_addr: dict[str, dict[str, Any]] = {}
    connected_hfp_bluez: list[dict[str, Any]] = []
    if isinstance(bluez_objects, dict):
        for _path, raw_ifaces in bluez_objects.items():
            ifaces = _unpack_value(raw_ifaces)
            if not isinstance(ifaces, dict):
                continue
            raw_props = ifaces.get(BLUEZ_DEVICE_IFACE)
            if not isinstance(raw_props, dict):
                continue
            address = _normalize_address(raw_props.get("Address", ""))
            name = str(raw_props.get("Name", "") or "").strip()
            alias = str(raw_props.get("Alias", "") or "").strip()
            display_name = alias or name
            connected = bool(raw_props.get("Connected", False))
            raw_uuids = raw_props.get("UUIDs") or ()
            uuids = {str(u).strip().lower() for u in raw_uuids}
            has_hfp_ag = HFP_AG_UUID in uuids
            entry = {
                "address": address,
                "name": name,
                "alias": alias,
                "display_name": display_name,
                "connected": connected,
                "has_hfp_ag": has_hfp_ag,
            }
            if address:
                bluez_by_addr[address] = entry
            if connected and has_hfp_ag:
                connected_hfp_bluez.append(entry)

    ag_entries: list[tuple[str, dict[str, Any]]] = []
    transport_entries: list[tuple[str, dict[str, Any]]] = []
    if isinstance(telephony_objects, dict):
        for path, raw_ifaces in telephony_objects.items():
            if not isinstance(path, str):
                continue
            ifaces = _unpack_value(raw_ifaces)
            if not isinstance(ifaces, dict):
                continue
            ag_props = ifaces.get(PIPEWIRE_AG_IFACE)
            if isinstance(ag_props, dict):
                ag_entries.append((path, ag_props))
            tr_props = ifaces.get(PIPEWIRE_AG_TRANSPORT_IFACE)
            if isinstance(tr_props, dict):
                transport_entries.append((path, tr_props))

    # Each candidate is (sort_key, HfpAudioStatus).
    candidates: list[tuple[tuple[int, int, int, str, str, str], HfpAudioStatus]] = []
    pw_addresses: set[str] = set()

    for ag_path, ag_props in ag_entries:
        address = _normalize_address(ag_props.get("Address", ""))
        if not address:
            continue
        bz = bluez_by_addr.get(address)
        if bz is not None and not bz["connected"]:
            continue
        pw_addresses.add(address)

        tr_props = _find_transport_for_gateway(ag_path, transport_entries)
        raw_state = tr_props.get("State", "idle") if tr_props is not None else "idle"
        transport_state = str(raw_state or "idle").strip().lower()
        sco_active = transport_state in _ACTIVE_TRANSPORT_STATES
        codec = _safe_int(tr_props.get("Codec", 0), 0) if tr_props is not None else 0

        if bz is not None:
            device_name = bz["display_name"] or address
            match_names = (bz["alias"], bz["name"], device_name)
        else:
            ag_name = str(ag_props.get("Name", "") or "").strip()
            device_name = ag_name or address
            match_names = (ag_name, device_name)

        status = HfpAudioStatus(
            bt_connected=True,
            hfp_available=True,
            sco_active=sco_active,
            dtmf_supported=True,
            device_address=address,
            device_name=device_name,
            gateway_path=ag_path,
            transport_state=transport_state,
            codec=codec,
        )
        pref_rank = _match_preference_rank(preferred_lower, match_names)
        sort_key = (
            -pref_rank,
            0,  # PipeWire AudioGateway1 ranks ahead of BlueZ-only
            0 if sco_active else 1,
            address,
            ag_path,
            device_name,
        )
        candidates.append((sort_key, status))

    for bz in connected_hfp_bluez:
        address = bz["address"]
        if address and address in pw_addresses:
            continue
        device_name = bz["display_name"] or address
        status = HfpAudioStatus(
            bt_connected=True,
            hfp_available=False,
            sco_active=False,
            dtmf_supported=False,
            device_address=address,
            device_name=device_name,
            gateway_path="",
            transport_state="disconnected",
            codec=0,
        )
        pref_rank = _match_preference_rank(preferred_lower, (bz["alias"], bz["name"], device_name))
        sort_key = (
            -pref_rank,
            1,  # BlueZ-only fallback
            1,  # SCO not active
            address,
            "",
            device_name,
        )
        candidates.append((sort_key, status))

    if not candidates:
        return HfpAudioStatus()
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


class BluetoothHfpMonitor:
    """Monitors BlueZ `Device1` and PipeWire `org.pipewire.Telephony` asynchronously."""

    def __init__(
        self,
        on_status_changed: Callable[[HfpAudioStatus], None] | None = None,
        preferred_device_name: str = "",
        session_bus: Any = None,
        system_bus: Any = None,
    ) -> None:
        self._on_status_changed = on_status_changed
        self._preferred_device_name = str(preferred_device_name or "").strip()
        self._session_bus: Any = session_bus
        self._system_bus: Any = system_bus
        self._session_bus_injected: bool = session_bus is not None
        self._system_bus_injected: bool = system_bus is not None
        self._telephony_objects: dict[str, dict[str, dict[str, Any]]] = {}
        self._bluez_objects: dict[str, dict[str, dict[str, Any]]] = {}
        self._session_sub_ids: list[int] = []
        self._system_sub_ids: list[int] = []
        self._status: HfpAudioStatus = HfpAudioStatus()
        self._started: bool = False
        self._generation: int = 0

    @property
    def status(self) -> HfpAudioStatus:
        """Latest resolved Bluetooth HFP audio routing status."""
        return self._status

    def set_preferred_device_name(self, name: str) -> None:
        """Update preferred paired device name and recompute HFP status."""
        normalized = str(name or "").strip()
        if normalized == self._preferred_device_name:
            return
        self._preferred_device_name = normalized
        self._recompute_and_notify()

    def start(self) -> None:
        """Start asynchronous D-Bus discovery and signal monitoring (idempotent)."""
        if self._started:
            return
        self._started = True
        self._generation += 1
        gen = self._generation

        if self._session_bus_injected:
            self._attach_bus("session", self._session_bus, gen)
        else:
            self._acquire_bus_async("session", gen)

        if self._system_bus_injected:
            self._attach_bus("system", self._system_bus, gen)
        else:
            self._acquire_bus_async("system", gen)

    def stop(self) -> None:
        """Unsubscribe all D-Bus signals and ignore any late async callbacks."""
        self._started = False
        self._generation += 1
        self._unsubscribe_all(self._session_bus, self._session_sub_ids)
        self._unsubscribe_all(self._system_bus, self._system_sub_ids)

    def _unsubscribe_all(self, bus: Any, sub_ids: list[int]) -> None:
        ids = list(sub_ids)
        sub_ids.clear()
        if bus is None:
            return
        for sub_id in ids:
            try:
                bus.signal_unsubscribe(sub_id)
            except Exception as exc:
                _LOGGER.debug("Ignoring D-Bus signal_unsubscribe error: %s", exc)

    def _acquire_bus_async(self, kind: str, gen: int) -> None:
        try:
            from gi.repository import Gio
        except Exception as exc:
            _LOGGER.debug("gi.repository.Gio unavailable for %s bus: %s", kind, exc)
            return

        bus_type = Gio.BusType.SESSION if kind == "session" else Gio.BusType.SYSTEM

        def _on_bus_ready(_source: Any, result: Any) -> None:
            if not self._started or gen != self._generation:
                return
            try:
                conn = Gio.bus_get_finish(result)
            except Exception as exc:
                _LOGGER.debug("Failed to connect to %s D-Bus: %s", kind, exc)
                return
            if kind == "session":
                self._session_bus = conn
            else:
                self._system_bus = conn
            self._attach_bus(kind, conn, gen)

        try:
            Gio.bus_get(bus_type, None, _on_bus_ready)
        except Exception as exc:
            _LOGGER.debug("Gio.bus_get failed for %s bus: %s", kind, exc)

    def _attach_bus(self, kind: str, bus: Any, gen: int) -> None:
        if not self._started or gen != self._generation or bus is None:
            return

        if kind == "session":
            bus_name = PIPEWIRE_TELEPHONY_BUS_NAME
            manager_path = PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH
            sub_ids = self._session_sub_ids
            injected = self._session_bus_injected
        else:
            bus_name = BLUEZ_BUS_NAME
            manager_path = "/"
            sub_ids = self._system_sub_ids
            injected = self._system_bus_injected

        signal_flags: Any = 0
        call_flags: Any = 0
        if not injected:
            try:
                from gi.repository import Gio

                signal_flags = Gio.DBusSignalFlags.NONE
                call_flags = Gio.DBusCallFlags.NONE
            except Exception:
                signal_flags = 0
                call_flags = 0

        def _on_added(
            _conn: Any,
            _sender: str | None,
            _path: str,
            _iface: str,
            _member: str,
            parameters: Any,
        ) -> None:
            if not self._started or gen != self._generation:
                return
            self._handle_interfaces_added(kind, parameters)

        def _on_removed(
            _conn: Any,
            _sender: str | None,
            _path: str,
            _iface: str,
            _member: str,
            parameters: Any,
        ) -> None:
            if not self._started or gen != self._generation:
                return
            self._handle_interfaces_removed(kind, parameters)

        def _on_props_changed(
            _conn: Any,
            _sender: str | None,
            object_path: str,
            _iface: str,
            _member: str,
            parameters: Any,
        ) -> None:
            if not self._started or gen != self._generation:
                return
            self._handle_properties_changed(kind, object_path, parameters)

        def _on_name_owner_changed(
            _conn: Any,
            _sender: str | None,
            _path: str,
            _iface: str,
            _member: str,
            parameters: Any,
        ) -> None:
            if not self._started or gen != self._generation:
                return
            unpacked = _unpack_value(parameters)
            if not isinstance(unpacked, (tuple, list)) or len(unpacked) < 3:
                return
            name, _old_owner, new_owner = unpacked[0], unpacked[1], unpacked[2]
            if str(name) != bus_name:
                return
            self._target_objects(kind).clear()
            self._recompute_and_notify()
            if str(new_owner or ""):
                self._fetch_managed_objects(kind, bus, gen, bus_name, manager_path, call_flags)

        for sender_name, iface_name, member, obj_path, arg0, handler in (
            (bus_name, _OBJECT_MANAGER_IFACE, "InterfacesAdded", manager_path, None, _on_added),
            (bus_name, _OBJECT_MANAGER_IFACE, "InterfacesRemoved", manager_path, None, _on_removed),
            (bus_name, _PROPERTIES_IFACE, "PropertiesChanged", None, None, _on_props_changed),
            (_DBUS_BUS_NAME, _DBUS_IFACE, "NameOwnerChanged", _DBUS_OBJECT_PATH, bus_name, _on_name_owner_changed),
        ):
            try:
                sub_id = bus.signal_subscribe(
                    sender_name,
                    iface_name,
                    member,
                    obj_path,
                    arg0,
                    signal_flags,
                    handler,
                )
                sub_ids.append(sub_id)
            except Exception as exc:
                _LOGGER.debug("Failed subscribing to %s.%s on %s: %s", iface_name, member, kind, exc)

        self._fetch_managed_objects(kind, bus, gen, bus_name, manager_path, call_flags)

    def _fetch_managed_objects(
        self,
        kind: str,
        bus: Any,
        gen: int,
        bus_name: str,
        manager_path: str,
        call_flags: Any,
    ) -> None:
        if not self._started or gen != self._generation or bus is None:
            return

        def _on_managed_objects(conn: Any, result: Any) -> None:
            if not self._started or gen != self._generation:
                return
            target = self._target_objects(kind)
            try:
                reply = conn.call_finish(result)
                unpacked = _unpack_value(reply)
                objects = unpacked[0] if isinstance(unpacked, (tuple, list)) and unpacked else {}
            except Exception as exc:
                _LOGGER.debug("%s GetManagedObjects unavailable: %s", bus_name, exc)
                target.clear()
                self._recompute_and_notify()
                return
            target.clear()
            if isinstance(objects, dict):
                for obj_path, raw_ifaces in objects.items():
                    if isinstance(obj_path, str) and isinstance(raw_ifaces, dict):
                        target[obj_path] = {
                            str(k): dict(v)
                            for k, v in raw_ifaces.items()
                            if isinstance(v, dict)
                        }
            self._recompute_and_notify()

        try:
            bus.call(
                bus_name,
                manager_path,
                _OBJECT_MANAGER_IFACE,
                "GetManagedObjects",
                None,
                None,
                call_flags,
                -1,
                None,
                _on_managed_objects,
            )
        except Exception as exc:
            _LOGGER.debug("Failed invoking %s GetManagedObjects: %s", bus_name, exc)
            target = self._target_objects(kind)
            target.clear()
            self._recompute_and_notify()

    def _target_objects(self, kind: str) -> dict[str, dict[str, dict[str, Any]]]:
        return self._telephony_objects if kind == "session" else self._bluez_objects

    def _relevant_ifaces(self, kind: str) -> frozenset[str]:
        if kind == "session":
            return frozenset({PIPEWIRE_AG_IFACE, PIPEWIRE_AG_TRANSPORT_IFACE})
        return frozenset({BLUEZ_DEVICE_IFACE})

    def _handle_interfaces_added(self, kind: str, parameters: Any) -> None:
        unpacked = _unpack_value(parameters)
        if not isinstance(unpacked, (tuple, list)) or len(unpacked) < 2:
            return
        object_path, raw_ifaces = unpacked[0], unpacked[1]
        if not isinstance(object_path, str) or not isinstance(raw_ifaces, dict):
            return
        target = self._target_objects(kind)
        existing = target.setdefault(object_path, {})
        for iface_name, props in raw_ifaces.items():
            if isinstance(iface_name, str) and isinstance(props, dict):
                existing[iface_name] = dict(props)
        self._recompute_and_notify()

    def _handle_interfaces_removed(self, kind: str, parameters: Any) -> None:
        unpacked = _unpack_value(parameters)
        if not isinstance(unpacked, (tuple, list)) or len(unpacked) < 2:
            return
        object_path, iface_names = unpacked[0], unpacked[1]
        if not isinstance(object_path, str):
            return
        target = self._target_objects(kind)
        existing = target.get(object_path)
        if existing is None:
            return
        if isinstance(iface_names, (list, tuple, set)):
            for iface_name in iface_names:
                existing.pop(iface_name, None)
        if not existing:
            target.pop(object_path, None)
        self._recompute_and_notify()

    def _handle_properties_changed(self, kind: str, object_path: str, parameters: Any) -> None:
        unpacked = _unpack_value(parameters)
        if not isinstance(unpacked, (tuple, list)) or len(unpacked) < 3:
            return
        iface_name, changed_props, invalidated_props = unpacked[0], unpacked[1], unpacked[2]
        if iface_name not in self._relevant_ifaces(kind):
            return
        target = self._target_objects(kind)
        ifaces = target.get(object_path)
        if ifaces is None:
            return
        props = ifaces.get(iface_name)
        if props is None:
            return
        if isinstance(changed_props, dict):
            props.update(changed_props)
        if isinstance(invalidated_props, (list, tuple, set)):
            for key in invalidated_props:
                props.pop(key, None)
        self._recompute_and_notify()

    def _recompute_and_notify(self) -> None:
        new_status = resolve_hfp_status(
            self._telephony_objects,
            self._bluez_objects,
            preferred_device_name=self._preferred_device_name,
        )
        if new_status != self._status:
            self._status = new_status
            if self._on_status_changed is not None:
                self._on_status_changed(new_status)

    def _make_send_tones_variant(self, digit: str) -> Any:
        try:
            from gi.repository import GLib

            return GLib.Variant("(s)", (digit,))
        except ImportError:
            if self._session_bus_injected:
                return _StringTupleVariant(digit)
            raise

    def send_dtmf(
        self,
        digit: str,
        on_result: Callable[[bool, str], None] | None = None,
    ) -> bool:
        """Send a single DTMF tone asynchronously via PipeWire `AudioGateway1.SendTones`."""
        if not isinstance(digit, str) or len(digit) != 1 or digit not in CALL_DTMF_DIGITS:
            if on_result is not None:
                on_result(False, "invalid_digit")
            return False

        status = self._status
        if not status.dtmf_supported or not status.gateway_path:
            if on_result is not None:
                on_result(False, "hfp_unavailable")
            return False

        bus = self._session_bus
        if bus is None:
            if on_result is not None:
                on_result(False, "dbus_unavailable")
            return False

        try:
            parameters = self._make_send_tones_variant(digit)
        except Exception as exc:
            if on_result is not None:
                on_result(False, str(exc) or "variant_error")
            return False

        call_flags: Any = 0
        if not self._session_bus_injected:
            try:
                from gi.repository import Gio

                call_flags = Gio.DBusCallFlags.NONE
            except Exception:
                call_flags = 0

        def _on_done(conn: Any, result: Any) -> None:
            try:
                conn.call_finish(result)
            except Exception as exc:
                _LOGGER.debug("PipeWire SendTones(%r) failed: %s", digit, exc)
                if on_result is not None:
                    on_result(False, str(exc) or "dbus_error")
                return
            if on_result is not None:
                on_result(True, "ok")

        try:
            bus.call(
                PIPEWIRE_TELEPHONY_BUS_NAME,
                status.gateway_path,
                PIPEWIRE_AG_IFACE,
                "SendTones",
                parameters,
                None,
                call_flags,
                -1,
                None,
                _on_done,
            )
        except Exception as exc:
            _LOGGER.debug("PipeWire SendTones(%r) dispatch error: %s", digit, exc)
            if on_result is not None:
                on_result(False, str(exc) or "dbus_error")
            return False
        return True
