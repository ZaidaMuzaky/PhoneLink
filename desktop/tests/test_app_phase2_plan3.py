"""Tests for Phase 2 Plan 3 PhoneLinkApp Photos Gallery wiring (runnable with or without gi/GTK4/pytest)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import sys
import tempfile
import types
from pathlib import Path

from phonelink.clipboard.manager import LocalClip
from phonelink.state.models import (
    PhotoItem,
    TransferOffer,
    build_photo_thumbnail_response,
    build_photos_changed,
    build_photos_list_response,
    build_transfer_accept,
    build_transfer_offer,
)
from phonelink.protocol.transfer_framing import (
    TRANSFER_FLAG_DATA,
    TRANSFER_FLAG_EOF,
    encode_transfer_frame,
)
from phonelink.transfer.manager import TransferRecord

import hashlib

_IDLE_QUEUE: list[tuple] = []
_SENT_NOTIFICATIONS: list[tuple[str, object]] = []
_TIMEOUT_QUEUE: list[tuple[int, int, object, tuple]] = []
_CANCELLED_TIMERS: list[int] = []
_NEXT_TIMER_ID = 1
_USING_STUBS = False

# Minimal valid 1x1 PNG (67 bytes) and JPEG header bytes.
VALID_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
VALID_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
FAKE_HEIC_BYTES = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00heicmif1"


class _FakeNotification:
    def __init__(self, title: str) -> None:
        self.title = title
        self.body = ""
        self.icon = None

    @classmethod
    def new(cls, title: str) -> _FakeNotification:
        return cls(title)

    def set_body(self, body: str) -> None:
        self.body = body

    def set_icon(self, icon: object) -> None:
        self.icon = icon


class _FakeThemedIcon:
    def __init__(self, name: str) -> None:
        self.name = name

    @classmethod
    def new(cls, name: str) -> _FakeThemedIcon:
        return cls(name)


def _install_gi_stubs_if_missing() -> list[tuple]:
    """Install minimal stubs for gi/desktop modules when running headless without system RPMs."""
    global _USING_STUBS, _NEXT_TIMER_ID
    _IDLE_QUEUE.clear()
    _SENT_NOTIFICATIONS.clear()
    _TIMEOUT_QUEUE.clear()
    _CANCELLED_TIMERS.clear()
    _NEXT_TIMER_ID = 1
    if "gi" in sys.modules:
        return _IDLE_QUEUE
    try:
        import gi  # noqa: F401
        return _IDLE_QUEUE
    except ImportError:
        pass
    _USING_STUBS = True

    gi_mod = types.ModuleType("gi")
    gi_mod.require_version = lambda *_a, **_kw: None  # type: ignore[attr-defined]

    repo_mod = types.ModuleType("gi.repository")

    class _FakeAdwApp:
        def __init__(self, *args, **kwargs):
            self._actions: dict[str, object] = {}
            self._accels: dict[str, list[str]] = {}

        def add_action(self, action) -> None:
            self._actions[action.name] = action

        def lookup_action(self, name: str):
            return self._actions.get(name)

        def set_accels_for_action(self, detailed_name: str, accels: list[str]) -> None:
            self._accels[detailed_name] = list(accels)

        def get_accels_for_action(self, detailed_name: str) -> list[str]:
            return list(self._accels.get(detailed_name, []))

        def hold(self):
            pass

        def release(self):
            pass

        def quit(self):
            pass

        def do_startup(self):
            pass

        def do_shutdown(self):
            pass

        def send_notification(self, notif_id: str, notification: object) -> None:
            _SENT_NOTIFICATIONS.append((notif_id, notification))

    def _timeout_add(interval: int, fn, *args) -> int:
        global _NEXT_TIMER_ID
        tid = _NEXT_TIMER_ID
        _NEXT_TIMER_ID += 1
        _TIMEOUT_QUEUE.append((tid, interval, fn, args))
        return tid

    def _source_remove(tid: int) -> bool:
        _CANCELLED_TIMERS.append(tid)
        for i, entry in enumerate(_TIMEOUT_QUEUE):
            if entry[0] == tid:
                _TIMEOUT_QUEUE.pop(i)
                return True
        return False

    adw_mod = types.ModuleType("gi.repository.Adw")
    adw_mod.Application = _FakeAdwApp  # type: ignore[attr-defined]

    gio_mod = types.ModuleType("gi.repository.Gio")
    gio_mod.ApplicationFlags = types.SimpleNamespace(DEFAULT_FLAGS=0)  # type: ignore[attr-defined]
    gio_mod.SimpleAction = object  # type: ignore[attr-defined]
    gio_mod.Notification = _FakeNotification  # type: ignore[attr-defined]
    gio_mod.ThemedIcon = _FakeThemedIcon  # type: ignore[attr-defined]

    glib_mod = types.ModuleType("gi.repository.GLib")
    glib_mod.idle_add = lambda fn, *args: (_IDLE_QUEUE.append((fn, args)), 1)[1]  # type: ignore[attr-defined]
    glib_mod.timeout_add = _timeout_add  # type: ignore[attr-defined]
    glib_mod.source_remove = _source_remove  # type: ignore[attr-defined]
    glib_mod.get_user_config_dir = lambda: "/tmp"  # type: ignore[attr-defined]
    glib_mod.get_user_cache_dir = lambda: "/tmp/phonelink-cache"  # type: ignore[attr-defined]
    glib_mod.UserDirectory = types.SimpleNamespace(DIRECTORY_DOWNLOAD=2)  # type: ignore[attr-defined]
    glib_mod.get_user_special_dir = lambda _d: "/tmp/phonelink-xdg-downloads"  # type: ignore[attr-defined]
    glib_mod.Error = RuntimeError  # type: ignore[attr-defined]

    repo_mod.Adw = adw_mod  # type: ignore[attr-defined]
    repo_mod.Gio = gio_mod  # type: ignore[attr-defined]
    repo_mod.GLib = glib_mod  # type: ignore[attr-defined]
    gi_mod.repository = repo_mod  # type: ignore[attr-defined]

    sys.modules["gi"] = gi_mod
    sys.modules["gi.repository"] = repo_mod
    sys.modules["gi.repository.Adw"] = adw_mod
    sys.modules["gi.repository.Gio"] = gio_mod
    sys.modules["gi.repository.GLib"] = glib_mod

    for mod_name, attrs in [
        ("phonelink.desktop_integration.autostart", {"AutostartManager": type("AutostartManager", (), {"__init__": lambda self, **_kw: None, "is_enabled": lambda self: False})}),
        ("phonelink.desktop_integration.notifications", {"GnomeNotificationBridge": type("GnomeNotificationBridge", (), {"__init__": lambda self, _app: None, "send": lambda self, *a, **kw: None, "withdraw": lambda self, _k: None, "withdraw_many": lambda self, _ks: None})}),
        ("phonelink.net.avahi", {"AvahiPublisher": object}),
        ("phonelink.net.server", {"ControlServer": object}),
        ("phonelink.net.sleep_monitor", {"SleepMonitor": object}),
        ("phonelink.security.identity", {"DeviceIdentity": object, "TrustStore": object, "load_or_create_identity": lambda _d: None}),
        ("phonelink.security.pairing", {"PairingSession": object, "list_candidate_lan_ips": lambda: []}),
        ("phonelink.ui.main_window", {"MainWindow": object}),
        ("phonelink.ui.pairing_window", {"PairingWindow": object}),
    ]:
        if mod_name not in sys.modules:
            stub = types.ModuleType(mod_name)
            for k, v in attrs.items():
                setattr(stub, k, v)
            sys.modules[mod_name] = stub

    return _IDLE_QUEUE


def _drain_idle(idle_queue: list[tuple]) -> list[object]:
    results: list[object] = []
    while idle_queue:
        fn, args = idle_queue.pop(0)
        res = fn(*args)
        assert res is False, f"GLib.idle_add callback {fn!r} returned {res!r}, expected False"
        results.append(res)
    return results


class _FakeClipboardAdapter:
    def __init__(self) -> None:
        self.written_texts: list[str] = []
        self.written_images: list[tuple[bytes, str]] = []
        self.last_canonical_image_hash: str | None = None

    def set_text(self, text: str) -> bool:
        self.written_texts.append(text)
        return True

    def set_image(self, data: bytes, mime_type: str) -> bool:
        self.written_images.append((data, mime_type))
        return True

    def read_clip(self, callback) -> None:
        callback(None)


class _FakeMainWindow:
    def __init__(self) -> None:
        self.active = True
        self.clipboard_updates: list[tuple[object, bool]] = []
        self.transfer_updates: list[list[TransferRecord]] = []
        self.toasts: list[str] = []
        self.banner_errors: list[str] = []
        self.screen_configs: list[object] = []
        self.paintables: list[object] = []
        self.device_statuses: list[object] = []
        self.lock_states: list[object] = []
        self.media_updates: list[object] = []
        self.notification_updates: list[tuple] = []
        self.connection_updates: list[tuple] = []
        self.filter_dialog_updates: list[object] = []
        self.photos_updates: list[tuple[list[PhotoItem], bool, bool, bool]] = []
        self.thumb_updates: list[tuple[str, bytes | None]] = []
        self.lightbox_opens: list[tuple[PhotoItem, Path | None, bytes | None]] = []
        self.photo_ready: list[tuple[str, Path, bytes | None]] = []
        self.photo_failed: list[tuple[str, str]] = []
        self.active_sms_thread_id: str | None = None
        self.sms_threads_updates: list[tuple] = []
        self.sms_messages_updates: list[tuple] = []
        self.contacts_updates: list[tuple] = []
        self.selected_focused_sms_threads: list[str] = []
        self.call_state_updates: list[object] = []
        self.bt_hfp_updates: list[object] = []
        self.call_log_updates: list[tuple] = []
        self.calls_sims_updates: list[list[object]] = []
        self.calls_contacts_updates: list[tuple] = []
        self.focus_calls_count = 0
        self.stop_timers_count = 0

    def is_active(self) -> bool:
        return self.active

    def set_clipboard_state(self, state, *, auto_sync: bool = True) -> None:
        self.clipboard_updates.append((state, auto_sync))

    def set_transfers(self, records: list[TransferRecord]) -> None:
        self.transfer_updates.append(list(records))

    def show_toast(self, message: str) -> None:
        self.toasts.append(message)

    def show_banner_error(self, message: str) -> None:
        self.banner_errors.append(message)

    def set_screen_config(self, config) -> None:
        self.screen_configs.append(config)

    def set_screen_paintable(self, paintable: object) -> None:
        self.paintables.append(paintable)

    def set_device_status(self, status) -> None:
        self.device_statuses.append(status)

    def set_lock_state(self, state) -> None:
        self.lock_states.append(state)

    def set_media_metadata(self, media) -> None:
        self.media_updates.append(media)

    def set_notifications(self, items, icon_lookup, connected=True) -> None:
        self.notification_updates.append((list(items), connected))

    def set_connection_status(self, connected, label=None, *, has_paired_devices=None) -> None:
        self.connection_updates.append((connected, label, has_paired_devices))

    def update_filter_dialog_if_open(self, filter_state, icon_lookup) -> None:
        self.filter_dialog_updates.append(filter_state)

    def set_photos(
        self,
        photos: list[PhotoItem],
        *,
        permission_granted: bool,
        partial_access: bool,
        has_more: bool,
        thumb_lookup=None,
    ) -> None:
        self.photos_updates.append((list(photos), permission_granted, partial_access, has_more))

    def update_photo_thumbnail(self, photo_id: str, data: bytes | None) -> None:
        self.thumb_updates.append((photo_id, data))

    def open_photo_lightbox(
        self,
        photo: PhotoItem,
        local_path: Path | None = None,
        thumb_bytes: bytes | None = None,
        *,
        on_cancel=None,
    ) -> object:
        self.lightbox_opens.append((photo, local_path, thumb_bytes))
        return object()

    def on_photo_download_ready(
        self,
        photo_id: str,
        local_path: Path,
        thumb_bytes: bytes | None = None,
    ) -> None:
        self.photo_ready.append((photo_id, local_path, thumb_bytes))

    def on_photo_download_failed(self, photo_id: str, error: str) -> None:
        self.photo_failed.append((photo_id, error))

    def set_sms_threads(self, threads, *, sims, permission_granted: bool, has_more: bool) -> None:
        self.sms_threads_updates.append((list(threads), list(sims), permission_granted, has_more))

    def set_sms_messages(self, thread_id: str, messages, *, has_more: bool) -> None:
        self.sms_messages_updates.append((thread_id, list(messages), has_more))

    def set_contacts(self, contacts, *, permission_granted: bool) -> None:
        self.contacts_updates.append((list(contacts), permission_granted))

    def select_and_focus_sms_thread(self, thread_id: str) -> None:
        self.active_sms_thread_id = thread_id
        self.selected_focused_sms_threads.append(thread_id)

    def set_call_state(self, call_state) -> None:
        self.call_state_updates.append(call_state)

    def set_bt_hfp_status(self, status) -> None:
        self.bt_hfp_updates.append(status)

    def set_call_log(self, entries, *, permission_granted: bool, has_more: bool) -> None:
        self.call_log_updates.append((list(entries), permission_granted, has_more))

    def set_calls_sims(self, sims) -> None:
        self.calls_sims_updates.append(list(sims))

    def set_calls_contacts(self, contacts, *, permission_granted: bool) -> None:
        self.calls_contacts_updates.append((list(contacts), permission_granted))

    def focus_calls_tab(self) -> None:
        self.focus_calls_count += 1

    def stop_timers(self) -> None:
        self.stop_timers_count += 1


class _FakeLoop:
    def __init__(self) -> None:
        self.stopped = False

    def is_running(self) -> bool:
        return not self.stopped

    def call_soon_threadsafe(self, fn, *args) -> None:
        fn(*args)

    def stop(self) -> None:
        self.stopped = True


class _FakeServer:
    def __init__(self) -> None:
        self.sent_messages: list[dict] = []
        self.stopped = False

    def close_media_connections(self) -> None:
        pass

    async def send(self, message: dict, *, channel: str = "control", device_id: str | None = None) -> None:
        self.sent_messages.append(message)

    async def stop(self) -> None:
        self.stopped = True


def _sample_photo(photo_id: str = "101", filename: str = "IMG_101.jpg", mime_type: str = "image/jpeg") -> PhotoItem:
    return PhotoItem(
        photo_id=photo_id,
        filename=filename,
        mime_type=mime_type,
        size_bytes=len(VALID_JPEG_BYTES),
        width=640,
        height=480,
        date_taken_ms=1_700_000_000_000,
    )


@contextlib.contextmanager
def _make_app():
    global _NEXT_TIMER_ID
    _install_gi_stubs_if_missing()
    import phonelink.app as app_mod

    orig_idle_add = app_mod.GLib.idle_add
    orig_timeout_add = getattr(app_mod.GLib, "timeout_add", None)
    orig_source_remove = getattr(app_mod.GLib, "source_remove", None)
    orig_rct = app_mod.asyncio.run_coroutine_threadsafe
    orig_send_notif = app_mod.PhoneLinkApp.send_notification
    local_idle: list[tuple] = []
    local_timers: list[tuple[int, int, object, tuple]] = []
    cancelled_timers: list[int] = []
    sent_notifs: list[tuple[str, object]] = []
    timer_counter = [100]

    app_mod.GLib.idle_add = lambda fn, *args: (local_idle.append((fn, args)), 1)[1]  # type: ignore[attr-defined]

    def _local_timeout_add(interval: int, fn, *args) -> int:
        tid = timer_counter[0]
        timer_counter[0] += 1
        local_timers.append((tid, interval, fn, args))
        return tid

    def _local_source_remove(tid: int) -> bool:
        cancelled_timers.append(tid)
        for i, entry in enumerate(local_timers):
            if entry[0] == tid:
                local_timers.pop(i)
                return True
        return False

    app_mod.GLib.timeout_add = _local_timeout_add  # type: ignore[attr-defined]
    app_mod.GLib.source_remove = _local_source_remove  # type: ignore[attr-defined]

    class _DoneFuture:
        def result(self, timeout=None):
            return None

        def add_done_callback(self, cb):
            cb(self)

        def cancelled(self):
            return False

        def exception(self):
            return None

    def _sync_rct(coro, _loop):
        asyncio.run(coro)
        return _DoneFuture()

    app_mod.asyncio.run_coroutine_threadsafe = _sync_rct  # type: ignore[assignment]
    app_mod.PhoneLinkApp.send_notification = lambda self, nid, n: sent_notifs.append((nid, n))  # type: ignore[method-assign]

    with tempfile.TemporaryDirectory(prefix="phonelink-p2p3-test-") as td:
        tmp_path = Path(td)
        app = app_mod.PhoneLinkApp(
            config_dir=tmp_path / "cfg",
            port=0,
            autostart_dir=tmp_path / "auto",
            downloads_dir=tmp_path / "downloads",
            photos_cache_dir=tmp_path / "photos_cache",
        )
        win = _FakeMainWindow()
        adapter = _FakeClipboardAdapter()
        loop = _FakeLoop()
        server = _FakeServer()

        app._main_window = win  # type: ignore[assignment]
        app._loop = loop  # type: ignore[assignment]
        app._server = server  # type: ignore[assignment]
        app._connected = True
        app._clipboard_manager._adapter = adapter

        try:
            yield (
                app_mod,
                app,
                win,
                server,
                adapter,
                local_idle,
                local_timers,
                cancelled_timers,
                sent_notifs,
                tmp_path,
            )
        finally:
            app._clipboard_manager.cleanup()
            app_mod.GLib.idle_add = orig_idle_add
            if orig_timeout_add is not None:
                app_mod.GLib.timeout_add = orig_timeout_add  # type: ignore[attr-defined]
            if orig_source_remove is not None:
                app_mod.GLib.source_remove = orig_source_remove  # type: ignore[attr-defined]
            app_mod.asyncio.run_coroutine_threadsafe = orig_rct  # type: ignore[assignment]
            app_mod.PhoneLinkApp.send_notification = orig_send_notif  # type: ignore[method-assign]


def test_do_startup_registers_photo_handler_and_caches_without_downloads_or_notif():
    with _make_app() as (app_mod, app, win, server, _adapter, local_idle, _timers, _cancelled, sent_notifs, tmp_path):
        captured: dict[str, object] = {}

        class _SpyServer:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            async def start(self, host="0.0.0.0", port=0):
                return 54870

            async def stop(self):
                return None

            async def send(self, message: dict, *, channel: str = "control", device_id: str | None = None) -> None:
                server.sent_messages.append(message)

        orig_adw = app_mod.Adw
        orig_server = app_mod.ControlServer
        orig_identity = app_mod.load_or_create_identity
        orig_trust = app_mod.TrustStore
        orig_avahi = app_mod.AvahiPublisher
        orig_sleep = app_mod.SleepMonitor
        orig_reg = app._register_actions
        orig_hold = app.hold
        orig_bt_start = app._bt_hfp.start
        orig_bt_stop = app._bt_hfp.stop
        app_mod.Adw = types.SimpleNamespace(  # type: ignore[assignment]
            Application=types.SimpleNamespace(
                do_startup=lambda _self: None,
                do_shutdown=lambda _self: None,
            )
        )
        app_mod.ControlServer = _SpyServer  # type: ignore[assignment]
        app_mod.load_or_create_identity = lambda _d: types.SimpleNamespace(sha256_hex="0" * 64)  # type: ignore[assignment]
        app_mod.TrustStore = lambda _p: types.SimpleNamespace(list_devices=lambda: [])  # type: ignore[assignment]
        app_mod.AvahiPublisher = lambda **_kw: types.SimpleNamespace(start=lambda: None, stop=lambda: None)  # type: ignore[assignment]
        app_mod.SleepMonitor = lambda **_kw: types.SimpleNamespace(start=lambda: None, stop=lambda: None)  # type: ignore[assignment]
        app._register_actions = lambda: None  # type: ignore[method-assign]
        app.hold = lambda: None  # type: ignore[method-assign]
        app._bt_hfp.start = lambda: None  # type: ignore[method-assign]
        app._bt_hfp.stop = lambda: None  # type: ignore[method-assign]

        # Seed a stale .part file to verify startup cleanup.
        cache_dir = tmp_path / "photos_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        stale_part = cache_dir / ".stale.part"
        stale_part.write_bytes(b"partial")

        try:
            app.do_startup()
            assert not stale_part.exists()

            # Simulate an incoming purpose="photo" transfer via TransferManager socket handler.
            tid = "tx-photo-cache-1"
            payload = VALID_PNG_BYTES
            offer = build_transfer_offer(
                tid,
                "phone_to_desktop",
                "photo",
                "vacation.png",
                "image/png",
                len(payload),
                photo_id="42",
            )

            async def _run_transfer() -> None:
                await app._on_message(offer)
                reader = asyncio.StreamReader()
                reader.feed_data(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, payload))
                reader.feed_data(
                    encode_transfer_frame(
                        TRANSFER_FLAG_EOF,
                        len(payload),
                        hashlib.sha256(payload).digest(),
                    )
                )
                reader.feed_eof()

                class _DummyWriter:
                    def write(self, _data: bytes) -> None:
                        pass

                    async def drain(self) -> None:
                        pass

                    def is_closing(self) -> bool:
                        return False

                    def close(self) -> None:
                        pass

                    async def wait_closed(self) -> None:
                        pass

                await app._on_transfer_connected("dev1", tid, reader, _DummyWriter())  # type: ignore[arg-type]

            asyncio.run(_run_transfer())
            _drain_idle(local_idle)

            cached = app._photo_cache.get("42")
            assert cached is not None
            assert cached.read_bytes() == payload
            assert cached.parent == cache_dir
            assert not (tmp_path / "downloads").exists()
            assert app._store.transfers == []
            assert win.transfer_updates == []
            assert sent_notifs == []
            assert len(win.photo_ready) == 1
            assert win.photo_ready[0][0] == "42"
            assert win.photo_ready[0][1] == cached

            app.do_shutdown()
        finally:
            app_mod.Adw = orig_adw
            app_mod.ControlServer = orig_server
            app_mod.load_or_create_identity = orig_identity
            app_mod.TrustStore = orig_trust
            app_mod.AvahiPublisher = orig_avahi
            app_mod.SleepMonitor = orig_sleep
            app._register_actions = orig_reg  # type: ignore[method-assign]
            app.hold = orig_hold  # type: ignore[method-assign]
            app._bt_hfp.start = orig_bt_start  # type: ignore[method-assign]
            app._bt_hfp.stop = orig_bt_stop  # type: ignore[method-assign]


def test_lazy_fetch_on_photos_tab_switch_and_no_duplicate_when_loaded():
    with _make_app() as (_app_mod, app, win, server, _adapter, local_idle, _timers, _cancelled, _notifs, _tmp):
        # Switching to non-photos tab does not fetch.
        app._on_tab_changed("files")
        assert server.sent_messages == []

        # First visit to photos tab fetches limit=40, cursor="".
        app._on_tab_changed("photos")
        assert len(server.sent_messages) == 1
        req = server.sent_messages[0]
        assert req["type"] == "photos_list_request"
        assert req["payload"] == {"limit": 40, "cursor": ""}

        # Deliver empty response so photos_loaded becomes True.
        resp = build_photos_list_response(True, False, [], "", False)
        asyncio.run(app._on_message(resp))
        _drain_idle(local_idle)
        assert app._store.photos_loaded is True
        assert len(win.photos_updates) == 1

        # Revisiting photos tab does not re-fetch once loaded.
        server.sent_messages.clear()
        app._on_tab_changed("device")
        app._on_tab_changed("photos")
        assert server.sent_messages == []


def test_thumbnail_batch_splitting_dedup_and_response_updates():
    with _make_app() as (_app_mod, app, win, server, _adapter, local_idle, _timers, _cancelled, _notifs, _tmp):
        ids_25 = [f"p{i}" for i in range(25)]
        # Include duplicates to verify deduplication.
        app._on_request_photo_thumbnails(ids_25 + ["p0", "p24"])
        assert len(server.sent_messages) == 2
        assert server.sent_messages[0]["type"] == "photo_thumbnail_request"
        assert server.sent_messages[0]["payload"]["photo_ids"] == ids_25[:20]
        assert server.sent_messages[0]["payload"]["max_dim"] == 256
        assert server.sent_messages[1]["type"] == "photo_thumbnail_request"
        assert server.sent_messages[1]["payload"]["photo_ids"] == ids_25[20:]

        # Re-requesting while in-flight sends nothing.
        server.sent_messages.clear()
        app._on_request_photo_thumbnails(ids_25)
        assert server.sent_messages == []

        # Deliver valid thumbnail for p0 and error for p1.
        thumb_b64 = base64.b64encode(VALID_JPEG_BYTES).decode("ascii")
        asyncio.run(
            app._on_message(
                build_photo_thumbnail_response("p0", "image/jpeg", 64, 64, thumb_b64, "")
            )
        )
        asyncio.run(
            app._on_message(
                build_photo_thumbnail_response("p1", "", 0, 0, "", "not_found")
            )
        )
        _drain_idle(local_idle)

        assert win.thumb_updates == [("p0", VALID_JPEG_BYTES)]
        assert app._store.get_photo_thumbnail("p0") == VALID_JPEG_BYTES

        # Re-requesting p0 (cached) and p1 (failed) sends nothing.
        app._on_request_photo_thumbnails(["p0", "p1"])
        assert server.sent_messages == []


def test_photos_changed_schedules_debounced_refresh_when_loaded():
    with _make_app() as (_app_mod, app, _win, server, _adapter, local_idle, local_timers, cancelled_timers, _notifs, _tmp):
        # Not loaded yet -> no refresh scheduled.
        asyncio.run(app._on_message(build_photos_changed("media_store_changed")))
        _drain_idle(local_idle)
        assert local_timers == []
        assert server.sent_messages == []

        # Load photos first.
        asyncio.run(app._on_message(build_photos_list_response(True, False, [_sample_photo("1")], "", False)))
        _drain_idle(local_idle)
        server.sent_messages.clear()

        # Two rapid photos_changed notices coalesce via debounce timer.
        asyncio.run(app._on_message(build_photos_changed("media_store_changed")))
        _drain_idle(local_idle)
        assert len(local_timers) == 1
        first_tid = local_timers[0][0]

        asyncio.run(app._on_message(build_photos_changed("permission_changed")))
        _drain_idle(local_idle)
        assert first_tid in cancelled_timers
        assert len(local_timers) == 1

        # Fire the timer callback.
        _tid, _interval, fn, args = local_timers.pop(0)
        assert fn(*args) is False
        assert len(server.sent_messages) == 1
        assert server.sent_messages[0]["type"] == "photos_list_request"
        assert server.sent_messages[0]["payload"] == {"limit": 40, "cursor": ""}


def test_transfer_accept_rejected_notifies_lightbox_failure():
    with _make_app() as (_app_mod, app, win, server, _adapter, local_idle, _timers, _cancelled, _notifs, _tmp):
        photo = _sample_photo("77")
        app._on_open_photo(photo)
        assert len(win.lightbox_opens) == 1
        assert len(server.sent_messages) == 1
        req = server.sent_messages[0]
        assert req["type"] == "photo_download_request"
        tid = req["payload"]["transfer_id"]
        assert req["payload"]["photo_id"] == "77"

        # Android rejects with not_found.
        asyncio.run(app._on_message(build_transfer_accept(tid, False, "not_found")))
        _drain_idle(local_idle)
        assert win.photo_failed == [("77", "not_found")]
        assert "77" not in app._photo_download_by_photo_id
        assert tid not in app._photo_download_by_tid


def test_copy_photo_uses_set_local_image_and_rejects_heic():
    with _make_app() as (_app_mod, app, win, _server, adapter, _local_idle, _timers, _cancelled, _notifs, _tmp):
        # Cached PNG copies via clipboard_manager.set_local_image and records loop guard hash.
        png_photo = _sample_photo("p-png", "pic.png", "image/png")
        part = app._photo_cache.prepare_part_path(png_photo.photo_id, png_photo.mime_type)
        part.write_bytes(VALID_PNG_BYTES)
        app._photo_cache.commit_part(png_photo.photo_id, png_photo.mime_type, part)

        app._on_copy_photo(png_photo)
        assert adapter.written_images == [(VALID_PNG_BYTES, "image/png")]
        assert win.toasts[-1] == "Image copied to clipboard"
        expected_hash = hashlib.sha256(VALID_PNG_BYTES).hexdigest()
        assert app._clipboard_loop_guard.should_send_local(expected_hash, force=False) is False

        # Cached HEIC shows unsupported toast and does not write to clipboard.
        heic_photo = _sample_photo("p-heic", "pic.heic", "image/heic")
        part2 = app._photo_cache.prepare_part_path(heic_photo.photo_id, heic_photo.mime_type)
        part2.write_bytes(FAKE_HEIC_BYTES)
        app._photo_cache.commit_part(heic_photo.photo_id, heic_photo.mime_type, part2)

        adapter.written_images.clear()
        app._on_copy_photo(heic_photo)
        assert adapter.written_images == []
        assert "Save As" in win.toasts[-1]


def test_save_photo_to_path_copies_file_and_drag_unready_starts_download():
    with _make_app() as (app_mod, app, win, server, _adapter, _local_idle, _timers, _cancelled, _notifs, tmp_path):
        src = tmp_path / "src.jpg"
        src.write_bytes(VALID_JPEG_BYTES)
        dest = tmp_path / "nested" / "saved.jpg"
        assert app_mod._save_photo_to_path(src, dest) is True
        assert dest.read_bytes() == VALID_JPEG_BYTES

        photo = _sample_photo("99")
        app._on_drag_unready_photo(photo)
        assert len(server.sent_messages) == 1
        assert server.sent_messages[0]["type"] == "photo_download_request"
        assert server.sent_messages[0]["payload"]["photo_id"] == "99"
        assert win.toasts == ["Downloading photo… drag again when ready"]


def test_disconnect_resets_photos_cancels_timer_clears_tracking_and_cleans_parts():
    with _make_app() as (_app_mod, app, _win, _server, _adapter, local_idle, local_timers, cancelled_timers, _notifs, tmp_path):
        # Populate photos, thumbnails, timer, in-flight downloads, and a .part file.
        asyncio.run(app._on_message(build_photos_list_response(True, False, [_sample_photo("1")], "100:1", True)))
        _drain_idle(local_idle)
        asyncio.run(app._on_message(build_photos_changed("media_store_changed")))
        _drain_idle(local_idle)
        assert len(local_timers) == 1
        timer_id = local_timers[0][0]

        app._on_open_photo(_sample_photo("2"))
        app._pending_copy_photo_ids.add("2")
        app._pending_save_photo_ids.add("2")
        app._failed_thumb_ids.add("bad")

        cache_dir = tmp_path / "photos_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        part_file = cache_dir / ".orphan.part"
        part_file.write_bytes(b"abc")

        asyncio.run(app._on_connection_change(False, "dev1"))
        _drain_idle(local_idle)

        assert timer_id in cancelled_timers
        assert app._store.photos_loaded is False
        assert app._store.photos == []
        assert app._photo_download_by_photo_id == {}
        assert app._photo_download_by_tid == {}
        assert app._in_flight_thumb_ids == set()
        assert app._failed_thumb_ids == set()
        assert app._pending_copy_photo_ids == set()
        assert app._pending_save_photo_ids == set()
        assert not part_file.exists()


def test_mid_stream_photo_failure_and_cancel_via_on_transfer_update():
    with _make_app() as (_app_mod, app, win, server, _adapter, local_idle, _timers, _cancelled, _notifs, _tmp):
        # Test failed state emitted only via on_transfer_update.
        p_fail = _sample_photo("201")
        app._on_open_photo(p_fail)
        tid_fail = server.sent_messages[-1]["payload"]["transfer_id"]
        app._on_transfer_update(
            TransferRecord(
                transfer_id=tid_fail,
                direction="phone_to_desktop",
                purpose="photo",
                filename=p_fail.filename,
                mime_type=p_fail.mime_type,
                size_bytes=p_fail.size_bytes,
                state="failed",
                error="checksum_mismatch",
            )
        )
        _drain_idle(local_idle)
        assert ("201", "checksum_mismatch") in win.photo_failed
        assert "201" not in app._photo_download_by_photo_id
        assert tid_fail not in app._photo_download_by_tid
        assert app._store.transfers == []
        assert win.transfer_updates == []

        # Test cancelled state emitted only via on_transfer_update.
        p_cancel = _sample_photo("202")
        app._on_open_photo(p_cancel)
        tid_cancel = server.sent_messages[-1]["payload"]["transfer_id"]
        app._on_transfer_update(
            TransferRecord(
                transfer_id=tid_cancel,
                direction="phone_to_desktop",
                purpose="photo",
                filename=p_cancel.filename,
                mime_type=p_cancel.mime_type,
                size_bytes=p_cancel.size_bytes,
                state="cancelled",
                error="user_cancelled",
            )
        )
        _drain_idle(local_idle)
        assert ("202", "user_cancelled") in win.photo_failed
        assert "202" not in app._photo_download_by_photo_id
        assert tid_cancel not in app._photo_download_by_tid
        assert app._store.transfers == []


def test_local_offer_busy_rejection_unblocks_photo_download():
    with _make_app() as (_app_mod, app, win, server, _adapter, local_idle, _timers, _cancelled, _notifs, _tmp):
        # Saturate max_concurrent=4 incoming slots with 4 prefetch photo offers.
        async def _saturate() -> None:
            for idx in range(4):
                offer = build_transfer_offer(
                    f"tx-fill-{idx}",
                    "phone_to_desktop",
                    "photo",
                    f"fill_{idx}.jpg",
                    "image/jpeg",
                    len(VALID_JPEG_BYTES),
                    photo_id=f"fill-{idx}",
                )
                await app._on_message(offer)

        asyncio.run(_saturate())
        _drain_idle(local_idle)

        # Open a 5th photo and have Android offer it -> TransferManager rejects as busy.
        photo5 = _sample_photo("505")
        app._on_open_photo(photo5)
        tid5 = server.sent_messages[-1]["payload"]["transfer_id"]
        offer5 = build_transfer_offer(
            tid5,
            "phone_to_desktop",
            "photo",
            photo5.filename,
            photo5.mime_type,
            photo5.size_bytes,
            photo_id=photo5.photo_id,
        )
        asyncio.run(app._on_message(offer5))
        _drain_idle(local_idle)

        assert win.photo_failed == [("505", "busy")]
        assert "505" not in app._photo_download_by_photo_id
        assert tid5 not in app._photo_download_by_tid


def test_drag_unready_disconnected_does_not_toast_downloading():
    with _make_app() as (_app_mod, app, win, server, _adapter, _local_idle, _timers, _cancelled, _notifs, _tmp):
        app._connected = False
        app._on_drag_unready_photo(_sample_photo("303"))
        assert server.sent_messages == []
        assert all("Downloading photo" not in msg for msg in win.toasts)
        assert win.photo_failed == [("303", "disconnected")]

        # Also verify on_copy_photo / on_save_photo do not leave stale pending IDs when disconnected.
        app._on_copy_photo(_sample_photo("304"))
        app._on_save_photo(_sample_photo("305"))
        assert app._pending_copy_photo_ids == set()
        assert app._pending_save_photo_ids == set()


def test_stale_rejected_offer_does_not_clobber_active_photo_download():
    with _make_app() as (_app_mod, app, win, server, _adapter, local_idle, _timers, _cancelled, _notifs, _tmp):
        photo = _sample_photo("606")
        app._on_open_photo(photo)
        active_tid = server.sent_messages[-1]["payload"]["transfer_id"]
        app._pending_copy_photo_ids.add("606")
        app._pending_save_photo_ids.add("606")

        stale_offer = TransferOffer(
            transfer_id="tx-stale-606",
            direction="phone_to_desktop",
            purpose="photo",
            filename=photo.filename,
            mime_type=photo.mime_type,
            size_bytes=photo.size_bytes,
            photo_id="606",
        )
        app._on_transfer_offer_rejected(stale_offer, "busy")
        _drain_idle(local_idle)

        assert win.photo_failed == []
        assert app._photo_download_by_photo_id.get("606") == active_tid
        assert app._photo_download_by_tid.get(active_tid) == "606"
        assert "606" in app._pending_copy_photo_ids
        assert "606" in app._pending_save_photo_ids


