"""Avahi mDNS/DNS-SD publisher using pure Gio.DBus (org.freedesktop.Avahi)."""

from __future__ import annotations

import logging
from typing import Any

from gi.repository import Gio, GLib

logger = logging.getLogger(__name__)

AVAHI_BUS_NAME = "org.freedesktop.Avahi"
AVAHI_SERVER_IFACE = "org.freedesktop.Avahi.Server"
AVAHI_ENTRY_GROUP_IFACE = "org.freedesktop.Avahi.EntryGroup"
AVAHI_IF_UNSPEC = -1
AVAHI_PROTO_INET = 0
AVAHI_PROTO_UNSPEC = -1
AVAHI_ENTRY_GROUP_COLLISION = 3
SERVICE_TYPE = "_phonelink._tcp"


class AvahiPublisher:
    """Publishes `_phonelink._tcp` via `org.freedesktop.Avahi` over the system Gio.DBus."""

    def __init__(
        self,
        service_name: str,
        port: int,
        txt_records: list[bytes],
        *,
        bus: Any = None,
    ) -> None:
        self._service_name = service_name
        self._current_name = service_name
        self._port = int(port)
        self._txt_records = list(txt_records)
        self._bus: Any = bus
        self._group_path: str | None = None
        self._signal_sub_id: int | None = None

    def _get_bus(self) -> Any:
        if self._bus is None:
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        return self._bus

    def _register_service(self) -> None:
        assert self._group_path is not None
        bus = self._get_bus()
        txt_bytes = [list(rec) for rec in self._txt_records]
        params = GLib.Variant(
            "(iiussssqaay)",
            (
                AVAHI_IF_UNSPEC,
                AVAHI_PROTO_INET,
                0,
                self._current_name,
                SERVICE_TYPE,
                "",
                "",
                self._port,
                txt_bytes,
            ),
        )
        bus.call_sync(
            AVAHI_BUS_NAME,
            self._group_path,
            AVAHI_ENTRY_GROUP_IFACE,
            "AddService",
            params,
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
        )
        bus.call_sync(
            AVAHI_BUS_NAME,
            self._group_path,
            AVAHI_ENTRY_GROUP_IFACE,
            "Commit",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
        )

    def _on_state_changed(
        self,
        connection: Any,
        sender_name: str | None,
        object_path: str,
        interface_name: str,
        signal_name: str,
        parameters: Any,
    ) -> None:
        if self._group_path is None:
            return
        state, _error = parameters.unpack()
        if state != AVAHI_ENTRY_GROUP_COLLISION:
            return

        bus = self._get_bus()
        try:
            bus.call_sync(
                AVAHI_BUS_NAME,
                self._group_path,
                AVAHI_ENTRY_GROUP_IFACE,
                "Reset",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
            alt_reply = bus.call_sync(
                AVAHI_BUS_NAME,
                "/",
                AVAHI_SERVER_IFACE,
                "GetAlternativeServiceName",
                GLib.Variant("(s)", (self._current_name,)),
                GLib.VariantType("(s)"),
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
            self._current_name = str(alt_reply.unpack()[0])
            self._register_service()
        except Exception:
            logger.exception("Failed to resolve Avahi service name collision")

    def start(self) -> None:
        """Create an Avahi EntryGroup, subscribe to `StateChanged`, and commit the service."""
        if self._group_path is not None:
            return

        bus = self._get_bus()
        reply = bus.call_sync(
            AVAHI_BUS_NAME,
            "/",
            AVAHI_SERVER_IFACE,
            "EntryGroupNew",
            None,
            GLib.VariantType("(o)"),
            Gio.DBusCallFlags.NONE,
            -1,
            None,
        )
        self._group_path = str(reply.unpack()[0])
        self._current_name = self._service_name

        try:
            self._signal_sub_id = bus.signal_subscribe(
                AVAHI_BUS_NAME,
                AVAHI_ENTRY_GROUP_IFACE,
                "StateChanged",
                self._group_path,
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_state_changed,
            )
            self._register_service()
        except Exception:
            self.stop()
            raise

    def stop(self) -> None:
        """Unsubscribe from Avahi signals and free the EntryGroup."""
        bus = self._bus
        if bus is not None and self._signal_sub_id is not None:
            try:
                bus.signal_unsubscribe(self._signal_sub_id)
            except Exception:
                pass
            self._signal_sub_id = None

        if bus is not None and self._group_path is not None:
            try:
                bus.call_sync(
                    AVAHI_BUS_NAME,
                    self._group_path,
                    AVAHI_ENTRY_GROUP_IFACE,
                    "Free",
                    None,
                    None,
                    Gio.DBusCallFlags.NONE,
                    -1,
                    None,
                )
            except Exception:
                pass
            self._group_path = None
