"""PhoneLink desktop GTK4/Libadwaita application and background networking lifecycle."""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import socket
import sys
import threading
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib

from phonelink.net.avahi import AvahiPublisher
from phonelink.net.server import ControlServer
from phonelink.net.sleep_monitor import SleepMonitor
from phonelink.security.identity import DeviceIdentity, TrustStore, load_or_create_identity
from phonelink.security.pairing import PairingSession, list_candidate_lan_ips
from phonelink.ui.pairing_window import PairingWindow

logger = logging.getLogger(__name__)

APP_ID = "dev.phonelink.Desktop"
DEFAULT_PORT = 54870
SHUTDOWN_TIMEOUT_SECONDS = 5.0
MANUAL_CONFIRM_TIMEOUT_SECONDS = 120.0


def build_avahi_txt_records(hostname: str, identity: DeviceIdentity) -> list[bytes]:
    """Build protocol-compliant Avahi TXT records for `_phonelink._tcp`."""
    return [
        b"v=1",
        f"host={hostname}".encode("utf-8"),
        f"fp={identity.sha256_hex[:16]}".encode("utf-8"),
    ]


def resolve_future_threadsafe(
    loop: asyncio.AbstractEventLoop,
    future: asyncio.Future[Any],
    value: Any,
) -> None:
    """Safely resolve `future` on `loop` from another thread without TOCTOU or closed-loop races."""

    def _set() -> None:
        if not future.done():
            future.set_result(value)

    try:
        loop.call_soon_threadsafe(_set)
    except RuntimeError:
        pass


class PhoneLinkApp(Adw.Application):
    """Single-instance GNOME/Wayland application hosting the TLS 1.3 PhoneLink daemon."""

    def __init__(
        self,
        *,
        config_dir: Path | None = None,
        port: int = DEFAULT_PORT,
    ) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self._config_dir = config_dir or (Path(GLib.get_user_config_dir()) / "phonelink")
        self._port = int(port)
        self._bound_port = self._port
        self._hostname = socket.gethostname()

        self._identity: DeviceIdentity | None = None
        self._trust_store: TrustStore | None = None
        self._pairing: PairingSession | None = None
        self._server: ControlServer | None = None
        self._avahi: AvahiPublisher | None = None
        self._sleep_monitor: SleepMonitor | None = None

        self._loop: asyncio.AbstractEventLoop | None = None
        self._net_thread: threading.Thread | None = None
        self._loop_ready = threading.Event()
        self._is_held = False

        self._window: PairingWindow | None = None
        self._connected = False
        self._connected_device_id: str | None = None
        self._device_names: dict[str, str] = {}

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)

        # Keep the background daemon alive when the window is hidden or started via D-Bus.
        self.hold()
        self._is_held = True

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", self._on_quit_action)
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Primary>q"])

        self._identity = load_or_create_identity(self._config_dir)
        self._trust_store = TrustStore(self._config_dir / "trusted_devices.json")
        self._pairing = PairingSession()

        for entry in self._trust_store.list_devices():
            dev_id = str(entry.get("device_id") or "").lower()
            name = str(entry.get("name") or "")
            if dev_id and name:
                self._device_names[dev_id] = name

        self._server = ControlServer(
            identity=self._identity,
            trust_store=self._trust_store,
            pairing=self._pairing,
            on_message=self._on_message,
            on_connection_change=self._on_connection_change,
            on_manual_confirm_request=self._on_manual_confirm_request,
            on_pairing_complete=self._on_pairing_complete,
            host_name=self._hostname,
        )

        self._start_network_thread()

        assert self._loop is not None
        assert self._server is not None
        start_future = asyncio.run_coroutine_threadsafe(
            self._server.start(host="0.0.0.0", port=self._port),
            self._loop,
        )
        self._bound_port = start_future.result(timeout=SHUTDOWN_TIMEOUT_SECONDS)

        try:
            self._avahi = AvahiPublisher(
                service_name=self._hostname,
                port=self._bound_port,
                txt_records=build_avahi_txt_records(self._hostname, self._identity),
            )
            self._avahi.start()
        except Exception as exc:
            logger.warning("Avahi mDNS publishing unavailable: %s", exc)
            self._avahi = None

        try:
            self._sleep_monitor = SleepMonitor(
                loop=self._loop,
                on_sleep_or_wake=self._on_sleep_or_wake,
            )
            self._sleep_monitor.start()
        except Exception as exc:
            logger.warning("systemd-logind PrepareForSleep monitor unavailable: %s", exc)
            self._sleep_monitor = None

    def _start_network_thread(self) -> None:
        self._loop_ready.clear()

        def _thread_main() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._loop_ready.set()
            try:
                loop.run_forever()
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()

        self._net_thread = threading.Thread(
            target=_thread_main,
            name="phonelink-net",
            daemon=True,
        )
        self._net_thread.start()
        if not self._loop_ready.wait(timeout=SHUTDOWN_TIMEOUT_SECONDS):
            raise RuntimeError("Timed out starting PhoneLink asyncio event loop thread")

    def do_activate(self) -> None:
        if self._window is None:
            self._window = PairingWindow(
                application=self,
                on_refresh_pairing=self.refresh_pairing,
            )
            self._sync_window_status()
            self.refresh_pairing()
        self._window.present()

    def _on_quit_action(self, _action: Gio.SimpleAction, _param: Any) -> None:
        if self._is_held:
            self._is_held = False
            self.release()
        self.quit()

    async def _refresh_pairing_on_loop(self) -> None:
        """Mutate `PairingSession` on the asyncio thread and marshal UI updates back to GLib."""
        if self._identity is None or self._pairing is None or self._trust_store is None:
            return

        ips = list_candidate_lan_ips()
        if not ips:
            self._pairing.cancel()
            bundle = None
        else:
            bundle = self._pairing.start(
                identity=self._identity,
                port=self._bound_port,
                host=self._hostname,
                ips=ips,
            )

        devices = self._trust_store.list_devices()

        def _apply_ui() -> bool:
            if self._window is not None:
                self._window.set_no_lan_warning(not ips)
                self._window.set_pairing_bundle(bundle, ips, self._bound_port)
                self._window.set_paired_devices(devices)
            return False

        GLib.idle_add(_apply_ui)

    def refresh_pairing(self) -> None:
        """Schedule a pairing bundle refresh on the asyncio thread."""
        if self._loop is None or not self._loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._refresh_pairing_on_loop(), self._loop)
        except RuntimeError:
            pass

    def _resolve_device_label(self, device_id: str | None) -> str | None:
        if not device_id:
            return None
        key = device_id.lower()
        if key in self._device_names:
            return self._device_names[key]
        if self._trust_store is not None:
            for entry in self._trust_store.list_devices():
                if str(entry.get("device_id") or "").lower() == key:
                    name = str(entry.get("name") or "")
                    if name:
                        self._device_names[key] = name
                        return name
        return device_id[:12]

    def _sync_window_status(self) -> bool:
        if self._window is not None:
            label = self._resolve_device_label(self._connected_device_id)
            self._window.set_connection_status(self._connected, label)
            if self._trust_store is not None:
                self._window.set_paired_devices(self._trust_store.list_devices())
        return False

    async def _on_message(self, message: dict) -> None:
        if message.get("type") == "hello":
            payload = message.get("payload") or {}
            dev_id = payload.get("device_id")
            dev_name = payload.get("device_name")
            if isinstance(dev_id, str) and isinstance(dev_name, str) and dev_name.strip():
                self._device_names[dev_id.lower()] = dev_name.strip()
                GLib.idle_add(self._sync_window_status)

    async def _on_connection_change(self, connected: bool, device_id: str | None) -> None:
        self._connected = connected
        self._connected_device_id = device_id if connected else None
        GLib.idle_add(self._sync_window_status)

    async def _on_pairing_complete(self) -> None:
        GLib.idle_add(self._on_pairing_consumed)

    def _on_pairing_consumed(self) -> bool:
        if self._window is not None:
            if self._trust_store is not None:
                self._window.set_paired_devices(self._trust_store.list_devices())
            self._window.mark_pairing_code_used()
        return False

    async def _on_manual_confirm_request(
        self,
        device_id: str,
        device_name: str,
        sas_code: str,
    ) -> bool:
        loop = asyncio.get_running_loop()
        decision_future: asyncio.Future[bool] = loop.create_future()

        def _deliver_decision(approved: bool) -> None:
            resolve_future_threadsafe(loop, decision_future, approved)

        def _present_dialog() -> bool:
            if self._window is None:
                self.do_activate()
            assert self._window is not None
            self._window.present()
            self._window.prompt_manual_confirm(
                device_id=device_id,
                device_name=device_name,
                sas_code=sas_code,
                on_decision=_deliver_decision,
            )
            return False

        GLib.idle_add(_present_dialog)

        try:
            approved = await asyncio.wait_for(
                decision_future,
                timeout=MANUAL_CONFIRM_TIMEOUT_SECONDS,
            )
        except (asyncio.TimeoutError, asyncio.CancelledError):
            approved = False

        if approved:
            GLib.idle_add(self._sync_window_status)
        return approved

    async def _on_sleep_or_wake(self, _going_to_sleep: bool) -> None:
        if self._server is not None:
            await self._server.reset_connections()

    def send_message_threadsafe(
        self,
        message: dict,
        *,
        channel: str = "control",
        device_id: str | None = None,
    ) -> concurrent.futures.Future[None]:
        """Dispatch a control message from the GTK thread onto the asyncio networking loop."""
        if self._loop is None or self._server is None:
            raise RuntimeError("PhoneLink networking loop is not running")
        return asyncio.run_coroutine_threadsafe(
            self._server.send(message, channel=channel, device_id=device_id),
            self._loop,
        )

    def do_shutdown(self) -> None:
        if self._sleep_monitor is not None:
            try:
                self._sleep_monitor.stop()
            except Exception:
                logger.exception("Error stopping SleepMonitor")
            self._sleep_monitor = None

        if self._avahi is not None:
            try:
                self._avahi.stop()
            except Exception:
                logger.exception("Error stopping AvahiPublisher")
            self._avahi = None

        if self._loop is not None and self._loop.is_running():
            if self._server is not None:
                stop_future = asyncio.run_coroutine_threadsafe(
                    self._server.stop(),
                    self._loop,
                )
                try:
                    stop_future.result(timeout=SHUTDOWN_TIMEOUT_SECONDS)
                except Exception:
                    logger.warning("Timed out or failed while stopping ControlServer")
            self._loop.call_soon_threadsafe(self._loop.stop)

        if self._net_thread is not None:
            self._net_thread.join(timeout=SHUTDOWN_TIMEOUT_SECONDS)
            self._net_thread = None

        Adw.Application.do_shutdown(self)


def main(argv: list[str] | None = None) -> int:
    """Launch the PhoneLink GTK4/Libadwaita desktop application."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = PhoneLinkApp()
    return int(app.run(sys.argv if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
