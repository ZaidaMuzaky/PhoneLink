"""PhoneLink desktop GTK4/Libadwaita application and background networking lifecycle."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import shutil
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib

from phonelink.calls.bluetooth_hfp import BluetoothHfpMonitor, HfpAudioStatus
from phonelink.clipboard.loop_guard import ClipboardLoopGuard, detect_image_mime
from phonelink.clipboard.manager import DesktopClipboardManager
from phonelink.desktop_integration.autostart import AutostartManager
from phonelink.desktop_integration.notifications import GnomeNotificationBridge
from phonelink.media.video_pipeline import VideoPipeline
from phonelink.net.avahi import AvahiPublisher
from phonelink.net.server import ControlServer
from phonelink.net.sleep_monitor import SleepMonitor
from phonelink.photos.cache import PhotoDiskCache
from phonelink.protocol.framing import ProtocolError
from phonelink.protocol.media_framing import MediaPacket
from phonelink.security.identity import DeviceIdentity, TrustStore, load_or_create_identity
from phonelink.security.pairing import PairingSession, list_candidate_lan_ips
from phonelink.state.models import (
    CLIPBOARD_IMAGE_MIME_TYPES,
    CONTACTS_SEARCH_QUERY_MAX_CHARS,
    MAX_CLIPBOARD_IMAGE_BYTES,
    PHASE2_PLAN1_MESSAGE_TYPES,
    PHASE2_PLAN2_MESSAGE_TYPES,
    PHASE2_PLAN3_MESSAGE_TYPES,
    PHASE3_PLAN1_MESSAGE_TYPES,
    PHASE3_PLAN2_MESSAGE_TYPES,
    PHOTO_THUMB_MAX_IDS,
    PLAN2_MESSAGE_TYPES,
    PLAN3_MESSAGE_TYPES,
    PhotoItem,
    SmsSendResult,
    TransferOffer,
    build_call_action,
    build_call_log_request,
    build_contacts_search_request,
    build_media_action,
    build_notification_dismiss,
    build_notification_filter_update,
    build_notification_reply,
    build_photo_download_request,
    build_photo_thumbnail_request,
    build_photos_list_request,
    build_quick_toggle,
    build_request_keyframe,
    build_screen_start,
    build_screen_stop,
    build_sms_messages_request,
    build_sms_send_request,
    build_sms_threads_request,
    parse_call_action_result,
    parse_call_log_response,
    parse_contacts_search_response,
    parse_photo_thumbnail_response,
    parse_photos_list_response,
    parse_sms_messages_response,
    parse_sms_send_result,
    parse_sms_threads_response,
)
from phonelink.state.store import PhoneStateStore, StoreEvents
from phonelink.transfer.manager import TransferManager, TransferRecord
from phonelink.transfer.naming import sanitize_filename
from phonelink.ui.main_window import MainWindow
from phonelink.ui.pairing_window import PairingWindow
from phonelink.ui.theme import install_theme

logger = logging.getLogger(__name__)

APP_ID = "dev.phonelink.Desktop"
DEFAULT_PORT = 54870
SHUTDOWN_TIMEOUT_SECONDS = 5.0
MANUAL_CONFIRM_TIMEOUT_SECONDS = 120.0


def _default_downloads_dir() -> Path:
    """Resolve the user's Downloads/PhoneLink directory via GLib with a home fallback."""
    get_dir = getattr(GLib, "get_user_special_dir", None)
    user_dirs = getattr(GLib, "UserDirectory", None)
    base = None
    if callable(get_dir) and user_dirs is not None:
        base = get_dir(user_dirs.DIRECTORY_DOWNLOAD)
    return Path(base or (Path.home() / "Downloads")) / "PhoneLink"


def _default_photos_cache_dir() -> Path:
    """Resolve the user's cache/phonelink/photos directory via GLib with a home fallback."""
    get_dir = getattr(GLib, "get_user_cache_dir", None)
    base = get_dir() if callable(get_dir) else None
    return Path(base or (Path.home() / ".cache")) / "phonelink" / "photos"


def _save_photo_to_path(src: Path, dest: Path) -> bool:
    """Copy a cached photo file to `dest`, returning True on success."""
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return True
    except OSError as exc:
        logger.warning("Failed to save photo %s to %s: %s", src, dest, exc)
        return False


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
        autostart_dir: Path | None = None,
        downloads_dir: Path | None = None,
        photos_cache_dir: Path | None = None,
    ) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self._config_dir = config_dir or (Path(GLib.get_user_config_dir()) / "phonelink")
        self._downloads_dir = (
            Path(downloads_dir) if downloads_dir is not None else _default_downloads_dir()
        )
        self._photos_cache_dir = (
            Path(photos_cache_dir)
            if photos_cache_dir is not None
            else _default_photos_cache_dir()
        )
        self._photo_cache = PhotoDiskCache(self._photos_cache_dir)
        self._photo_download_lock = threading.Lock()
        self._photo_download_by_photo_id: dict[str, str] = {}
        self._photo_download_by_tid: dict[str, str] = {}
        self._pending_copy_photo_ids: set[str] = set()
        self._pending_save_photo_ids: set[str] = set()
        self._in_flight_thumb_ids: set[str] = set()
        self._failed_thumb_ids: set[str] = set()
        self._photos_append_next: bool = False
        self._photos_refresh_timer_id: int | None = None
        self._sms_threads_append_next: bool = False
        self._sms_threads_fetching: bool = False
        self._sms_messages_append_next: set[str] = set()
        self._sms_refresh_timer_id: int | None = None
        self._contacts_search_timer_id: int | None = None
        self._pending_contacts_query: str = ""
        self._call_log_append_next: bool = False
        self._call_log_fetching: bool = False
        self._calls_refresh_timer_id: int | None = None
        self._bt_hfp = BluetoothHfpMonitor(on_status_changed=self._on_bt_hfp_status_changed)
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

        self._store = PhoneStateStore()
        self._notifications = GnomeNotificationBridge(self)
        self._autostart = AutostartManager(autostart_dir=autostart_dir)
        self._transfer_manager = TransferManager(
            downloads_dir=self._downloads_dir,
            send_control=self._send_control_async,
            on_update=self._on_transfer_update,
            on_completed=self._on_transfer_completed,
            on_offer_rejected=self._on_transfer_offer_rejected,
        )
        self._transfer_manager.register_purpose_handler(
            "photo",
            prepare_target=self._prepare_photo_target,
            on_committed=self._on_photo_committed,
            on_cleanup=self._on_photo_cleanup,
        )
        self._clipboard_loop_guard = ClipboardLoopGuard()
        self._clipboard_manager = DesktopClipboardManager(
            transfer_manager=self._transfer_manager,
            loop_guard=self._clipboard_loop_guard,
            send_control=self._send_control_async,
            store=self._store,
            on_status_toast=self._on_clipboard_toast,
            schedule_main=self._schedule_on_main,
            schedule_async=self._schedule_on_loop,
            is_window_active=self._is_main_window_active,
        )
        self._store.subscribe(self._on_store_clipboard_event)

        self._window: PairingWindow | None = None
        self._main_window: MainWindow | None = None
        self._video_pipeline: VideoPipeline | None = None
        self._media_connected = False
        self._connected = False
        self._connected_device_id: str | None = None
        self._device_names: dict[str, str] = {}

    def _register_actions(self) -> None:
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", self._on_quit_action)
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Primary>q"])

        pair_action = Gio.SimpleAction.new("pair", None)
        pair_action.connect("activate", lambda _a, _p: self._open_pairing_window())
        self.add_action(pair_action)

        send_clipboard_action = Gio.SimpleAction.new("send-clipboard", None)
        send_clipboard_action.connect("activate", lambda _a, _p: self._on_send_clipboard_from_ui())
        self.add_action(send_clipboard_action)
        self.set_accels_for_action("app.send-clipboard", ["<Primary><Shift>v"])

        filter_action = Gio.SimpleAction.new("notification-filter", None)
        filter_action.connect("activate", self._on_notification_filter_action)
        self.add_action(filter_action)

        autostart_action = Gio.SimpleAction.new_stateful(
            "autostart",
            None,
            GLib.Variant.new_boolean(self._autostart.is_enabled()),
        )
        autostart_action.connect("change-state", self._on_autostart_change_state)
        self.add_action(autostart_action)

        str_type = GLib.VariantType.new("s")

        dismiss_action = Gio.SimpleAction.new("dismiss-notification", str_type)
        dismiss_action.connect("activate", self._on_dismiss_notification_action)
        self.add_action(dismiss_action)

        reply_action = Gio.SimpleAction.new("reply-notification", str_type)
        reply_action.connect("activate", self._on_reply_notification_action)
        self.add_action(reply_action)

        focus_action = Gio.SimpleAction.new("focus-notification", str_type)
        focus_action.connect("activate", self._on_focus_notification_action)
        self.add_action(focus_action)

        focus_sms_action = Gio.SimpleAction.new("focus-sms-thread", str_type)
        focus_sms_action.connect("activate", self._on_focus_sms_thread_action)
        self.add_action(focus_sms_action)

        focus_calls_action = Gio.SimpleAction.new("focus-calls", None)
        focus_calls_action.connect("activate", self._on_focus_calls_action)
        self.add_action(focus_calls_action)

        call_answer_action = Gio.SimpleAction.new("call-answer", None)
        call_answer_action.connect(
            "activate",
            lambda _a, _p: self._on_call_action_from_ui("answer", "", "", -1),
        )
        self.add_action(call_answer_action)

        call_decline_action = Gio.SimpleAction.new("call-decline", None)
        call_decline_action.connect(
            "activate",
            lambda _a, _p: self._on_call_action_from_ui("decline", "", "", -1),
        )
        self.add_action(call_decline_action)

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        try:
            install_theme()
        except Exception as exc:
            logger.debug("Desktop theme unavailable: %s", exc)

        # Keep the background daemon alive when the window is hidden or started via D-Bus.
        self.hold()
        self._is_held = True

        self._register_actions()
        self._photo_cache.cleanup_part_files()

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
            on_media_frame=self._on_media_frame,
            on_media_connection_change=self._on_media_connection_change,
            on_transfer_connected=self._on_transfer_connected,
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

        try:
            self._bt_hfp.start()
        except Exception as exc:
            logger.warning("Bluetooth HFP monitor unavailable: %s", exc)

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

    def _ensure_main_window(self) -> MainWindow:
        if self._main_window is None:
            self._main_window = MainWindow(
                application=self,
                on_quick_toggle=self._on_quick_toggle_from_ui,
                on_media_action=self._on_media_action_from_ui,
                on_dismiss_notification=self._on_dismiss_notification,
                on_reply_notification=self._on_reply_notification,
                on_clear_all_notifications=self._on_clear_all_notifications,
                on_open_filter=lambda: self.activate_action("notification-filter", None),
                on_open_pairing=self._open_pairing_window,
                on_screen_start=self._on_screen_start_from_ui,
                on_screen_stop=self._on_screen_stop_from_ui,
                on_input_event=self._on_input_event_from_ui,
                on_window_hidden=self._on_window_hidden,
                on_send_files=self._on_send_files_from_ui,
                on_cancel_transfer=self._on_cancel_transfer_from_ui,
                on_clear_finished_transfers=self._on_clear_finished_transfers_from_ui,
                on_open_downloads=self._on_open_downloads_from_ui,
                on_send_clipboard=self._on_send_clipboard_from_ui,
                on_copy_latest_clipboard=self._on_copy_latest_clipboard_from_ui,
                on_toggle_auto_clipboard_sync=self._on_toggle_auto_clipboard_sync_from_ui,
                on_window_focused=self._on_window_focused_from_ui,
                on_tab_changed=self._on_tab_changed,
                on_photos_refresh=lambda: self._request_photos_page(cursor="", append=False),
                on_photos_load_more=self._on_photos_load_more,
                on_request_photo_thumbnails=self._on_request_photo_thumbnails,
                on_prefetch_photo=self._on_prefetch_photo,
                on_open_photo=self._on_open_photo,
                on_copy_photo=self._on_copy_photo,
                on_save_photo=self._on_save_photo,
                on_drag_unready_photo=self._on_drag_unready_photo,
                cached_photo_path_lookup=self._photo_cache.get,
                on_sms_refresh=lambda: self._request_sms_threads_page(cursor="", append=False),
                on_sms_load_more_threads=self._on_sms_load_more_threads,
                on_sms_select_thread=self._on_sms_select_thread,
                on_sms_load_more_messages=self._on_sms_load_more_messages,
                on_send_sms=self._on_send_sms_from_ui,
                on_search_contacts=self._on_search_contacts_from_ui,
                on_calls_refresh=lambda: self._request_call_log_page(cursor="", append=False),
                on_load_more_call_log=self._on_calls_load_more,
                on_call_action=self._on_call_action_from_ui,
                on_send_dtmf=self._on_send_dtmf_from_ui,
                on_search_calls_contacts=self._on_search_contacts_from_ui,
            )
            self._sync_main_window_all()
        return self._main_window

    def _ensure_pairing_window(self, *, refresh: bool = True) -> PairingWindow:
        if self._window is None:
            self._window = PairingWindow(
                application=self,
                on_refresh_pairing=self.refresh_pairing,
            )
        self._sync_window_status()
        if refresh:
            self.refresh_pairing()
        return self._window

    def _open_pairing_window(self) -> None:
        window = self._ensure_pairing_window(refresh=True)
        window.present()

    def do_activate(self) -> None:
        main_window = self._ensure_main_window()
        self._sync_main_window_all()
        main_window.present()
        if self._trust_store is not None and not self._trust_store.list_devices():
            self._open_pairing_window()

    def _on_quit_action(self, _action: Gio.SimpleAction, _param: Any) -> None:
        if self._is_held:
            self._is_held = False
            self.release()
        self.quit()

    def _on_notification_filter_action(self, _action: Gio.SimpleAction, _param: Any) -> None:
        main_window = self._ensure_main_window()
        main_window.present()
        main_window.present_filter_dialog(
            self._store.filter_state,
            self._store.get_icon_png,
            self._on_filter_updated_from_ui,
        )

    def _on_autostart_change_state(
        self,
        action: Gio.SimpleAction,
        value: GLib.Variant,
    ) -> None:
        enabled = self._autostart.set_enabled(bool(value.get_boolean()))
        action.set_state(GLib.Variant.new_boolean(enabled))

    def _on_dismiss_notification_action(
        self,
        _action: Gio.SimpleAction,
        param: GLib.Variant | None,
    ) -> None:
        if param is not None:
            self._on_dismiss_notification(param.get_string())

    def _focus_notifications_page(self, main_window: Any) -> None:
        if hasattr(main_window, "focus_notifications_tab"):
            main_window.focus_notifications_tab()
        elif hasattr(main_window, "set_visible_tab"):
            main_window.set_visible_tab("notifications")
        elif hasattr(main_window, "_view_stack"):
            main_window._view_stack.set_visible_child_name("notifications")

    def _on_reply_notification_action(
        self,
        _action: Gio.SimpleAction,
        param: GLib.Variant | None,
    ) -> None:
        main_window = self._ensure_main_window()
        self._focus_notifications_page(main_window)
        main_window.present()
        if param is not None:
            main_window.focus_notification_reply(param.get_string())

    def _on_focus_notification_action(
        self,
        _action: Gio.SimpleAction,
        _param: GLib.Variant | None,
    ) -> None:
        main_window = self._ensure_main_window()
        self._focus_notifications_page(main_window)
        main_window.present()

    def _on_focus_sms_thread_action(
        self,
        _action: Gio.SimpleAction | None,
        param: GLib.Variant | None,
    ) -> None:
        main_window = self._ensure_main_window()
        main_window.present()
        if hasattr(main_window, "set_visible_tab"):
            main_window.set_visible_tab("messages")
        elif hasattr(main_window, "_view_stack"):
            main_window._view_stack.set_visible_child_name("messages")
        if self._connected and not self._store.sms_loaded and not self._sms_threads_fetching:
            self._request_sms_threads_page(cursor="", append=False)
        thread_id = param.get_string() if param is not None else ""
        if not thread_id:
            return
        mark_events = self._store.mark_sms_thread_read(thread_id)
        self._apply_store_events(mark_events)
        self._notifications.withdraw_sms(thread_id)
        main_window.select_and_focus_sms_thread(thread_id)

    def _on_focus_calls_action(
        self,
        _action: Gio.SimpleAction | None,
        _param: Any,
    ) -> None:
        main_window = self._ensure_main_window()
        main_window.present()
        main_window.focus_calls_tab()
        if self._connected and not self._store.call_log_loaded and not self._call_log_fetching:
            self._request_call_log_page(cursor="", append=False)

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

    def _sync_main_window_connection(self) -> None:
        if self._main_window is None:
            return
        devices = self._trust_store.list_devices() if self._trust_store is not None else []
        has_paired = bool(devices)
        if self._connected:
            label = self._resolve_device_label(self._connected_device_id)
        elif len(devices) == 1:
            dev_id = str(devices[0].get("device_id") or "").lower()
            label = self._device_names.get(dev_id) or str(devices[0].get("name") or "") or None
        else:
            label = None
        self._main_window.set_connection_status(
            self._connected,
            label,
            has_paired_devices=has_paired,
        )

    def _sync_main_window_all(self) -> None:
        if self._main_window is None:
            return
        self._sync_main_window_connection()
        if self._connected:
            self._main_window.set_device_status(self._store.device_status)
            self._main_window.set_lock_state(self._store.lock_state)
        else:
            self._main_window.set_device_status(None)
            self._main_window.set_lock_state(None)
        self._main_window.set_media_metadata(self._store.media_metadata)
        self._main_window.set_notifications(
            self._store.notifications,
            self._store.get_icon_png,
            connected=self._connected,
        )
        self._main_window.update_filter_dialog_if_open(
            self._store.filter_state,
            self._store.get_icon_png,
        )
        self._main_window.set_screen_config(self._store.screen_config)
        self._main_window.set_transfers(self._store.transfers)
        self._main_window.set_clipboard_state(
            self._store.clipboard_state,
            auto_sync=self._store.auto_clipboard_sync,
        )
        self._sync_main_window_photos()
        self._sync_main_window_sms_threads()
        self._main_window.set_bt_hfp_status(self._store.bt_hfp_status)
        self._main_window.set_call_state(self._store.call_state)
        self._sync_main_window_call_log()
        self._main_window.set_calls_sims(self._store.sms_sims)
        if self._video_pipeline is not None and self._video_pipeline.is_running:
            self._main_window.set_screen_paintable(self._video_pipeline.paintable)

    def _resolve_known_device_name(self, device_id: str | None) -> str:
        if not device_id:
            return ""
        key = device_id.lower()
        name = self._device_names.get(key, "")
        if name:
            return name
        if self._trust_store is not None:
            for entry in self._trust_store.list_devices():
                if str(entry.get("device_id") or "").lower() == key:
                    entry_name = str(entry.get("name") or "")
                    if entry_name:
                        self._device_names[key] = entry_name
                        return entry_name
        return ""

    def _sync_window_status(self) -> bool:
        if self._connected:
            preferred = self._resolve_known_device_name(self._connected_device_id)
            if preferred:
                self._bt_hfp.set_preferred_device_name(preferred)
        if self._window is not None:
            label = self._resolve_device_label(self._connected_device_id)
            self._window.set_connection_status(self._connected, label)
            if self._trust_store is not None:
                self._window.set_paired_devices(self._trust_store.list_devices())
        self._sync_main_window_connection()
        return False

    def _apply_store_events(self, events: StoreEvents) -> None:
        if events.withdrawn_keys:
            self._notifications.withdraw_many(events.withdrawn_keys)
        if events.popup_notification is not None:
            icon_png = self._store.get_icon_png(events.popup_notification.package_name)
            self._notifications.send(events.popup_notification, icon_png)
        if events.incoming_sms is not None:
            if not self._is_viewing_sms_thread(events.incoming_sms.thread_id):
                self._notifications.send_sms(events.incoming_sms)
        if events.withdraw_call_alert:
            self._notifications.withdraw_incoming_call()
        if events.incoming_call_alert is not None:
            self._notifications.send_incoming_call(events.incoming_call_alert)

        if self._main_window is None:
            return

        if events.status_changed:
            self._main_window.set_device_status(self._store.device_status)
        if events.lock_changed:
            self._main_window.set_lock_state(self._store.lock_state)
        if events.media_changed:
            self._main_window.set_media_metadata(self._store.media_metadata)
        if events.notifications_changed:
            self._main_window.set_notifications(
                self._store.notifications,
                self._store.get_icon_png,
                connected=self._connected,
            )
        if events.apps_changed:
            self._main_window.update_filter_dialog_if_open(
                self._store.filter_state,
                self._store.get_icon_png,
            )
        if events.screen_changed:
            self._main_window.set_screen_config(self._store.screen_config)
            if self._store.screen_config.active:
                self._ensure_video_pipeline_started()
            elif self._store.screen_config.state in ("idle", "stopped", "error"):
                self._stop_video_pipeline()
        if events.clipboard_changed:
            self._main_window.set_clipboard_state(
                self._store.clipboard_state,
                auto_sync=self._store.auto_clipboard_sync,
            )
        if events.photos_changed:
            self._sync_main_window_photos()
        if events.photo_thumbnail_ready is not None:
            pid = events.photo_thumbnail_ready
            self._main_window.update_photo_thumbnail(pid, self._store.get_photo_thumbnail(pid))
        if events.photos_refresh_needed:
            self._schedule_photos_refresh()
        if events.sms_threads_changed:
            self._sync_main_window_sms_threads()
        if events.sms_messages_changed is not None:
            tid = events.sms_messages_changed
            _next_cursor, has_more = self._store.get_sms_messages_meta(tid)
            self._main_window.set_sms_messages(
                tid,
                self._store.get_sms_messages(tid),
                has_more=has_more,
            )
        if events.contacts_changed:
            self._main_window.set_contacts(
                self._store.contacts,
                permission_granted=self._store.contacts_permission_granted,
            )
            self._main_window.set_calls_contacts(
                self._store.contacts,
                permission_granted=self._store.contacts_permission_granted,
            )
        if events.sms_refresh_needed:
            self._schedule_sms_refresh()
        if events.call_state_changed:
            self._main_window.set_call_state(self._store.call_state)
        if events.bt_hfp_changed:
            self._main_window.set_bt_hfp_status(self._store.bt_hfp_status)
        if events.call_log_changed:
            self._sync_main_window_call_log()
        if events.calls_refresh_needed:
            self._schedule_calls_refresh()
        if events.toggle_error is not None:
            self._main_window.show_banner_error(events.toggle_error)

    def _handle_plan2_message_on_main(self, message: dict) -> bool:
        try:
            events = self._store.apply_message(message)
        except ProtocolError as exc:
            logger.warning("Ignoring invalid Plan 2 message %r: %s", message.get("type"), exc)
            return False
        self._apply_store_events(events)
        return False

    def _handle_connection_change_on_main(self, connected: bool) -> bool:
        self._sync_window_status()
        if not connected:
            self._media_connected = False
            self._stop_video_pipeline()
            self._reset_photos_state()
            self._reset_sms_state()
            self._reset_calls_state()
            events = self._store.on_disconnected()
            self._apply_store_events(events)
        if self._main_window is not None:
            self._main_window.set_notifications(
                self._store.notifications,
                self._store.get_icon_png,
                connected=self._connected,
            )
            if connected:
                visible_tab = getattr(self._main_window, "visible_tab_name", None)
                if isinstance(visible_tab, str):
                    self._on_tab_changed(visible_tab)
        return False

    async def _on_message(self, message: dict) -> None:
        msg_type = message.get("type")
        if msg_type == "hello":
            payload = message.get("payload") or {}
            dev_id = payload.get("device_id")
            dev_name = payload.get("device_name")
            if isinstance(dev_id, str) and isinstance(dev_name, str) and dev_name.strip():
                self._device_names[dev_id.lower()] = dev_name.strip()
                GLib.idle_add(self._sync_window_status)
            return
        if msg_type in PHASE2_PLAN1_MESSAGE_TYPES:
            if msg_type == "transfer_accept":
                payload = message.get("payload")
                if isinstance(payload, dict) and payload.get("accepted") is False:
                    tid = payload.get("transfer_id")
                    reason = str(payload.get("reason") or "rejected")
                    if isinstance(tid, str) and self._is_tracked_photo_download(tid):
                        GLib.idle_add(self._handle_photo_download_rejected_on_main, tid, reason)
            await self._transfer_manager.handle_control_message(message)
            return
        if msg_type in PHASE2_PLAN2_MESSAGE_TYPES:
            try:
                await self._clipboard_manager.handle_clipboard_sync(message.get("payload"))
            except ProtocolError as exc:
                logger.warning("Ignoring invalid clipboard_sync message: %s", exc)
            return
        if msg_type in PHASE2_PLAN3_MESSAGE_TYPES:
            if msg_type == "photos_list_response":
                GLib.idle_add(self._handle_photos_list_response_on_main, message)
            elif msg_type == "photo_thumbnail_response":
                GLib.idle_add(self._handle_photo_thumbnail_response_on_main, message)
            elif msg_type == "photos_changed":
                GLib.idle_add(self._handle_plan2_message_on_main, message)
            return
        if msg_type in PHASE3_PLAN1_MESSAGE_TYPES:
            if msg_type == "sms_threads_response":
                GLib.idle_add(self._handle_sms_threads_response_on_main, message)
            elif msg_type == "sms_messages_response":
                GLib.idle_add(self._handle_sms_messages_response_on_main, message)
            elif msg_type == "sms_send_result":
                GLib.idle_add(self._handle_sms_send_result_on_main, message)
            elif msg_type == "contacts_search_response":
                GLib.idle_add(self._handle_contacts_search_response_on_main, message)
            elif msg_type == "sms_changed":
                GLib.idle_add(self._handle_plan2_message_on_main, message)
            return
        if msg_type in PHASE3_PLAN2_MESSAGE_TYPES:
            if msg_type == "call_log_response":
                GLib.idle_add(self._handle_call_log_response_on_main, message)
            elif msg_type == "call_action_result":
                GLib.idle_add(self._handle_call_action_result_on_main, message)
            elif msg_type in ("call_state", "calls_changed"):
                GLib.idle_add(self._handle_plan2_message_on_main, message)
            return
        if msg_type in PLAN2_MESSAGE_TYPES or msg_type in PLAN3_MESSAGE_TYPES:
            GLib.idle_add(self._handle_plan2_message_on_main, message)

    async def _on_media_frame(self, _device_id: str, packet: MediaPacket) -> None:
        pipeline = self._video_pipeline
        if pipeline is not None and pipeline.is_running:
            pipeline.push_packet(packet)

    def _ensure_video_pipeline_on_media_connect(self) -> bool:
        if self._connected and (self._media_connected or self._store.screen_config.active):
            pipeline = self._ensure_video_pipeline_started()
            if pipeline is not None and self._media_connected:
                self.send_control_safe(build_request_keyframe())
        return False

    async def _on_media_connection_change(self, connected: bool, _device_id: str | None) -> None:
        self._media_connected = connected
        pipeline = self._video_pipeline
        if connected:
            if pipeline is not None and pipeline.is_running:
                pipeline.reset()
                if self._connected:
                    self.send_control_safe(build_request_keyframe())
            else:
                if pipeline is not None:
                    pipeline.reset()
                GLib.idle_add(self._ensure_video_pipeline_on_media_connect)
        elif pipeline is not None:
            pipeline.reset()

    async def _send_control_async(self, message: dict) -> None:
        if self._server is None:
            raise ConnectionError("Control server is not running")
        await self._server.send(message)

    async def _on_transfer_connected(
        self,
        device_id: str,
        transfer_id: str,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        await self._transfer_manager.handle_transfer_socket(
            device_id,
            transfer_id,
            reader,
            writer,
        )

    def _on_transfer_update(self, record: TransferRecord) -> None:
        GLib.idle_add(self._handle_transfer_update_on_main, record)

    def _handle_transfer_update_on_main(self, record: TransferRecord) -> bool:
        if record.purpose == "photo":
            if record.state in ("failed", "cancelled"):
                self._handle_photo_transfer_completed_on_main(record)
            return False
        if record.purpose != "file":
            return False
        self._store.upsert_transfer(record)
        if self._main_window is not None:
            self._main_window.set_transfers(self._store.transfers)
        return False

    def _on_transfer_completed(self, record: TransferRecord) -> None:
        GLib.idle_add(self._handle_transfer_completed_on_main, record)

    def _handle_transfer_completed_on_main(self, record: TransferRecord) -> bool:
        if record.purpose == "photo":
            self._handle_photo_transfer_completed_on_main(record)
            return False
        if record.purpose != "file":
            return False
        if record.state == "completed":
            if record.direction == "phone_to_desktop":
                notif = Gio.Notification.new("File received")
                notif.set_body(record.filename)
                if hasattr(Gio, "ThemedIcon"):
                    notif.set_icon(Gio.ThemedIcon.new("folder-download-symbolic"))
                self.send_notification(f"transfer-{record.transfer_id}", notif)
                if self._main_window is not None:
                    self._main_window.show_toast(f"Received {record.filename}")
            elif record.direction == "desktop_to_phone":
                if self._main_window is not None:
                    self._main_window.show_toast(f"Sent {record.filename}")
        elif record.state == "failed":
            if self._main_window is not None:
                self._main_window.show_toast(f"Transfer failed: {record.filename}")
        return False

    def _on_transfer_task_done(self, future: concurrent.futures.Future[Any]) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            logger.warning("Transfer operation failed: %s", exc)

    def _on_send_files_from_ui(self, paths: list[Path]) -> None:
        if not paths or self._loop is None or not self._loop.is_running():
            return
        try:
            future = asyncio.run_coroutine_threadsafe(
                self._transfer_manager.queue_outgoing_files(list(paths)),
                self._loop,
            )
            future.add_done_callback(self._on_transfer_task_done)
        except RuntimeError as exc:
            logger.debug("Transfer loop unavailable: %s", exc)

    def _on_cancel_transfer_from_ui(self, transfer_id: str) -> None:
        if self._loop is None or not self._loop.is_running():
            return
        try:
            future = asyncio.run_coroutine_threadsafe(
                self._transfer_manager.cancel_transfer(transfer_id),
                self._loop,
            )
            future.add_done_callback(self._on_transfer_task_done)
        except RuntimeError as exc:
            logger.debug("Transfer loop unavailable: %s", exc)

    def _on_clear_finished_transfers_from_ui(self) -> None:
        if self._loop is not None and self._loop.is_running():
            try:
                self._loop.call_soon_threadsafe(self._transfer_manager.clear_finished)
            except RuntimeError:
                pass
        else:
            self._transfer_manager.clear_finished()
        self._store.clear_finished_transfers()
        if self._main_window is not None:
            self._main_window.set_transfers(self._store.transfers)

    def _on_open_downloads_from_ui(self) -> None:
        try:
            self._downloads_dir.mkdir(parents=True, exist_ok=True)
            launched = Gio.AppInfo.launch_default_for_uri(self._downloads_dir.as_uri(), None)
            if launched is False:
                raise RuntimeError("launch_default_for_uri returned False")
        except Exception as exc:
            logger.warning("Failed to open downloads folder %s: %s", self._downloads_dir, exc)
            if self._main_window is not None:
                self._main_window.show_toast("Could not open Downloads folder")

    def _schedule_on_main(self, fn: Callable[[], None]) -> None:
        def _run() -> bool:
            fn()
            return False

        GLib.idle_add(_run)

    def _on_clipboard_task_done(self, future: concurrent.futures.Future[Any]) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            logger.warning("Clipboard operation failed: %s", exc)

    def _schedule_on_loop(self, coro: Any) -> Any:
        if self._loop is not None and self._loop.is_running():
            try:
                future = asyncio.run_coroutine_threadsafe(coro, self._loop)
            except RuntimeError:
                coro.close()
                return None
            if hasattr(future, "add_done_callback"):
                future.add_done_callback(self._on_clipboard_task_done)
            return future
        coro.close()
        return None

    def _is_main_window_active(self) -> bool:
        win = self._main_window
        if win is None:
            return False
        is_active = getattr(win, "is_active", None)
        if not callable(is_active):
            return False
        return bool(is_active())

    def _on_clipboard_toast(self, message: str) -> None:
        if self._main_window is not None:
            self._main_window.show_toast(message)

    def _on_store_clipboard_event(self, events: StoreEvents) -> None:
        if events.clipboard_changed and self._main_window is not None:
            self._main_window.set_clipboard_state(
                self._store.clipboard_state,
                auto_sync=self._store.auto_clipboard_sync,
            )

    def _on_window_focused_from_ui(self) -> None:
        state = self._store.clipboard_state
        if state is not None and not state.applied_to_local:
            self._clipboard_manager.apply_latest_to_local()
            return
        if self._connected and self._store.auto_clipboard_sync:
            self._clipboard_manager.send_local_clipboard(force=False)

    def _on_send_clipboard_from_ui(self) -> None:
        if not self._connected:
            if self._main_window is not None:
                self._main_window.show_toast("Connect to phone first")
            return
        self._clipboard_manager.send_local_clipboard(force=True)

    def _on_copy_latest_clipboard_from_ui(self) -> None:
        if self._clipboard_manager.apply_latest_to_local() and self._main_window is not None:
            self._main_window.show_toast("Copied latest clip from phone")

    def _on_toggle_auto_clipboard_sync_from_ui(self, enabled: bool) -> None:
        events = self._store.set_auto_clipboard_sync(enabled)
        self._apply_store_events(events)

    # --- Phase 2 Plan 3: Photos Gallery ---

    def _prepare_photo_target(self, offer: TransferOffer) -> tuple[Path, str]:
        if not offer.photo_id or not offer.photo_id.strip():
            raise ValueError("photo transfer requires non-blank photo_id")
        part_path = self._photo_cache.prepare_part_path(offer.photo_id, offer.mime_type)
        with self._photo_download_lock:
            self._photo_download_by_tid.setdefault(offer.transfer_id, offer.photo_id)
        return part_path, offer.filename

    def _on_photo_committed(
        self,
        offer: TransferOffer,
        target_path: Path,
        _sha256_hex: str,
    ) -> str:
        committed = self._photo_cache.commit_part(offer.photo_id, offer.mime_type, target_path)
        with self._photo_download_lock:
            self._photo_download_by_tid.setdefault(offer.transfer_id, offer.photo_id)
        return str(committed)

    def _on_photo_cleanup(self, _offer: TransferOffer, part_path: Path | None) -> None:
        if part_path is not None:
            with contextlib.suppress(OSError):
                part_path.unlink(missing_ok=True)

    def _is_tracked_photo_download(self, transfer_id: str) -> bool:
        with self._photo_download_lock:
            return transfer_id in self._photo_download_by_tid

    def _pop_photo_download(self, transfer_id: str) -> tuple[str | None, bool, bool]:
        with self._photo_download_lock:
            photo_id = self._photo_download_by_tid.pop(transfer_id, None)
            if photo_id is not None and self._photo_download_by_photo_id.get(photo_id) == transfer_id:
                self._photo_download_by_photo_id.pop(photo_id, None)
            pending_copy = bool(photo_id and photo_id in self._pending_copy_photo_ids)
            pending_save = bool(photo_id and photo_id in self._pending_save_photo_ids)
            if photo_id is not None:
                self._pending_copy_photo_ids.discard(photo_id)
                self._pending_save_photo_ids.discard(photo_id)
        return photo_id, pending_copy, pending_save

    def _on_transfer_offer_rejected(self, offer: TransferOffer, reason: str) -> None:
        if offer.purpose != "photo":
            return
        GLib.idle_add(
            self._handle_photo_offer_rejected_on_main,
            offer.transfer_id,
            reason,
        )

    def _handle_photo_offer_rejected_on_main(
        self,
        transfer_id: str,
        reason: str,
    ) -> bool:
        photo_id, _pending_copy, _pending_save = self._pop_photo_download(transfer_id)
        if photo_id is not None and self._main_window is not None:
            self._main_window.on_photo_download_failed(photo_id, reason or "rejected")
        return False

    def _handle_photo_download_rejected_on_main(self, transfer_id: str, reason: str) -> bool:
        photo_id, _pending_copy, _pending_save = self._pop_photo_download(transfer_id)
        if photo_id is not None and self._main_window is not None:
            self._main_window.on_photo_download_failed(photo_id, reason or "rejected")
        return False

    def _find_photo_item(self, photo_id: str, fallback: TransferRecord) -> PhotoItem:
        for item in self._store.photos:
            if item.photo_id == photo_id:
                return item
        return PhotoItem(
            photo_id=photo_id,
            filename=fallback.filename,
            mime_type=fallback.mime_type,
            size_bytes=fallback.size_bytes,
            width=0,
            height=0,
            date_taken_ms=0,
        )

    def _handle_photo_transfer_completed_on_main(self, record: TransferRecord) -> None:
        photo_id, pending_copy, pending_save = self._pop_photo_download(record.transfer_id)
        if photo_id is None:
            return
        if record.state == "completed" and record.saved_path:
            local_path = Path(record.saved_path)
            if self._main_window is not None:
                self._main_window.on_photo_download_ready(
                    photo_id,
                    local_path,
                    thumb_bytes=self._store.get_photo_thumbnail(photo_id),
                )
            if pending_copy:
                self._perform_copy_photo(local_path)
            if pending_save:
                self._open_save_photo_dialog(self._find_photo_item(photo_id, record), local_path)
        elif record.state in ("failed", "cancelled"):
            if self._main_window is not None:
                self._main_window.on_photo_download_failed(photo_id, record.error or record.state)

    def _sync_main_window_photos(self) -> None:
        if self._main_window is None:
            return
        self._main_window.set_photos(
            self._store.photos,
            permission_granted=self._store.photos_permission_granted,
            partial_access=self._store.photos_partial_access,
            has_more=self._store.photos_has_more,
            thumb_lookup=self._store.get_photo_thumbnail,
        )

    def _cancel_photos_refresh_timer(self) -> None:
        timer_id = self._photos_refresh_timer_id
        self._photos_refresh_timer_id = None
        if timer_id is not None:
            source_remove = getattr(GLib, "source_remove", None)
            if callable(source_remove):
                with contextlib.suppress(Exception):
                    source_remove(timer_id)

    def _on_photos_refresh_timer(self) -> bool:
        self._photos_refresh_timer_id = None
        if self._connected and self._store.photos_loaded:
            self._request_photos_page(cursor="", append=False)
        return False

    def _schedule_photos_refresh(self) -> None:
        if not self._connected or not self._store.photos_loaded:
            return
        self._cancel_photos_refresh_timer()
        timeout_add = getattr(GLib, "timeout_add", None)
        if callable(timeout_add):
            self._photos_refresh_timer_id = timeout_add(400, self._on_photos_refresh_timer)
        else:
            self._request_photos_page(cursor="", append=False)

    def _reset_photos_state(self) -> None:
        self._cancel_photos_refresh_timer()
        with self._photo_download_lock:
            self._photo_download_by_photo_id.clear()
            self._photo_download_by_tid.clear()
            self._pending_copy_photo_ids.clear()
            self._pending_save_photo_ids.clear()
        self._in_flight_thumb_ids.clear()
        self._failed_thumb_ids.clear()
        self._photos_append_next = False
        self._photo_cache.cleanup_part_files()

    def _on_tab_changed(self, name: str) -> None:
        if name == "photos" and self._connected and not self._store.photos_loaded:
            self._request_photos_page(cursor="", append=False)
        elif (
            name == "messages"
            and self._connected
            and not self._store.sms_loaded
            and not self._sms_threads_fetching
        ):
            self._request_sms_threads_page(cursor="", append=False)
        elif (
            name == "calls"
            and self._connected
            and not self._store.call_log_loaded
            and not self._call_log_fetching
        ):
            self._request_call_log_page(cursor="", append=False)

    def _request_photos_page(self, cursor: str = "", *, append: bool = False) -> None:
        if not self._connected:
            return
        self._photos_append_next = bool(append)
        if not append:
            self._in_flight_thumb_ids.clear()
            self._failed_thumb_ids.clear()
        self.send_control_safe(build_photos_list_request(limit=40, cursor=cursor))

    def _on_photos_load_more(self) -> None:
        if self._store.photos_has_more and self._store.photos_next_cursor:
            self._request_photos_page(cursor=self._store.photos_next_cursor, append=True)

    def _handle_photos_list_response_on_main(self, message: dict) -> bool:
        try:
            resp = parse_photos_list_response(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid photos_list_response: %s", exc)
            return False
        append = self._photos_append_next
        self._photos_append_next = False
        events = self._store.apply_photos_list(resp, append=append)
        self._apply_store_events(events)
        if self._main_window is not None and resp.permission_granted and resp.photos:
            self._on_request_photo_thumbnails([p.photo_id for p in resp.photos])
        return False

    def _on_request_photo_thumbnails(self, photo_ids: list[str]) -> None:
        if not self._connected or not photo_ids:
            return
        seen: set[str] = set()
        to_request: list[str] = []
        for pid in photo_ids:
            if not isinstance(pid, str) or not pid.strip() or pid in seen:
                continue
            seen.add(pid)
            if self._store.get_photo_thumbnail(pid) is not None:
                continue
            if pid in self._in_flight_thumb_ids or pid in self._failed_thumb_ids:
                continue
            to_request.append(pid)
        if not to_request:
            return
        self._in_flight_thumb_ids.update(to_request)
        for i in range(0, len(to_request), PHOTO_THUMB_MAX_IDS):
            chunk = to_request[i : i + PHOTO_THUMB_MAX_IDS]
            if not self.send_control_safe(build_photo_thumbnail_request(chunk, max_dim=256)):
                self._in_flight_thumb_ids.difference_update(chunk)

    def _handle_photo_thumbnail_response_on_main(self, message: dict) -> bool:
        try:
            resp = parse_photo_thumbnail_response(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid photo_thumbnail_response: %s", exc)
            return False
        self._in_flight_thumb_ids.discard(resp.photo_id)
        if resp.error != "":
            self._failed_thumb_ids.add(resp.photo_id)
            return False
        events = self._store.apply_photo_thumbnail(resp)
        if events.photo_thumbnail_ready is not None:
            self._failed_thumb_ids.discard(resp.photo_id)
            self._apply_store_events(events)
        else:
            self._failed_thumb_ids.add(resp.photo_id)
        return False

    def _start_photo_download(self, photo_id: str) -> bool:
        if not photo_id or not photo_id.strip():
            return False
        if self._photo_cache.get(photo_id) is not None:
            return False
        with self._photo_download_lock:
            if photo_id in self._photo_download_by_photo_id:
                return True
            transfer_id = f"tx-photo-{uuid.uuid4().hex[:16]}"
            self._photo_download_by_photo_id[photo_id] = transfer_id
            self._photo_download_by_tid[transfer_id] = photo_id
        sent = self.send_control_safe(build_photo_download_request(transfer_id, photo_id))
        if not sent:
            with self._photo_download_lock:
                if self._photo_download_by_photo_id.get(photo_id) == transfer_id:
                    self._photo_download_by_photo_id.pop(photo_id, None)
                self._photo_download_by_tid.pop(transfer_id, None)
                self._pending_copy_photo_ids.discard(photo_id)
                self._pending_save_photo_ids.discard(photo_id)
            if self._main_window is not None:
                self._main_window.on_photo_download_failed(photo_id, "disconnected")
            return False
        return True

    def _on_cancel_photo_download(self, photo_id: str) -> None:
        with self._photo_download_lock:
            tid = self._photo_download_by_photo_id.pop(photo_id, None)
            if tid is not None:
                self._photo_download_by_tid.pop(tid, None)
            self._pending_copy_photo_ids.discard(photo_id)
            self._pending_save_photo_ids.discard(photo_id)
        if tid is not None:
            self._on_cancel_transfer_from_ui(tid)

    def _on_prefetch_photo(self, photo_id: str) -> None:
        if self._photo_cache.get(photo_id) is None:
            self._start_photo_download(photo_id)

    def _on_open_photo(self, photo: PhotoItem) -> None:
        local_path = self._photo_cache.get(photo.photo_id)
        thumb_bytes = self._store.get_photo_thumbnail(photo.photo_id)
        if self._main_window is not None:
            self._main_window.open_photo_lightbox(
                photo,
                local_path=local_path,
                thumb_bytes=thumb_bytes,
                on_cancel=lambda p: self._on_cancel_photo_download(p.photo_id),
            )
        if local_path is None:
            self._start_photo_download(photo.photo_id)

    def _perform_copy_photo(self, local_path: Path) -> None:
        try:
            size = local_path.stat().st_size
            if size < 1:
                if self._main_window is not None:
                    self._main_window.show_toast("Photo is empty")
                return
            if size > MAX_CLIPBOARD_IMAGE_BYTES:
                if self._main_window is not None:
                    self._main_window.show_toast("Image exceeds 20 MiB clipboard limit")
                return
            data = local_path.read_bytes()
        except OSError:
            if self._main_window is not None:
                self._main_window.show_toast("Could not read cached photo")
            return

        if len(data) > MAX_CLIPBOARD_IMAGE_BYTES:
            if self._main_window is not None:
                self._main_window.show_toast("Image exceeds 20 MiB clipboard limit")
            return

        detected = detect_image_mime(data)
        if detected is None or detected not in CLIPBOARD_IMAGE_MIME_TYPES:
            if self._main_window is not None:
                self._main_window.show_toast(
                    "Format not supported for clipboard copy — use Save As"
                )
            return

        if self._clipboard_manager.set_local_image(data, detected):
            if self._main_window is not None:
                self._main_window.show_toast("Image copied to clipboard")
        elif self._main_window is not None:
            self._main_window.show_toast("Could not copy image to clipboard")

    def _on_copy_photo(self, photo: PhotoItem) -> None:
        local_path = self._photo_cache.get(photo.photo_id)
        if local_path is not None:
            self._perform_copy_photo(local_path)
            return
        with self._photo_download_lock:
            self._pending_copy_photo_ids.add(photo.photo_id)
        if not self._start_photo_download(photo.photo_id):
            with self._photo_download_lock:
                self._pending_copy_photo_ids.discard(photo.photo_id)
            cached = self._photo_cache.get(photo.photo_id)
            if cached is not None:
                self._perform_copy_photo(cached)

    def _open_save_photo_dialog(self, photo: PhotoItem, src_path: Path) -> None:
        try:
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk

            dialog = Gtk.FileDialog()
            dialog.set_initial_name(sanitize_filename(photo.filename, fallback="photo.jpg"))
        except Exception as exc:
            logger.warning("Save dialog unavailable: %s", exc)
            if self._main_window is not None:
                self._main_window.show_toast("Could not open save dialog")
            return

        def _on_saved(dlg: Any, result: Any) -> None:
            try:
                gfile = dlg.save_finish(result)
            except GLib.Error:
                return
            except Exception as exc:
                logger.warning("Save dialog failed: %s", exc)
                if self._main_window is not None:
                    self._main_window.show_toast("Could not save photo")
                return
            raw_path = gfile.get_path() if gfile is not None else None
            if not raw_path:
                return
            if _save_photo_to_path(src_path, Path(raw_path)):
                if self._main_window is not None:
                    self._main_window.show_toast(f"Saved {Path(raw_path).name}")
            elif self._main_window is not None:
                self._main_window.show_toast("Failed to save photo")

        dialog.save(self._main_window, None, _on_saved)

    def _on_save_photo(self, photo: PhotoItem) -> None:
        local_path = self._photo_cache.get(photo.photo_id)
        if local_path is not None:
            self._open_save_photo_dialog(photo, local_path)
            return
        with self._photo_download_lock:
            self._pending_save_photo_ids.add(photo.photo_id)
        if not self._start_photo_download(photo.photo_id):
            with self._photo_download_lock:
                self._pending_save_photo_ids.discard(photo.photo_id)
            cached = self._photo_cache.get(photo.photo_id)
            if cached is not None:
                self._open_save_photo_dialog(photo, cached)

    def _on_drag_unready_photo(self, photo: PhotoItem) -> None:
        if self._start_photo_download(photo.photo_id) and self._main_window is not None:
            self._main_window.show_toast("Downloading photo… drag again when ready")

    # --- Phase 3 Plan 1: SMS Messages & Contacts ---

    def _is_viewing_sms_thread(self, thread_id: str) -> bool:
        if not thread_id or self._main_window is None:
            return False
        is_active = self._is_main_window_active()
        is_visible_fn = getattr(self._main_window, "is_visible", None)
        is_visible = bool(is_visible_fn()) if callable(is_visible_fn) else True
        tab_name = getattr(self._main_window, "visible_tab_name", None)
        active_tid = getattr(self._main_window, "active_sms_thread_id", None)
        return is_active and is_visible and tab_name == "messages" and active_tid == thread_id

    def _sync_main_window_sms_threads(self) -> None:
        if self._main_window is None:
            return
        self._main_window.set_sms_threads(
            self._store.sms_threads,
            sims=self._store.sms_sims,
            permission_granted=self._store.sms_permission_granted,
            has_more=self._store.sms_threads_has_more,
        )
        self._main_window.set_calls_sims(self._store.sms_sims)

    def _cancel_sms_refresh_timer(self) -> None:
        timer_id = self._sms_refresh_timer_id
        self._sms_refresh_timer_id = None
        if timer_id is not None:
            source_remove = getattr(GLib, "source_remove", None)
            if callable(source_remove):
                with contextlib.suppress(Exception):
                    source_remove(timer_id)

    def _cancel_contacts_search_timer(self) -> None:
        timer_id = self._contacts_search_timer_id
        self._contacts_search_timer_id = None
        if timer_id is not None:
            source_remove = getattr(GLib, "source_remove", None)
            if callable(source_remove):
                with contextlib.suppress(Exception):
                    source_remove(timer_id)

    def _on_sms_refresh_timer(self) -> bool:
        self._sms_refresh_timer_id = None
        if self._connected and self._store.sms_loaded:
            self._request_sms_threads_page(cursor="", append=False)
            active_tid = (
                self._main_window.active_sms_thread_id if self._main_window is not None else None
            )
            if active_tid and not active_tid.startswith("new:"):
                self._sms_messages_append_next.discard(active_tid)
                self.send_control_safe(
                    build_sms_messages_request(thread_id=active_tid, limit=50, cursor="")
                )
        return False

    def _schedule_sms_refresh(self) -> None:
        if not self._connected or not self._store.sms_loaded:
            return
        self._cancel_sms_refresh_timer()
        timeout_add = getattr(GLib, "timeout_add", None)
        if callable(timeout_add):
            self._sms_refresh_timer_id = timeout_add(400, self._on_sms_refresh_timer)
        else:
            self._on_sms_refresh_timer()

    def _on_contacts_search_timer(self) -> bool:
        self._contacts_search_timer_id = None
        query = self._pending_contacts_query
        if self._connected and query:
            self.send_control_safe(build_contacts_search_request(query=query, limit=20))
        return False

    def _reset_sms_state(self) -> None:
        self._cancel_sms_refresh_timer()
        self._cancel_contacts_search_timer()
        self._pending_contacts_query = ""
        self._sms_threads_append_next = False
        self._sms_threads_fetching = False
        self._sms_messages_append_next.clear()

    def _request_sms_threads_page(self, cursor: str = "", *, append: bool = False) -> None:
        if not self._connected:
            return
        self._sms_threads_append_next = bool(append)
        if self.send_control_safe(build_sms_threads_request(limit=30, cursor=cursor)):
            self._sms_threads_fetching = True
        else:
            self._sms_threads_fetching = False

    def _on_sms_load_more_threads(self) -> None:
        if (
            self._connected
            and self._store.sms_threads_has_more
            and self._store.sms_threads_next_cursor
        ):
            self._request_sms_threads_page(
                cursor=self._store.sms_threads_next_cursor,
                append=True,
            )

    def _on_sms_select_thread(self, thread_id: str) -> None:
        if not thread_id or thread_id.startswith("new:"):
            return
        mark_events = self._store.mark_sms_thread_read(thread_id)
        self._apply_store_events(mark_events)
        self._notifications.withdraw_sms(thread_id)
        if self._connected:
            self._sms_messages_append_next.discard(thread_id)
            self.send_control_safe(
                build_sms_messages_request(thread_id=thread_id, limit=50, cursor="")
            )

    def _on_sms_load_more_messages(self, thread_id: str) -> None:
        if not thread_id or thread_id.startswith("new:") or not self._connected:
            return
        next_cursor, has_more = self._store.get_sms_messages_meta(thread_id)
        if has_more and next_cursor:
            self._sms_messages_append_next.add(thread_id)
            self.send_control_safe(
                build_sms_messages_request(thread_id=thread_id, limit=50, cursor=next_cursor)
            )

    def _on_search_contacts_from_ui(self, query: str) -> None:
        self._cancel_contacts_search_timer()
        cleaned = query.strip()[:CONTACTS_SEARCH_QUERY_MAX_CHARS]
        self._pending_contacts_query = cleaned
        if not cleaned or not self._connected:
            return
        timeout_add = getattr(GLib, "timeout_add", None)
        if callable(timeout_add):
            self._contacts_search_timer_id = timeout_add(250, self._on_contacts_search_timer)
        else:
            self._on_contacts_search_timer()

    def _on_send_sms_from_ui(self, address: str, body: str, sub_id: int) -> None:
        cleaned_address = address.strip()
        if not cleaned_address or not body:
            return
        request_id = f"sms-{uuid.uuid4().hex[:16]}"
        try:
            req_msg = build_sms_send_request(
                request_id=request_id,
                address=cleaned_address,
                body=body,
                sub_id=sub_id,
            )
        except ProtocolError as exc:
            logger.warning("Rejecting invalid outgoing SMS request: %s", exc)
            if self._main_window is not None:
                self._main_window.show_toast(
                    "Message could not be sent (must be 1–2,000 characters)"
                )
            return
        active_tid = (
            self._main_window.active_sms_thread_id if self._main_window is not None else None
        )
        # Ruling 4: New-conversation optimistic sends pass thread_id="" so the store keys by new:<normalized_address>.
        target_tid = active_tid if (active_tid and not active_tid.startswith("new:")) else ""
        ts_ms = int(time.time() * 1000)
        pending_events = self._store.add_pending_sms(
            request_id=request_id,
            thread_id=target_tid,
            address=cleaned_address,
            body=body,
            sub_id=sub_id,
            timestamp_ms=ts_ms,
        )
        self._apply_store_events(pending_events)

        sent = self.send_control_safe(req_msg)
        if not sent:
            fail_events = self._store.apply_sms_send_result(
                SmsSendResult(
                    request_id=request_id,
                    status="failed",
                    error="send_error",
                    msg_id="",
                    thread_id="",
                )
            )
            self._apply_store_events(fail_events)

    def _handle_sms_threads_response_on_main(self, message: dict) -> bool:
        self._sms_threads_fetching = False
        try:
            resp = parse_sms_threads_response(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid sms_threads_response: %s", exc)
            return False
        append = self._sms_threads_append_next
        self._sms_threads_append_next = False
        events = self._store.apply_sms_threads(resp, append=append)
        self._apply_store_events(events)
        return False

    def _handle_sms_messages_response_on_main(self, message: dict) -> bool:
        try:
            resp = parse_sms_messages_response(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid sms_messages_response: %s", exc)
            return False
        append = resp.thread_id in self._sms_messages_append_next
        self._sms_messages_append_next.discard(resp.thread_id)
        events = self._store.apply_sms_messages(resp, append=append)
        self._apply_store_events(events)
        return False

    def _handle_sms_send_result_on_main(self, message: dict) -> bool:
        try:
            result = parse_sms_send_result(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid sms_send_result: %s", exc)
            return False
        old_tid = self._store.find_pending_sms_thread_id(result.request_id)
        events = self._store.apply_sms_send_result(result)
        if (
            self._main_window is not None
            and old_tid is not None
            and old_tid.startswith("new:")
            and result.thread_id
            and result.thread_id != old_tid
        ):
            self._main_window.migrate_active_sms_thread(old_tid, result.thread_id)
            if not any(t.thread_id == result.thread_id for t in self._store.sms_threads):
                self._schedule_sms_refresh()
        self._apply_store_events(events)
        return False

    def _handle_contacts_search_response_on_main(self, message: dict) -> bool:
        try:
            resp = parse_contacts_search_response(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid contacts_search_response: %s", exc)
            return False
        events = self._store.apply_contacts_search(resp)
        self._apply_store_events(events)
        return False

    # --- Phase 3 Plan 2: Phone Calls & Bluetooth HFP ---

    def _on_bt_hfp_status_changed(self, status: HfpAudioStatus) -> None:
        GLib.idle_add(self._handle_bt_hfp_status_on_main, status)

    def _handle_bt_hfp_status_on_main(self, status: HfpAudioStatus) -> bool:
        events = self._store.set_bt_hfp_status(status)
        self._apply_store_events(events)
        return False

    def _sync_main_window_call_log(self) -> None:
        if self._main_window is None:
            return
        self._main_window.set_call_log(
            self._store.call_log_entries,
            permission_granted=self._store.call_log_permission_granted,
            has_more=self._store.call_log_has_more,
        )

    def _cancel_calls_refresh_timer(self) -> None:
        timer_id = self._calls_refresh_timer_id
        self._calls_refresh_timer_id = None
        if timer_id is not None:
            source_remove = getattr(GLib, "source_remove", None)
            if callable(source_remove):
                with contextlib.suppress(Exception):
                    source_remove(timer_id)

    def _on_calls_refresh_timer(self) -> bool:
        self._calls_refresh_timer_id = None
        if self._connected and self._store.call_log_loaded:
            self._request_call_log_page(cursor="", append=False)
        return False

    def _schedule_calls_refresh(self) -> None:
        if not self._connected or not self._store.call_log_loaded:
            return
        self._cancel_calls_refresh_timer()
        timeout_add = getattr(GLib, "timeout_add", None)
        if callable(timeout_add):
            self._calls_refresh_timer_id = timeout_add(400, self._on_calls_refresh_timer)
        else:
            self._on_calls_refresh_timer()

    def _reset_calls_state(self) -> None:
        self._cancel_calls_refresh_timer()
        self._call_log_append_next = False
        self._call_log_fetching = False

    def _request_call_log_page(self, cursor: str = "", *, append: bool = False) -> None:
        if not self._connected:
            return
        self._call_log_append_next = bool(append)
        if self.send_control_safe(build_call_log_request(limit=30, cursor=cursor)):
            self._call_log_fetching = True
        else:
            self._call_log_fetching = False

    def _on_calls_load_more(self) -> None:
        if (
            self._connected
            and self._store.call_log_has_more
            and self._store.call_log_next_cursor
        ):
            self._request_call_log_page(
                cursor=self._store.call_log_next_cursor,
                append=True,
            )

    def _handle_call_log_response_on_main(self, message: dict) -> bool:
        self._call_log_fetching = False
        try:
            resp = parse_call_log_response(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid call_log_response: %s", exc)
            return False
        append = self._call_log_append_next
        self._call_log_append_next = False
        events = self._store.apply_call_log(resp, append=append)
        self._apply_store_events(events)
        return False

    def _format_call_action_error(self, reason: str) -> str:
        if reason == "permission_denied":
            return "Call permission required on phone"
        if reason == "no_active_call":
            return "No active call"
        if reason == "unsupported":
            return "Call action not supported"
        return f"Call action failed ({reason})"

    def _on_call_action_from_ui(
        self,
        action: str,
        number: str = "",
        digit: str = "",
        sub_id: int = -1,
    ) -> None:
        if action == "dtmf":
            self._on_send_dtmf_from_ui(digit)
            return
        try:
            msg = build_call_action(
                action=action,
                number=number,
                digit=digit,
                sub_id=sub_id,
            )
        except ProtocolError as exc:
            logger.warning("Rejecting invalid call_action %r: %s", action, exc)
            if self._main_window is not None:
                self._main_window.show_toast("Invalid call action")
            return
        sent = self.send_control_safe(msg)
        if sent:
            if action == "dial":
                dial_events = self._store.set_transient_dialing(number)
                self._apply_store_events(dial_events)
        else:
            if self._main_window is not None:
                self._main_window.show_toast("Connect to phone first")

    def _handle_call_action_result_on_main(self, message: dict) -> bool:
        try:
            result = parse_call_action_result(message.get("payload"))
        except ProtocolError as exc:
            logger.warning("Ignoring invalid call_action_result: %s", exc)
            return False
        if not result.accepted:
            if result.action == "dial" and self._store.call_state.call_id == "pending-dial":
                events = self._store.clear_transient_dialing()
                self._apply_store_events(events)
            if self._main_window is not None:
                self._main_window.show_toast(self._format_call_action_error(result.reason))
        return False

    def _on_send_dtmf_from_ui(self, digit: str) -> None:
        notified = [False]

        def _show_dtmf_error(reason: str) -> bool:
            if self._main_window is not None:
                if reason == "hfp_unavailable":
                    self._main_window.show_toast(
                        "Connect Bluetooth call audio to send keypad tones"
                    )
                elif reason == "invalid_digit":
                    self._main_window.show_toast("Invalid keypad tone")
                else:
                    self._main_window.show_toast(f"Could not send keypad tone ({reason})")
            return False

        def _on_dtmf_result(ok: bool, reason: str) -> None:
            notified[0] = True
            if not ok:
                GLib.idle_add(_show_dtmf_error, reason)

        dispatched = self._bt_hfp.send_dtmf(digit, on_result=_on_dtmf_result)
        if not dispatched and not notified[0]:
            GLib.idle_add(_show_dtmf_error, "hfp_unavailable")

    async def _on_connection_change(self, connected: bool, device_id: str | None) -> None:
        self._connected = connected
        self._connected_device_id = device_id if connected else None
        if not connected:
            self._clipboard_manager.on_disconnected()
            await self._transfer_manager.cancel_all("disconnected")
        GLib.idle_add(self._handle_connection_change_on_main, connected)

    async def _on_pairing_complete(self) -> None:
        GLib.idle_add(self._on_pairing_consumed)

    def _on_pairing_consumed(self) -> bool:
        if self._window is not None:
            if self._trust_store is not None:
                self._window.set_paired_devices(self._trust_store.list_devices())
            self._window.mark_pairing_code_used()
        self._sync_main_window_connection()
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
            window = self._ensure_pairing_window(refresh=False)
            window.present()
            window.prompt_manual_confirm(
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

    def _on_send_future_done(self, future: concurrent.futures.Future[None]) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            if isinstance(exc, (ConnectionError, RuntimeError, OSError)):
                logger.debug("Control message send failed: %s", exc)
            else:
                logger.warning("Unexpected error sending control message: %s", exc)

    def send_control_safe(self, message: dict) -> bool:
        """Send a control message safely from the GTK thread without raising on disconnect."""
        if (
            not self._connected
            or self._loop is None
            or not self._loop.is_running()
            or self._server is None
        ):
            return False
        try:
            future = self.send_message_threadsafe(message)
        except RuntimeError as exc:
            logger.debug("Control message loop unavailable: %s", exc)
            return False
        future.add_done_callback(self._on_send_future_done)
        return True

    def _ensure_video_pipeline_started(self) -> VideoPipeline | None:
        if self._video_pipeline is None:
            self._video_pipeline = VideoPipeline(
                on_error=self._on_pipeline_error,
                on_need_keyframe=self._on_pipeline_need_keyframe,
            )
        if not self._video_pipeline.is_running:
            try:
                self._video_pipeline.start()
            except Exception as exc:
                logger.warning("Failed to start VideoPipeline: %s", exc)
                self._store.set_screen_state_local("error", "encoder_error")
                if self._main_window is not None:
                    self._main_window.set_screen_paintable(None)
                    self._main_window.set_screen_config(self._store.screen_config)
                    self._main_window.show_banner_error(f"Screen mirroring error: {exc}")
                return None
        if self._main_window is not None:
            self._main_window.set_screen_paintable(self._video_pipeline.paintable)
        return self._video_pipeline

    def _stop_video_pipeline(self) -> None:
        if self._video_pipeline is not None and self._video_pipeline.is_running:
            try:
                self._video_pipeline.stop()
            except Exception:
                logger.exception("Error stopping VideoPipeline")
        if self._main_window is not None:
            self._main_window.set_screen_paintable(None)

    def _close_media_connections_safe(self) -> None:
        if self._server is None or self._loop is None or not self._loop.is_running():
            return
        try:
            self._loop.call_soon_threadsafe(self._server.close_media_connections)
        except RuntimeError:
            pass

    def _stop_mirroring(self, *, reason: str = "user_stopped", send_stop: bool = True) -> None:
        self._stop_video_pipeline()
        self._close_media_connections_safe()
        if send_stop:
            self.send_control_safe(build_screen_stop(reason))
            self._store.set_screen_state_local("stopped", reason)
            if self._main_window is not None:
                self._main_window.set_screen_config(self._store.screen_config)

    def _on_pipeline_error(self, detail: str) -> None:
        GLib.idle_add(self._handle_pipeline_error_on_main, detail)

    def _handle_pipeline_error_on_main(self, detail: str) -> bool:
        self._stop_video_pipeline()
        self.send_control_safe(build_screen_stop("encoder_error"))
        self._close_media_connections_safe()
        self._store.set_screen_state_local("error", "encoder_error")
        if self._main_window is not None:
            self._main_window.set_screen_config(self._store.screen_config)
            self._main_window.show_banner_error(f"Screen mirroring error: {detail}")
        return False

    def _on_pipeline_need_keyframe(self) -> None:
        self.send_control_safe(build_request_keyframe())

    def _on_screen_start_from_ui(self) -> None:
        if self._ensure_video_pipeline_started() is None:
            return
        self.send_control_safe(build_screen_start())

    def _on_screen_stop_from_ui(self) -> None:
        self._stop_mirroring(reason="user_stopped", send_stop=True)

    def _on_input_event_from_ui(self, message: dict) -> None:
        self.send_control_safe(message)

    def _is_mirroring_active(self) -> bool:
        return (
            self._store.screen_config.active
            or self._store.screen_config.state == "awaiting_permission"
            or self._media_connected
            or (self._video_pipeline is not None and self._video_pipeline.is_running)
        )

    def _on_window_hidden(self) -> None:
        if self._is_mirroring_active():
            self._stop_mirroring(reason="user_stopped", send_stop=True)

    def _on_quick_toggle_from_ui(self, target: str, value: str) -> None:
        self.send_control_safe(build_quick_toggle(target, value))

    def _on_media_action_from_ui(self, action: str, package_name: str) -> None:
        self.send_control_safe(build_media_action(action, package_name))

    def _on_dismiss_notification(self, key: str) -> None:
        if not self._store.dismiss_local(key):
            return
        self._notifications.withdraw(key)
        if self._main_window is not None:
            self._main_window.set_notifications(
                self._store.notifications,
                self._store.get_icon_png,
                connected=self._connected,
            )
        self.send_control_safe(build_notification_dismiss(key, "desktop"))

    def _on_reply_notification(self, key: str, text: str) -> None:
        if not key.strip() or not text.strip():
            return
        sent = self.send_control_safe(build_notification_reply(key, text))
        if sent and self._main_window is not None:
            self._main_window.show_toast("Reply sent")

    def _on_clear_all_notifications(self) -> None:
        keys = self._store.clear_all_local()
        if not keys:
            return
        self._notifications.withdraw_many(keys)
        if self._main_window is not None:
            self._main_window.set_notifications(
                self._store.notifications,
                self._store.get_icon_png,
                connected=self._connected,
            )
        for key in keys:
            self.send_control_safe(build_notification_dismiss(key, "desktop"))

    def _on_filter_updated_from_ui(
        self,
        default_allow: bool,
        overrides: dict[str, bool],
    ) -> None:
        self._store.set_filter_local(default_allow, overrides)
        self.send_control_safe(build_notification_filter_update(default_allow, overrides))

    def do_shutdown(self) -> None:
        mirroring_active = self._is_mirroring_active()
        if (
            mirroring_active
            and self._connected
            and self._loop is not None
            and self._loop.is_running()
            and self._server is not None
        ):
            try:
                stop_msg_future = asyncio.run_coroutine_threadsafe(
                    self._server.send(build_screen_stop("user_stopped")),
                    self._loop,
                )
                stop_msg_future.result(timeout=1.0)
            except Exception:
                logger.debug("Failed to flush screen_stop during shutdown")
            self._close_media_connections_safe()

        self._stop_video_pipeline()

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
            try:
                cancel_future = asyncio.run_coroutine_threadsafe(
                    self._transfer_manager.cancel_all("disconnected"),
                    self._loop,
                )
                cancel_future.result(timeout=2.0)
            except Exception:
                logger.debug("Failed to cancel active transfers during shutdown")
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

        self._clipboard_manager.cleanup()
        self._reset_photos_state()
        self._reset_sms_state()
        self._reset_calls_state()
        try:
            self._notifications.withdraw_incoming_call()
        except Exception:
            logger.debug("Failed to withdraw incoming call notification during shutdown")
        try:
            self._bt_hfp.stop()
        except Exception:
            logger.exception("Error stopping BluetoothHfpMonitor")
        if self._main_window is not None and hasattr(self._main_window, "stop_timers"):
            self._main_window.stop_timers()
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
