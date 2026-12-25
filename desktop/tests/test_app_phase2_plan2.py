"""Tests for Phase 2 Plan 2 PhoneLinkApp shared clipboard wiring (runnable with or without gi/GTK4/pytest)."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import tempfile
import types
import warnings
from pathlib import Path

from phonelink.clipboard.loop_guard import sha256_hex
from phonelink.clipboard.manager import LocalClip
from phonelink.state.models import build_clipboard_sync
from phonelink.state.store import ClipboardState, StoreEvents
from phonelink.transfer.manager import TransferRecord

_IDLE_QUEUE: list[tuple] = []
_REGISTERED_ACTIONS: dict[str, object] = {}
_REGISTERED_ACCELS: dict[str, list[str]] = {}
_USING_STUBS = False


class _FakeSimpleAction:
    def __init__(self, name: str, param_type: object = None) -> None:
        self.name = name
        self.param_type = param_type
        self._state: object = None
        self._handlers: dict[str, list] = {}

    @classmethod
    def new(cls, name: str, param_type: object = None) -> _FakeSimpleAction:
        return cls(name, param_type)

    @classmethod
    def new_stateful(cls, name: str, param_type: object, state: object) -> _FakeSimpleAction:
        action = cls(name, param_type)
        action._state = state
        return action

    def connect(self, signal: str, handler) -> None:
        self._handlers.setdefault(signal, []).append(handler)

    def activate(self, param: object = None) -> None:
        for handler in self._handlers.get("activate", []):
            handler(self, param)

    def set_state(self, value: object) -> None:
        self._state = value


class _FakeVariant:
    def __init__(self, value: object) -> None:
        self._value = value

    @classmethod
    def new_boolean(cls, value: bool) -> _FakeVariant:
        return cls(bool(value))

    def get_boolean(self) -> bool:
        return bool(self._value)


class _FakeVariantType:
    @classmethod
    def new(cls, type_string: str) -> str:
        return type_string


def _install_gi_stubs_if_missing() -> list[tuple]:
    """Install minimal stubs for gi/desktop modules when running headless without system RPMs."""
    global _USING_STUBS
    _IDLE_QUEUE.clear()
    _REGISTERED_ACTIONS.clear()
    _REGISTERED_ACCELS.clear()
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
            _REGISTERED_ACTIONS[action.name] = action

        def lookup_action(self, name: str):
            return self._actions.get(name)

        def set_accels_for_action(self, detailed_name: str, accels: list[str]) -> None:
            self._accels[detailed_name] = list(accels)
            _REGISTERED_ACCELS[detailed_name] = list(accels)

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

        def send_notification(self, _notif_id: str, _notification: object) -> None:
            pass

    adw_mod = types.ModuleType("gi.repository.Adw")
    adw_mod.Application = _FakeAdwApp  # type: ignore[attr-defined]

    gio_mod = types.ModuleType("gi.repository.Gio")
    gio_mod.ApplicationFlags = types.SimpleNamespace(DEFAULT_FLAGS=0)  # type: ignore[attr-defined]
    gio_mod.SimpleAction = _FakeSimpleAction  # type: ignore[attr-defined]

    glib_mod = types.ModuleType("gi.repository.GLib")
    glib_mod.idle_add = lambda fn, *args: (_IDLE_QUEUE.append((fn, args)), 1)[1]  # type: ignore[attr-defined]
    glib_mod.get_user_config_dir = lambda: "/tmp"  # type: ignore[attr-defined]
    glib_mod.UserDirectory = types.SimpleNamespace(DIRECTORY_DOWNLOAD=2)  # type: ignore[attr-defined]
    glib_mod.get_user_special_dir = lambda _d: "/tmp/phonelink-xdg-downloads"  # type: ignore[attr-defined]
    glib_mod.Variant = _FakeVariant  # type: ignore[attr-defined]
    glib_mod.VariantType = _FakeVariantType  # type: ignore[attr-defined]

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
    def __init__(self, initial: LocalClip | None = None) -> None:
        self.current: LocalClip | None = initial
        self.written_texts: list[str] = []
        self.written_images: list[tuple[bytes, str]] = []
        self.read_count = 0
        self.last_canonical_image_hash: str | None = None

    def set_text(self, text: str) -> bool:
        self.written_texts.append(text)
        self.current = LocalClip(content_type="text", text=text, mime_type="text/plain")
        return True

    def set_image(self, data: bytes, mime_type: str) -> bool:
        self.written_images.append((data, mime_type))
        self.current = LocalClip(content_type="image", mime_type=mime_type, image_bytes=data)
        return True

    def read_clip(self, callback) -> None:
        self.read_count += 1
        callback(self.current)


class _FakeMainWindow:
    def __init__(self) -> None:
        self.active = True
        self.clipboard_updates: list[tuple[ClipboardState | None, bool]] = []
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
        self.photos_updates: list[tuple[list[object], bool, bool, bool]] = []
        self.thumb_updates: list[tuple[str, bytes | None]] = []
        self.lightbox_opens: list[tuple] = []
        self.photo_ready: list[tuple] = []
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

    def set_clipboard_state(self, state: ClipboardState | None, *, auto_sync: bool = True) -> None:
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
        photos,
        *,
        permission_granted: bool,
        partial_access: bool,
        has_more: bool,
        thumb_lookup=None,
    ) -> None:
        self.photos_updates.append((list(photos), permission_granted, partial_access, has_more))

    def update_photo_thumbnail(self, photo_id: str, data: bytes | None) -> None:
        self.thumb_updates.append((photo_id, data))

    def open_photo_lightbox(self, photo, local_path=None, thumb_bytes=None, *, on_cancel=None):
        self.lightbox_opens.append((photo, local_path, thumb_bytes))
        return object()

    def on_photo_download_ready(self, photo_id: str, local_path: Path, thumb_bytes=None) -> None:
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


@contextlib.contextmanager
def _make_app(*, active: bool = True, initial_clip: LocalClip | None = None):
    _install_gi_stubs_if_missing()
    import phonelink.app as app_mod

    orig_idle_add = app_mod.GLib.idle_add
    orig_rct = app_mod.asyncio.run_coroutine_threadsafe
    local_idle: list[tuple] = []
    app_mod.GLib.idle_add = lambda fn, *args: (local_idle.append((fn, args)), 1)[1]  # type: ignore[attr-defined]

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

    with tempfile.TemporaryDirectory(prefix="phonelink-p2p2-test-") as td:
        tmp_path = Path(td)
        app = app_mod.PhoneLinkApp(
            config_dir=tmp_path / "cfg",
            port=0,
            autostart_dir=tmp_path / "auto",
            downloads_dir=tmp_path / "downloads",
        )
        win = _FakeMainWindow()
        win.active = active
        adapter = _FakeClipboardAdapter(initial=initial_clip)
        loop = _FakeLoop()
        server = _FakeServer()

        app._main_window = win  # type: ignore[assignment]
        app._loop = loop  # type: ignore[assignment]
        app._server = server  # type: ignore[assignment]
        app._connected = True
        app._clipboard_manager._adapter = adapter

        try:
            yield app_mod, app, win, server, adapter, local_idle, loop
        finally:
            app._clipboard_manager.cleanup()
            app_mod.GLib.idle_add = orig_idle_add
            app_mod.asyncio.run_coroutine_threadsafe = orig_rct  # type: ignore[assignment]


def test_app_phase2_plan2_send_clipboard_action_and_accel():
    clip = LocalClip(content_type="text", text="hello phone", mime_type="text/plain")
    with _make_app(initial_clip=clip) as (_app_mod, app, win, server, _adapter, local_idle, _loop):
        app._register_actions()
        action = app.lookup_action("send-clipboard")
        assert action is not None
        accels = app.get_accels_for_action("app.send-clipboard")
        if _USING_STUBS:
            assert accels == ["<Primary><Shift>v"]
        else:
            from gi.repository import Gtk

            assert len(accels) == 1
            actual = Gtk.accelerator_parse(accels[0])
            expected = Gtk.accelerator_parse("<Primary><Shift>v")
            assert actual[0] is True and actual == expected

        # Disconnected shows helpful toast and does not send.
        app._connected = False
        action.activate(None)
        assert server.sent_messages == []
        assert win.toasts == ["Connect to phone first"]

        # Connected sends clipboard_sync and shows toast on main thread.
        win.toasts.clear()
        app._connected = True
        action.activate(None)
        assert len(server.sent_messages) == 1
        assert server.sent_messages[0]["type"] == "clipboard_sync"
        assert server.sent_messages[0]["payload"]["text"] == "hello phone"
        assert server.sent_messages[0]["payload"]["source"] == "desktop"
        _drain_idle(local_idle)
        assert win.toasts == ["Clipboard sent"]


def test_app_phase2_plan2_inbound_clipboard_sync_active_and_inactive_focus():
    with _make_app(active=True) as (_app_mod, app, win, server, adapter, local_idle, _loop):
        text = "From phone 📋"
        encoded = text.encode("utf-8")
        msg = build_clipboard_sync(
            "text",
            text,
            "text/plain",
            len(encoded),
            sha256_hex(encoded),
            transfer_id="",
            source="android",
        )
        asyncio.run(app._on_message(msg))
        assert adapter.written_texts == []
        assert app._store.clipboard_state is None

        _drain_idle(local_idle)
        assert adapter.written_texts == [text]
        assert app._store.clipboard_state is not None
        assert app._store.clipboard_state.applied_to_local is True
        assert win.clipboard_updates[-1][0] == app._store.clipboard_state
        assert win.toasts == ["Clipboard received from phone"]

    # When window is inactive, incoming clip is stored as pending copy and applied on focus.
    with _make_app(active=False) as (_app_mod, app, win, server, adapter, local_idle, _loop):
        text = "Pending clip"
        encoded = text.encode("utf-8")
        msg = build_clipboard_sync(
            "text",
            text,
            "text/plain",
            len(encoded),
            sha256_hex(encoded),
            transfer_id="",
            source="android",
        )
        asyncio.run(app._on_message(msg))
        _drain_idle(local_idle)
        assert adapter.written_texts == []
        assert win.toasts == []
        assert app._store.clipboard_state is not None
        assert app._store.clipboard_state.applied_to_local is False
        assert win.clipboard_updates[-1][0].applied_to_local is False

        # Focusing applies pending remote clip and does NOT auto-send it back.
        win.active = True
        app._on_window_focused_from_ui()
        assert adapter.written_texts == [text]
        assert app._store.clipboard_state.applied_to_local is True
        assert adapter.read_count == 0
        assert server.sent_messages == []


def test_app_phase2_plan2_focus_auto_sync_and_toggle_and_copy_latest():
    clip = LocalClip(content_type="text", text="Desktop copy", mime_type="text/plain")
    with _make_app(active=True, initial_clip=clip) as (_app_mod, app, win, server, adapter, local_idle, _loop):
        # Auto-sync disabled prevents focus send.
        app._on_toggle_auto_clipboard_sync_from_ui(False)
        assert app._store.auto_clipboard_sync is False
        assert win.clipboard_updates[-1][1] is False
        app._on_window_focused_from_ui()
        assert server.sent_messages == []

        # Re-enabling auto-sync allows focus send (force=False).
        app._on_toggle_auto_clipboard_sync_from_ui(True)
        assert app._store.auto_clipboard_sync is True
        assert win.clipboard_updates[-1][1] is True
        app._on_window_focused_from_ui()
        assert len(server.sent_messages) == 1
        assert server.sent_messages[0]["payload"]["text"] == "Desktop copy"
        _drain_idle(local_idle)
        assert win.toasts == ["Clipboard sent"]

        # Copy latest applies stored remote clip and toasts.
        win.toasts.clear()
        remote_state = ClipboardState(
            content_type="text",
            text="Remote latest",
            mime_type="text/plain",
            image_bytes=None,
            content_hash=sha256_hex(b"Remote latest"),
            source="android",
            applied_to_local=False,
        )
        app._store.set_clipboard_state(remote_state)
        app._on_copy_latest_clipboard_from_ui()
        assert adapter.written_texts == ["Remote latest"]
        assert app._store.clipboard_state.applied_to_local is True
        assert win.toasts == ["Copied latest clip from phone"]


def test_app_phase2_plan2_transfer_updates_ignore_clipboard_image():
    with _make_app() as (_app_mod, app, win, _server, _adapter, _local_idle, _loop):
        clip_rec = TransferRecord(
            transfer_id="tx-clip-1",
            direction="phone_to_desktop",
            purpose="clipboard_image",
            filename="clipboard.png",
            mime_type="image/png",
            size_bytes=512,
            bytes_transferred=512,
            state="completed",
        )
        assert app._handle_transfer_update_on_main(clip_rec) is False
        assert app._store.transfers == []
        assert win.transfer_updates == []

        file_rec = TransferRecord(
            transfer_id="tx-file-1",
            direction="phone_to_desktop",
            purpose="file",
            filename="doc.pdf",
            mime_type="application/pdf",
            size_bytes=1024,
            bytes_transferred=512,
            state="transferring",
        )
        assert app._handle_transfer_update_on_main(file_rec) is False
        assert [r.transfer_id for r in app._store.transfers] == ["tx-file-1"]
        assert len(win.transfer_updates) == 1


def test_app_phase2_plan2_sync_all_apply_events_and_schedule_on_loop_closed():
    with _make_app() as (_app_mod, app, win, _server, _adapter, _local_idle, loop):
        app._sync_main_window_all()
        assert win.clipboard_updates[-1] == (None, True)

        win.clipboard_updates.clear()
        app._apply_store_events(StoreEvents(clipboard_changed=True))
        assert win.clipboard_updates == [(None, True)]

        # When loop is stopped, _schedule_on_loop closes the coroutine without warning.
        loop.stop()

        async def _dummy() -> None:
            return None

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            res = app._schedule_on_loop(_dummy())
        assert res is None
        runtime_warnings = [w for w in caught if issubclass(w.category, RuntimeWarning)]
        assert runtime_warnings == []


def test_app_phase2_plan2_disconnect_and_shutdown_cleanup():
    with _make_app() as (app_mod, app, _win, _server, _adapter, local_idle, _loop):
        cleaned: list[str] = []
        orig_on_disc = app._clipboard_manager.on_disconnected
        orig_cleanup = app._clipboard_manager.cleanup
        app._clipboard_manager.on_disconnected = lambda: (cleaned.append("disc"), orig_on_disc())[1]  # type: ignore[method-assign]
        app._clipboard_manager.cleanup = lambda: (cleaned.append("cleanup"), orig_cleanup())[1]  # type: ignore[method-assign]

        asyncio.run(app._on_connection_change(False, "a" * 64))
        _drain_idle(local_idle)
        assert "disc" in cleaned

        orig_adw = app_mod.Adw
        app_mod.Adw = types.SimpleNamespace(  # type: ignore[assignment]
            Application=types.SimpleNamespace(
                do_startup=lambda _self: None,
                do_shutdown=lambda _self: None,
            )
        )
        try:
            app.do_shutdown()
        finally:
            app_mod.Adw = orig_adw
        assert "cleanup" in cleaned


def test_app_phase2_plan2_do_startup_stubs_adw_and_hold():
    with _make_app() as (app_mod, app, _win, _server, _adapter, _local_idle, _loop):
        captured: dict[str, object] = {}

        class _SpyServer:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            async def start(self, host="0.0.0.0", port=0):
                return 54870

            async def stop(self):
                return None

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
        try:
            app.do_startup()
            assert captured.get("on_transfer_connected") == app._on_transfer_connected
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
