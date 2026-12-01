"""systemd-logind PrepareForSleep monitor via Gio.DBus."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from gi.repository import Gio

LOGIN1_BUS_NAME = "org.freedesktop.login1"
LOGIN1_OBJECT_PATH = "/org/freedesktop/login1"
LOGIN1_MANAGER_IFACE = "org.freedesktop.login1.Manager"
PREPARE_FOR_SLEEP_SIGNAL = "PrepareForSleep"


class SleepMonitor:
    """Listens to `org.freedesktop.login1.Manager.PrepareForSleep` and dispatches onto an asyncio loop."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        on_sleep_or_wake: Callable[[bool], Awaitable[None]],
        *,
        bus: Any = None,
    ) -> None:
        self._loop = loop
        self._on_sleep_or_wake = on_sleep_or_wake
        self._bus: Any = bus
        self._sub_id: int | None = None

    def _on_signal(
        self,
        connection: Any,
        sender_name: str | None,
        object_path: str,
        interface_name: str,
        signal_name: str,
        parameters: Any,
    ) -> None:
        going_to_sleep = bool(parameters.unpack()[0])
        asyncio.run_coroutine_threadsafe(self._on_sleep_or_wake(going_to_sleep), self._loop)

    def start(self) -> None:
        """Subscribe to `PrepareForSleep` on the system D-Bus."""
        if self._sub_id is not None:
            return
        if self._bus is None:
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self._sub_id = self._bus.signal_subscribe(
            LOGIN1_BUS_NAME,
            LOGIN1_MANAGER_IFACE,
            PREPARE_FOR_SLEEP_SIGNAL,
            LOGIN1_OBJECT_PATH,
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_signal,
        )

    def stop(self) -> None:
        """Unsubscribe from `PrepareForSleep`."""
        if self._bus is not None and self._sub_id is not None:
            self._bus.signal_unsubscribe(self._sub_id)
            self._sub_id = None
