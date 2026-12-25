"""Tests for Phase 3 Plan 2 PhoneLinkApp phone calls & Bluetooth HFP wiring (runnable with or without gi/GTK4/pytest)."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import tempfile
import types
from pathlib import Path

from phonelink.calls.bluetooth_hfp import HfpAudioStatus
from phonelink.protocol.framing import make_message
from phonelink.state.models import (
    CallLogEntry,
    CallState,
    ContactEntry,
    SmsSimInfo,
    SmsThread,
    build_call_action_result,
    build_call_log_response,
    build_call_state,
    build_calls_changed,
    build_contacts_search_response,
    build_sms_threads_response,
)
from phonelink.state.store import IncomingSmsAlert
from phonelink.transfer.manager import TransferRecord

_IDLE_QUEUE: list[tuple] = []
_SENT_NOTIFICATIONS: list[tuple[str, object]] = []
_WITHDRAWN_NOTIFICATIONS: list[str] = []
_TIMEOUT_QUEUE: list[tuple[int, int, object, tuple]] = []
_CANCELLED_TIMERS: list[int] = []
_NEXT_TIMER_ID = 1
_USING_STUBS = False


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

    def set_priority(self, _prio: object) -> None:
        pass

    def set_default_action(self, *_args) -> None:
        pass

    def set_default_action_and_target(self, *_args) -> None:
        pass

    def add_button(self, *_args) -> None:
        pass

    def add_button_with_target(self, *_args) -> None:
        pass


class _FakeThemedIcon:
    def __init__(self, name: str) -> None:
        self.name = name

    @classmethod
    def new(cls, name: str) -> _FakeThemedIcon:
        return cls(name)


class _FakeSimpleAction:
    def __init__(self, name: str, param_type=None, state=None) -> None:
        self.name = name
        self.param_type = param_type
        self.state = state
        self._handlers: dict[str, list] = {}

    @classmethod
    def new(cls, name: str, param_type=None) -> _FakeSimpleAction:
        return cls(name, param_type=param_type)

    @classmethod
    def new_stateful(cls, name: str, param_type=None, state=None) -> _FakeSimpleAction:
        return cls(name, param_type=param_type, state=state)

    def connect(self, signal: str, callback) -> None:
        self._handlers.setdefault(signal, []).append(callback)

    def activate(self, param=None) -> None:
        for cb in self._handlers.get("activate", []):
            cb(self, param)

    def set_state(self, state) -> None:
        self.state = state


class _FakeVariant:
    def __init__(self, value) -> None:
        self._value = value

    @classmethod
    def new_boolean(cls, value: bool) -> _FakeVariant:
        return cls(bool(value))

    @classmethod
    def new_string(cls, value: str) -> _FakeVariant:
        return cls(str(value))

    def get_boolean(self) -> bool:
        return bool(self._value)

    def get_string(self) -> str:
        return str(self._value)


class _FakeVariantType:
    def __init__(self, signature: str) -> None:
        self.signature = signature

    @classmethod
    def new(cls, signature: str) -> _FakeVariantType:
        return cls(signature)


def _install_gi_stubs_if_missing() -> list[tuple]:
    """Install minimal stubs for gi/desktop modules when running headless without system RPMs."""
    global _USING_STUBS, _NEXT_TIMER_ID
    _IDLE_QUEUE.clear()
    _SENT_NOTIFICATIONS.clear()
    _WITHDRAWN_NOTIFICATIONS.clear()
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

        def withdraw_notification(self, notif_id: str) -> None:
            _WITHDRAWN_NOTIFICATIONS.append(notif_id)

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
    gio_mod.SimpleAction = _FakeSimpleAction  # type: ignore[attr-defined]
    gio_mod.Notification = _FakeNotification  # type: ignore[attr-defined]
    gio_mod.NotificationPriority = types.SimpleNamespace(URGENT=3)  # type: ignore[attr-defined]
    gio_mod.ThemedIcon = _FakeThemedIcon  # type: ignore[attr-defined]
    gio_mod.AppInfo = types.SimpleNamespace(launch_default_for_uri=lambda *_a: True)  # type: ignore[attr-defined]

    glib_mod = types.ModuleType("gi.repository.GLib")
    glib_mod.Error = RuntimeError  # type: ignore[attr-defined]
    glib_mod.Variant = _FakeVariant  # type: ignore[attr-defined]
    glib_mod.VariantType = _FakeVariantType  # type: ignore[attr-defined]
    glib_mod.idle_add = lambda fn, *args: (_IDLE_QUEUE.append((fn, args)), 1)[1]  # type: ignore[attr-defined]
    glib_mod.timeout_add = _timeout_add  # type: ignore[attr-defined]
    glib_mod.source_remove = _source_remove  # type: ignore[attr-defined]
    glib_mod.get_user_config_dir = lambda: "/tmp/phonelink-test-config"  # type: ignore[attr-defined]
    glib_mod.get_user_cache_dir = lambda: "/tmp/phonelink-test-cache"  # type: ignore[attr-defined]
    glib_mod.get_user_special_dir = lambda _d: "/tmp/phonelink-test-downloads"  # type: ignore[attr-defined]
    glib_mod.UserDirectory = types.SimpleNamespace(DIRECTORY_DOWNLOAD=0)  # type: ignore[attr-defined]

    repo_mod.Adw = adw_mod  # type: ignore[attr-defined]
    repo_mod.Gio = gio_mod  # type: ignore[attr-defined]
    repo_mod.GLib = glib_mod  # type: ignore[attr-defined]

    sys.modules["gi"] = gi_mod
    sys.modules["gi.repository"] = repo_mod
    sys.modules["gi.repository.Adw"] = adw_mod
    sys.modules["gi.repository.Gio"] = gio_mod
    sys.modules["gi.repository.GLib"] = glib_mod

    def _stub_module(name: str, **attrs) -> None:
        if name in sys.modules:
            return
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        sys.modules[name] = mod

    class _StubAutostart:
        def __init__(self, **_kwargs) -> None:
            pass

        def is_enabled(self) -> bool:
            return False

        def set_enabled(self, enabled: bool) -> bool:
            return bool(enabled)

    class _StubNotifs:
        def __init__(self, _app) -> None:
            pass

    _stub_module("phonelink.desktop_integration.autostart", AutostartManager=_StubAutostart)
    _stub_module("phonelink.desktop_integration.notifications", GnomeNotificationBridge=_StubNotifs)
    _stub_module("phonelink.media.video_pipeline", VideoPipeline=object)
    _stub_module("phonelink.net.avahi", AvahiPublisher=object)
    _stub_module("phonelink.net.server", ControlServer=object)
    _stub_module("phonelink.net.sleep_monitor", SleepMonitor=object)
    _stub_module(
        "phonelink.security.identity",
        DeviceIdentity=object,
        TrustStore=object,
        load_or_create_identity=lambda _d: None,
    )
    _stub_module(
        "phonelink.security.pairing",
        PairingSession=object,
        list_candidate_lan_ips=lambda: [],
    )
    _stub_module("phonelink.ui.main_window", MainWindow=object)
    _stub_module("phonelink.ui.pairing_window", PairingWindow=object)
    return _IDLE_QUEUE


class _FakeBtHfpMonitor:
    def __init__(self, on_status_changed=None, preferred_device_name: str = "") -> None:
        self.on_status_changed = on_status_changed
        self.preferred_device_name = preferred_device_name
        self.started = 0
        self.stopped = 0
        self.preferred_history: list[str] = []
        self.dtmf_calls: list[str] = []
        self.dtmf_behavior: tuple[bool, str, bool] = (True, "ok", True)
        self.status = HfpAudioStatus()

    def start(self) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1

    def set_preferred_device_name(self, name: str) -> None:
        self.preferred_device_name = name
        self.preferred_history.append(name)

    def send_dtmf(self, digit: str, on_result=None) -> bool:
        self.dtmf_calls.append(digit)
        ok, reason, call_cb = self.dtmf_behavior
        if call_cb and on_result is not None:
            on_result(ok, reason)
        return ok


class _SpyNotifications:
    def __init__(self) -> None:
        self.sent: list[tuple] = []
        self.withdrawn: list[str] = []
        self.sent_sms: list[IncomingSmsAlert] = []
        self.withdrawn_sms: list[str] = []
        self.incoming_calls: list[CallState] = []
        self.withdrawn_calls: int = 0

    def send(self, item, icon_png=None) -> str:
        self.sent.append((item, icon_png))
        return item.key

    def withdraw(self, key: str) -> None:
        self.withdrawn.append(key)

    def withdraw_many(self, keys) -> None:
        self.withdrawn.extend(keys)

    def send_sms(self, alert: IncomingSmsAlert) -> str:
        self.sent_sms.append(alert)
        return f"sms-{alert.thread_id or alert.sender}"

    def withdraw_sms(self, thread_id: str) -> None:
        self.withdrawn_sms.append(thread_id)

    def send_incoming_call(self, call: CallState) -> str:
        self.incoming_calls.append(call)
        return "phonelink-incoming-call"

    def withdraw_incoming_call(self) -> None:
        self.withdrawn_calls += 1


class _FakeMainWindow:
    def __init__(self) -> None:
        self.active = True
        self.visible = True
        self.presented = 0
        self.visible_tab_name = "screen"
        self.on_tab_changed_hook = None
        self.active_sms_thread_id: str | None = None
        self.call_state_updates: list[CallState] = []
        self.bt_hfp_updates: list[HfpAudioStatus] = []
        self.call_log_updates: list[tuple[list[CallLogEntry], bool, bool]] = []
        self.calls_sims_updates: list[list[SmsSimInfo]] = []
        self.calls_contacts_updates: list[tuple[list[ContactEntry], bool]] = []
        self.focus_calls_count = 0
        self.stop_timers_count = 0
        self.sms_threads_updates: list[tuple] = []
        self.sms_messages_updates: list[tuple] = []
        self.contacts_updates: list[tuple] = []
        self.selected_focused_sms_threads: list[str] = []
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
        self.photos_updates: list[tuple] = []
        self.thumb_updates: list[tuple] = []
        self.lightbox_opens: list[tuple] = []
        self.photo_ready: list[tuple] = []
        self.photo_failed: list[tuple] = []

    def present(self) -> None:
        self.presented += 1

    def is_active(self) -> bool:
        return self.active

    def is_visible(self) -> bool:
        return self.visible

    def set_call_state(self, call_state: CallState) -> None:
        self.call_state_updates.append(call_state)

    def set_bt_hfp_status(self, status: HfpAudioStatus) -> None:
        self.bt_hfp_updates.append(status)

    def set_call_log(
        self,
        entries: list[CallLogEntry],
        *,
        permission_granted: bool,
        has_more: bool,
    ) -> None:
        self.call_log_updates.append((list(entries), permission_granted, has_more))

    def set_calls_sims(self, sims: list[SmsSimInfo]) -> None:
        self.calls_sims_updates.append(list(sims))

    def set_calls_contacts(
        self,
        contacts: list[ContactEntry],
        *,
        permission_granted: bool,
    ) -> None:
        self.calls_contacts_updates.append((list(contacts), permission_granted))

    def focus_calls_tab(self) -> None:
        self.focus_calls_count += 1
        self.visible_tab_name = "calls"
        if self.on_tab_changed_hook is not None:
            self.on_tab_changed_hook("calls")

    def stop_timers(self) -> None:
        self.stop_timers_count += 1

    def set_sms_threads(self, threads, *, sims, permission_granted: bool, has_more: bool) -> None:
        self.sms_threads_updates.append((list(threads), list(sims), permission_granted, has_more))

    def set_sms_messages(self, thread_id: str, messages, *, has_more: bool) -> None:
        self.sms_messages_updates.append((thread_id, list(messages), has_more))

    def set_contacts(self, contacts, *, permission_granted: bool) -> None:
        self.contacts_updates.append((list(contacts), permission_granted))

    def select_and_focus_sms_thread(self, thread_id: str) -> None:
        self.active_sms_thread_id = thread_id
        self.selected_focused_sms_threads.append(thread_id)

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

    def set_photos(self, photos, *, permission_granted: bool, partial_access: bool, has_more: bool, thumb_lookup=None) -> None:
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


def _sample_call_entry(
    entry_id: str = "201",
    number: str = "+15551234567",
    display_name: str = "Alice",
    call_type: str = "incoming",
    timestamp_ms: int = 1733068700000,
    duration_sec: int = 125,
    sub_id: int = 1,
) -> CallLogEntry:
    return CallLogEntry(
        entry_id=entry_id,
        number=number,
        display_name=display_name,
        call_type=call_type,
        timestamp_ms=timestamp_ms,
        duration_sec=duration_sec,
        sub_id=sub_id,
    )


def _drain_idle(queue: list[tuple]) -> None:
    while queue:
        fn, args = queue.pop(0)
        keep = fn(*args)
        assert keep is False, f"GLib.idle_add handler {fn!r} returned {keep!r}, expected False"


@contextlib.contextmanager
def _make_app():
    _install_gi_stubs_if_missing()
    import phonelink.app as app_mod

    local_idle: list[tuple] = []
    local_timers: list[tuple[int, int, object, tuple]] = []
    cancelled_timers: list[int] = []
    next_tid = [1]

    orig_idle_add = app_mod.GLib.idle_add
    orig_timeout_add = getattr(app_mod.GLib, "timeout_add", None)
    orig_source_remove = getattr(app_mod.GLib, "source_remove", None)
    orig_rct = app_mod.asyncio.run_coroutine_threadsafe
    orig_bt_cls = getattr(app_mod, "BluetoothHfpMonitor", None)

    def _capture_idle(fn, *args):
        local_idle.append((fn, args))
        return 1

    def _capture_timeout(interval: int, fn, *args):
        tid = next_tid[0]
        next_tid[0] += 1
        local_timers.append((tid, interval, fn, args))
        return tid

    def _capture_remove(tid: int) -> bool:
        cancelled_timers.append(tid)
        for i, entry in enumerate(local_timers):
            if entry[0] == tid:
                local_timers.pop(i)
                return True
        return False

    def _inline_rct(coro, _loop):
        coro_loop = asyncio.new_event_loop()
        try:
            res = coro_loop.run_until_complete(coro)
            fut = types.SimpleNamespace(
                cancelled=lambda: False,
                exception=lambda: None,
                result=lambda timeout=None: res,
                add_done_callback=lambda cb: cb(fut),
            )
            return fut
        except Exception as exc:
            err = exc
            fut = types.SimpleNamespace(
                cancelled=lambda: False,
                exception=lambda: err,
                result=lambda timeout=None: (_ for _ in ()).throw(err),
                add_done_callback=lambda cb: cb(fut),
            )
            return fut
        finally:
            coro_loop.close()

    app_mod.GLib.idle_add = _capture_idle
    app_mod.GLib.timeout_add = _capture_timeout  # type: ignore[attr-defined]
    app_mod.GLib.source_remove = _capture_remove  # type: ignore[attr-defined]
    app_mod.asyncio.run_coroutine_threadsafe = _inline_rct  # type: ignore[assignment]
    app_mod.BluetoothHfpMonitor = _FakeBtHfpMonitor  # type: ignore[attr-defined]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        app = app_mod.PhoneLinkApp(
            config_dir=tmp_path / "cfg",
            autostart_dir=tmp_path / "autostart",
            downloads_dir=tmp_path / "downloads",
            photos_cache_dir=tmp_path / "photos_cache",
        )
        win = _FakeMainWindow()
        server = _FakeServer()
        spy_notifs = _SpyNotifications()
        app._main_window = win  # type: ignore[assignment]
        app._ensure_main_window = lambda: win  # type: ignore[method-assign]
        app._server = server  # type: ignore[assignment]
        app._loop = _FakeLoop()  # type: ignore[assignment]
        app._notifications = spy_notifs  # type: ignore[assignment]
        app._connected = True
        app._connected_device_id = "aa" * 32
        try:
            yield (
                app_mod,
                app,
                win,
                server,
                spy_notifs,
                local_idle,
                local_timers,
                cancelled_timers,
            )
        finally:
            if hasattr(app, "_reset_calls_state"):
                app._reset_calls_state()
            app._reset_sms_state()
            app._clipboard_manager.cleanup()
            app_mod.GLib.idle_add = orig_idle_add
            if orig_timeout_add is not None:
                app_mod.GLib.timeout_add = orig_timeout_add  # type: ignore[attr-defined]
            if orig_source_remove is not None:
                app_mod.GLib.source_remove = orig_source_remove  # type: ignore[attr-defined]
            app_mod.asyncio.run_coroutine_threadsafe = orig_rct  # type: ignore[assignment]
            if orig_bt_cls is not None:
                app_mod.BluetoothHfpMonitor = orig_bt_cls  # type: ignore[attr-defined]


def test_do_startup_wires_bt_hfp_actions_and_shutdown():
    with _make_app() as (app_mod, app, win, server, _notifs, _idle, _timers, _cancelled):
        class _SpyServer:
            def __init__(self, **_kwargs):
                pass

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
        orig_hold = app.hold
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
        app.hold = lambda: None  # type: ignore[method-assign]

        try:
            app.do_startup()
            assert app._bt_hfp.started == 1
            for name in ("focus-calls", "call-answer", "call-decline"):
                assert app.lookup_action(name) is not None, f"Missing action app.{name}"
        finally:
            app.do_shutdown()
            app_mod.Adw = orig_adw
            app_mod.ControlServer = orig_server
            app_mod.load_or_create_identity = orig_identity
            app_mod.TrustStore = orig_trust
            app_mod.AvahiPublisher = orig_avahi
            app_mod.SleepMonitor = orig_sleep
            app.hold = orig_hold  # type: ignore[method-assign]

        assert app._bt_hfp.stopped == 1
        assert win.stop_timers_count == 1


def test_lazy_calls_tab_fetch_pagination_and_reconnect_auto_reload():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, _timers, _cancelled):
        app._on_tab_changed("device")
        assert server.sent_messages == []

        # First switch to calls sends call_log_request(limit=30, cursor="") and deduplicates in-flight.
        app._on_tab_changed("calls")
        app._on_tab_changed("calls")
        assert len(server.sent_messages) == 1
        assert server.sent_messages[0]["type"] == "call_log_request"
        assert server.sent_messages[0]["payload"] == {"limit": 30, "cursor": ""}

        # Deliver page 1 with has_more=True.
        e1 = _sample_call_entry("201", timestamp_ms=2000)
        asyncio.run(
            app._on_message(
                build_call_log_response(
                    permission_granted=True,
                    entries=[e1],
                    next_cursor="2000:201",
                    has_more=True,
                )
            )
        )
        _drain_idle(local_idle)

        assert app._store.call_log_loaded is True
        assert [e.entry_id for e in win.call_log_updates[-1][0]] == ["201"]
        assert win.call_log_updates[-1][1] is True
        assert win.call_log_updates[-1][2] is True

        # Revisiting calls tab does not re-fetch once loaded.
        server.sent_messages.clear()
        app._on_tab_changed("device")
        app._on_tab_changed("calls")
        assert not any(m["type"] == "call_log_request" for m in server.sent_messages)

        # Load More sends next_cursor and appends.
        app._on_calls_load_more()
        assert server.sent_messages[-1]["type"] == "call_log_request"
        assert server.sent_messages[-1]["payload"] == {"limit": 30, "cursor": "2000:201"}
        e2 = _sample_call_entry("200", timestamp_ms=1000)
        asyncio.run(
            app._on_message(
                build_call_log_response(
                    permission_granted=True,
                    entries=[e2],
                    next_cursor="",
                    has_more=False,
                )
            )
        )
        _drain_idle(local_idle)
        assert [e.entry_id for e in app._store.call_log_entries] == ["201", "200"]
        assert app._store.call_log_has_more is False

        # Reconnect while sitting on "calls" auto-reloads.
        win.visible_tab_name = "calls"
        app._connected = False
        app._handle_connection_change_on_main(False)
        server.sent_messages.clear()

        app._connected = True
        app._handle_connection_change_on_main(True)
        assert [m["type"] for m in server.sent_messages] == ["call_log_request"]
        assert server.sent_messages[0]["payload"] == {"limit": 30, "cursor": ""}

        # Reconnect while on "screen" remains lazy.
        win.visible_tab_name = "screen"
        app._connected = False
        app._handle_connection_change_on_main(False)
        server.sent_messages.clear()

        app._connected = True
        app._handle_connection_change_on_main(True)
        assert server.sent_messages == []


def test_incoming_call_notification_lifecycle_and_actions():
    with _make_app() as (_mod, app, win, server, spy_notifs, local_idle, _timers, _cancelled):
        app._register_actions()

        # Ringing raises urgent GNotification.
        asyncio.run(
            app._on_message(
                build_call_state(
                    state="ringing",
                    call_id="call-1",
                    number="+15551234567",
                    display_name="Alice",
                    direction="incoming",
                    started_at_ms=0,
                    muted=False,
                    bt_hfp_active=True,
                )
            )
        )
        _drain_idle(local_idle)
        assert len(spy_notifs.incoming_calls) == 1
        assert spy_notifs.incoming_calls[0].call_id == "call-1"
        assert spy_notifs.withdrawn_calls == 0
        assert win.call_state_updates[-1].state == "ringing"

        # app.call-answer / app.call-decline send call_action.
        app.lookup_action("call-answer").activate(None)
        assert server.sent_messages[-1]["type"] == "call_action"
        assert server.sent_messages[-1]["payload"] == {
            "action": "answer",
            "number": "",
            "digit": "",
            "sub_id": -1,
        }
        app.lookup_action("call-decline").activate(None)
        assert server.sent_messages[-1]["type"] == "call_action"
        assert server.sent_messages[-1]["payload"] == {
            "action": "decline",
            "number": "",
            "digit": "",
            "sub_id": -1,
        }

        # app.focus-calls presents window, focuses tab, and lazily fetches call log.
        server.sent_messages.clear()
        app.lookup_action("focus-calls").activate(None)
        assert win.presented == 1
        assert win.focus_calls_count == 1
        assert win.visible_tab_name == "calls"
        assert [m["type"] for m in server.sent_messages] == ["call_log_request"]

        # Transitioning ringing -> active withdraws notification.
        asyncio.run(
            app._on_message(
                build_call_state(
                    state="active",
                    call_id="call-1",
                    number="+15551234567",
                    display_name="Alice",
                    direction="incoming",
                    started_at_ms=1733068800000,
                    muted=False,
                    bt_hfp_active=True,
                )
            )
        )
        _drain_idle(local_idle)
        assert spy_notifs.withdrawn_calls == 1

        # Second ringing call -> idle withdraws notification.
        asyncio.run(
            app._on_message(
                build_call_state(
                    state="ringing",
                    call_id="call-2",
                    number="+15559876543",
                    display_name="Bob",
                    direction="incoming",
                    started_at_ms=0,
                    muted=False,
                    bt_hfp_active=False,
                )
            )
        )
        _drain_idle(local_idle)
        assert len(spy_notifs.incoming_calls) == 2

        asyncio.run(app._on_message(build_call_state(state="idle")))
        _drain_idle(local_idle)
        assert spy_notifs.withdrawn_calls == 2

        # Third ringing call -> disconnect withdraws notification.
        asyncio.run(
            app._on_message(
                build_call_state(
                    state="ringing",
                    call_id="call-3",
                    number="+15550001111",
                    display_name="",
                    direction="incoming",
                    started_at_ms=0,
                    muted=False,
                    bt_hfp_active=False,
                )
            )
        )
        _drain_idle(local_idle)
        assert len(spy_notifs.incoming_calls) == 3

        asyncio.run(app._on_connection_change(False, None))
        _drain_idle(local_idle)
        assert spy_notifs.withdrawn_calls == 3
        assert app._store.call_state == CallState.idle()


def test_dial_transient_state_and_rejection_revert():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, _timers, _cancelled):
        # 1. Dial succeeds in sending -> optimistic dialing state with call_id="pending-dial".
        app._on_call_action_from_ui("dial", "+15551234567", "", 2)
        assert app._store.call_state.state == "dialing"
        assert app._store.call_state.call_id == "pending-dial"
        assert app._store.call_state.number == "+15551234567"
        assert win.call_state_updates[-1].state == "dialing"
        assert server.sent_messages[-1]["type"] == "call_action"
        assert server.sent_messages[-1]["payload"] == {
            "action": "dial",
            "number": "+15551234567",
            "digit": "",
            "sub_id": 2,
        }

        # 2. Rejected call_action_result reverts pending-dial and shows toast.
        asyncio.run(
            app._on_message(build_call_action_result("dial", False, "permission_denied"))
        )
        _drain_idle(local_idle)
        assert app._store.call_state == CallState.idle()
        assert win.call_state_updates[-1].state == "idle"
        assert len(win.toasts) == 1

        # 3. Stale rejection must NOT revert a real Android-reported dialing call.
        win.toasts.clear()
        asyncio.run(
            app._on_message(
                build_call_state(
                    state="dialing",
                    call_id="real-call-9",
                    number="+15551234567",
                    display_name="Alice",
                    direction="outgoing",
                    started_at_ms=0,
                    muted=False,
                    bt_hfp_active=False,
                )
            )
        )
        _drain_idle(local_idle)
        asyncio.run(app._on_message(build_call_action_result("dial", False, "error")))
        _drain_idle(local_idle)
        assert app._store.call_state.call_id == "real-call-9"
        assert len(win.toasts) == 1

        # 4. send_control_safe=False does not flash dialing and shows toast.
        asyncio.run(app._on_message(build_call_state(state="idle")))
        _drain_idle(local_idle)
        win.toasts.clear()
        win.call_state_updates.clear()
        server.sent_messages.clear()
        app._connected = False
        app._on_call_action_from_ui("dial", "+15559998888", "", -1)
        assert server.sent_messages == []
        assert app._store.call_state == CallState.idle()
        assert win.call_state_updates == []
        assert len(win.toasts) == 1


def test_do_shutdown_withdraws_active_incoming_call_notification():
    with _make_app() as (app_mod, app, _win, _server, spy_notifs, local_idle, _timers, _cancelled):
        orig_adw = app_mod.Adw
        orig_hold = app.hold
        orig_bt_cls = app_mod.BluetoothHfpMonitor
        app_mod.Adw = types.SimpleNamespace(  # type: ignore[assignment]
            Application=types.SimpleNamespace(
                do_startup=lambda _self: None,
                do_shutdown=lambda _self: None,
            )
        )
        app.hold = lambda: None  # type: ignore[method-assign]
        app_mod.BluetoothHfpMonitor = _FakeBtHfpMonitor  # type: ignore[attr-defined]

        try:
            asyncio.run(
                app._on_message(
                    build_call_state(
                        state="ringing",
                        call_id="call-shutdown",
                        number="+15551234567",
                        display_name="Alice",
                        direction="incoming",
                        started_at_ms=0,
                        muted=False,
                        bt_hfp_active=False,
                    )
                )
            )
            _drain_idle(local_idle)
            assert len(spy_notifs.incoming_calls) == 1
            assert spy_notifs.withdrawn_calls == 0

            app.do_shutdown()
            assert spy_notifs.withdrawn_calls == 1
        finally:
            app_mod.Adw = orig_adw
            app.hold = orig_hold  # type: ignore[method-assign]
            app_mod.BluetoothHfpMonitor = orig_bt_cls  # type: ignore[attr-defined]


def test_send_dtmf_routes_to_bt_hfp_and_toasts_on_failure_without_double_toast():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, _timers, _cancelled):
        # Success via direct call and via on_call_action("dtmf").
        app._bt_hfp.dtmf_behavior = (True, "ok", True)
        app._on_send_dtmf_from_ui("5")
        app._on_call_action_from_ui("dtmf", "", "#", -1)
        assert app._bt_hfp.dtmf_calls == ["5", "#"]
        assert server.sent_messages == []
        _drain_idle(local_idle)
        assert win.toasts == []

        # Failure with callback fired -> exactly one toast on main loop.
        app._bt_hfp.dtmf_behavior = (False, "hfp_unavailable", True)
        app._on_send_dtmf_from_ui("9")
        _drain_idle(local_idle)
        assert len(win.toasts) == 1

        # Failure returning False without calling callback -> still shows one toast.
        win.toasts.clear()
        app._bt_hfp.dtmf_behavior = (False, "hfp_unavailable", False)
        app._on_send_dtmf_from_ui("*")
        _drain_idle(local_idle)
        assert len(win.toasts) == 1


def test_calls_changed_debounce_contacts_sims_and_bt_hfp_preserved_on_disconnect():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, local_timers, cancelled_timers):
        # Seed call log so calls_loaded=True and debounce timer activates.
        asyncio.run(
            app._on_message(
                build_call_log_response(
                    permission_granted=True,
                    entries=[_sample_call_entry("201")],
                    next_cursor="",
                    has_more=False,
                )
            )
        )
        _drain_idle(local_idle)

        # Two rapid calls_changed events coalesce to a single 400ms timer.
        asyncio.run(app._on_message(build_calls_changed("call_log_changed")))
        asyncio.run(app._on_message(build_calls_changed("permission_changed")))
        _drain_idle(local_idle)
        refresh_timers = [t for t in local_timers if t[1] == 400]
        assert len(refresh_timers) == 1
        assert len(cancelled_timers) == 1
        _tid, _iv, fn, args = refresh_timers[0]
        local_timers.remove(refresh_timers[0])
        assert fn(*args) is False
        assert [m["type"] for m in server.sent_messages] == ["call_log_request"]
        server.sent_messages.clear()

        # Forward contacts_search_response to both MessagesView and CallsView.
        asyncio.run(
            app._on_message(
                build_contacts_search_response(
                    permission_granted=True,
                    contacts=[ContactEntry("c-1", "Alice", "+15551234567", "Mobile")],
                )
            )
        )
        _drain_idle(local_idle)
        assert len(win.contacts_updates) == 1
        assert len(win.calls_contacts_updates) == 1
        assert [c.display_name for c in win.calls_contacts_updates[-1][0]] == ["Alice"]

        # Forward sms_sims to CallsView whenever sms_threads_response applies.
        sim = SmsSimInfo(sub_id=2, display_name="Work SIM", slot_index=1, is_default=True)
        asyncio.run(
            app._on_message(
                build_sms_threads_response(
                    permission_granted=True,
                    sims=[sim],
                    threads=[
                        SmsThread(
                            thread_id="1",
                            address="+15551234567",
                            display_name="Alice",
                            snippet="Hi",
                            timestamp_ms=1000,
                            is_mms=False,
                            is_group=False,
                            unread_hint=False,
                            sub_id=2,
                        )
                    ],
                    next_cursor="",
                    has_more=False,
                )
            )
        )
        _drain_idle(local_idle)
        assert len(win.calls_sims_updates) == 1
        assert win.calls_sims_updates[-1] == [sim]

        # hello updates BluetoothHfpMonitor preferred_device_name on main loop.
        asyncio.run(
            app._on_message(
                make_message(
                    "hello",
                    {
                        "channel": "control",
                        "session_id": "s1",
                        "device_id": "aa" * 32,
                        "device_name": "Xiaomi 12",
                        "app_version": "0.1.0",
                        "capabilities": ["calls"],
                    },
                )
            )
        )
        _drain_idle(local_idle)
        assert "Xiaomi 12" in app._bt_hfp.preferred_history

        # Bluetooth HFP status updates are marshaled via GLib.idle_add and preserved across disconnect.
        hfp = HfpAudioStatus(
            bt_connected=True,
            hfp_available=True,
            sco_active=False,
            dtmf_supported=True,
            device_address="11:22:33:44:55:66",
            device_name="Xiaomi 12",
            gateway_path="/org/pipewire/Telephony/ag0",
            transport_state="idle",
            codec=2,
        )
        app._on_bt_hfp_status_changed(hfp)
        assert app._store.bt_hfp_status == HfpAudioStatus()
        _drain_idle(local_idle)
        assert app._store.bt_hfp_status == hfp
        assert win.bt_hfp_updates[-1] == hfp

        # Disconnect cancels pending calls timer, clears call_log, preserves bt_hfp_status.
        app._schedule_calls_refresh()
        assert any(t[1] == 400 for t in local_timers)
        asyncio.run(app._on_connection_change(False, None))
        _drain_idle(local_idle)
        assert local_timers == []
        assert app._store.call_log_loaded is False
        assert app._store.call_log_entries == []
        assert app._store.bt_hfp_status == hfp


def _run_all() -> None:
    tests = [
        fn
        for name, fn in list(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"ALL {len(tests)} PASSED")


if __name__ == "__main__":
    _run_all()
