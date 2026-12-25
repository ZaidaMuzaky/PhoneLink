"""Tests for Phase 3 Plan 1 PhoneLinkApp SMS & Contacts wiring (runnable with or without gi/GTK4/pytest)."""

from __future__ import annotations

import asyncio
import contextlib
import re
import sys
import tempfile
import types
from pathlib import Path

from phonelink.state.models import (
    ContactEntry,
    SmsMessage,
    SmsSimInfo,
    SmsThread,
    build_contacts_search_response,
    build_sms_changed,
    build_sms_messages_response,
    build_sms_send_result,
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

    def set_default_action_and_target(self, *_args) -> None:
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


class _SpyNotifications:
    def __init__(self) -> None:
        self.sent_sms: list[IncomingSmsAlert] = []
        self.withdrawn_sms: list[str] = []
        self.sent: list[tuple] = []
        self.withdrawn: list[str] = []
        self.incoming_calls: list[object] = []
        self.withdrawn_calls = 0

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

    def send_incoming_call(self, call) -> str:
        self.incoming_calls.append(call)
        return "phonelink-incoming-call"

    def withdraw_incoming_call(self) -> None:
        self.withdrawn_calls += 1


class _FakeViewStack:
    def __init__(self, win: _FakeMainWindow) -> None:
        self._win = win

    def set_visible_child_name(self, name: str) -> None:
        self._win.visible_tab_name = name
        if self._win.on_tab_changed_hook is not None:
            self._win.on_tab_changed_hook(name)


class _FakeMainWindow:
    def __init__(self) -> None:
        self.active = True
        self.visible = True
        self.presented = 0
        self.visible_tab_name = "screen"
        self._view_stack = _FakeViewStack(self)
        self.active_sms_thread_id: str | None = None
        self.sms_threads_updates: list[tuple[list[SmsThread], list[SmsSimInfo], bool, bool]] = []
        self.sms_messages_updates: list[tuple[str, list[SmsMessage], bool]] = []
        self.contacts_updates: list[tuple[list[ContactEntry], bool]] = []
        self.selected_focused_sms_threads: list[str] = []
        self.on_sms_select_thread_hook = None
        self.on_tab_changed_hook = None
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
        self.call_state_updates: list[object] = []
        self.bt_hfp_updates: list[object] = []
        self.call_log_updates: list[tuple] = []
        self.calls_sims_updates: list[list[object]] = []
        self.calls_contacts_updates: list[tuple] = []
        self.focus_calls_count = 0
        self.stop_timers_count = 0

    def present(self) -> None:
        self.presented += 1

    def is_active(self) -> bool:
        return self.active

    def is_visible(self) -> bool:
        return self.visible

    def set_sms_threads(
        self,
        threads: list[SmsThread],
        *,
        sims: list[SmsSimInfo],
        permission_granted: bool,
        has_more: bool,
    ) -> None:
        self.sms_threads_updates.append((list(threads), list(sims), permission_granted, has_more))

    def set_sms_messages(
        self,
        thread_id: str,
        messages: list[SmsMessage],
        *,
        has_more: bool,
    ) -> None:
        if self.active_sms_thread_id is not None and thread_id != self.active_sms_thread_id:
            return
        if self.active_sms_thread_id is None:
            self.active_sms_thread_id = thread_id
        self.sms_messages_updates.append((thread_id, list(messages), has_more))

    def migrate_active_sms_thread(self, old_thread_id: str, new_thread_id: str) -> bool:
        if (
            not old_thread_id
            or not new_thread_id
            or old_thread_id == new_thread_id
            or self.active_sms_thread_id != old_thread_id
        ):
            return False
        self.active_sms_thread_id = new_thread_id
        return True

    def set_contacts(
        self,
        contacts: list[ContactEntry],
        *,
        permission_granted: bool,
    ) -> None:
        self.contacts_updates.append((list(contacts), permission_granted))

    def select_and_focus_sms_thread(self, thread_id: str) -> None:
        self.active_sms_thread_id = thread_id
        self.selected_focused_sms_threads.append(thread_id)
        if self.on_sms_select_thread_hook is not None:
            self.on_sms_select_thread_hook(thread_id)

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


def _sample_sim(sub_id: int = 1, name: str = "SIM 1", *, is_default: bool = True) -> SmsSimInfo:
    return SmsSimInfo(sub_id=sub_id, display_name=name, slot_index=0, is_default=is_default)


def _sample_thread(
    thread_id: str = "12",
    address: str = "+15551234567",
    display_name: str = "Alice",
    snippet: str = "Hello",
    timestamp_ms: int = 1733068795000,
    *,
    unread_hint: bool = False,
) -> SmsThread:
    return SmsThread(
        thread_id=thread_id,
        address=address,
        display_name=display_name,
        snippet=snippet,
        timestamp_ms=timestamp_ms,
        is_mms=False,
        is_group=False,
        unread_hint=unread_hint,
        sub_id=1,
    )


def _sample_message(
    msg_id: str = "sms:101",
    thread_id: str = "12",
    direction: str = "incoming",
    body: str = "Hi there",
    timestamp_ms: int = 1733068795000,
    status: str = "received",
) -> SmsMessage:
    return SmsMessage(
        msg_id=msg_id,
        thread_id=thread_id,
        direction=direction,
        body=body,
        timestamp_ms=timestamp_ms,
        is_mms=False,
        status=status,
        sub_id=1,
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
    sent_notifs: list[tuple[str, object]] = []
    next_tid = [1]

    orig_idle_add = app_mod.GLib.idle_add
    orig_timeout_add = getattr(app_mod.GLib, "timeout_add", None)
    orig_source_remove = getattr(app_mod.GLib, "source_remove", None)
    orig_rct = app_mod.asyncio.run_coroutine_threadsafe
    orig_send_notif = app_mod.PhoneLinkApp.send_notification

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
        fut: asyncio.Future[object] | types.SimpleNamespace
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
    app_mod.PhoneLinkApp.send_notification = lambda _self, nid, notif: sent_notifs.append((nid, notif))  # type: ignore[method-assign]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        app = app_mod.PhoneLinkApp(
            config_dir=tmp_path / "cfg",
            autostart_dir=tmp_path / "autostart",
            downloads_dir=tmp_path / "downloads",
            photos_cache_dir=tmp_path / "photos_cache",
        )
        win = _FakeMainWindow()
        win.on_sms_select_thread_hook = app._on_sms_select_thread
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
                sent_notifs,
                tmp_path,
            )
        finally:
            app._reset_sms_state()
            app._clipboard_manager.cleanup()
            app_mod.GLib.idle_add = orig_idle_add
            if orig_timeout_add is not None:
                app_mod.GLib.timeout_add = orig_timeout_add  # type: ignore[attr-defined]
            if orig_source_remove is not None:
                app_mod.GLib.source_remove = orig_source_remove  # type: ignore[attr-defined]
            app_mod.asyncio.run_coroutine_threadsafe = orig_rct  # type: ignore[assignment]
            app_mod.PhoneLinkApp.send_notification = orig_send_notif  # type: ignore[method-assign]


def test_lazy_fetch_on_messages_tab_switch_and_pagination():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, _timers, _cancelled, _sn, _tmp):
        # Switching to other tabs does not fetch SMS.
        app._on_tab_changed("device")
        assert server.sent_messages == []

        # First switch to "messages" sends sms_threads_request(limit=30, cursor="").
        app._on_tab_changed("messages")
        assert len(server.sent_messages) == 1
        req = server.sent_messages[0]
        assert req["type"] == "sms_threads_request"
        assert req["payload"] == {"limit": 30, "cursor": ""}

        # Deliver page 1 response with has_more=True.
        t1 = _sample_thread("12", timestamp_ms=2000, unread_hint=True)
        resp1 = build_sms_threads_response(
            permission_granted=True,
            sims=[_sample_sim()],
            threads=[t1],
            next_cursor="2000:12",
            has_more=True,
        )
        asyncio.run(app._on_message(resp1))
        _drain_idle(local_idle)

        assert app._store.sms_loaded is True
        assert len(win.sms_threads_updates) == 1
        threads, sims, perm, has_more = win.sms_threads_updates[-1]
        assert [t.thread_id for t in threads] == ["12"]
        assert len(sims) == 1
        assert perm is True
        assert has_more is True

        # Switching away and back does not re-fetch once loaded.
        server.sent_messages.clear()
        app._on_tab_changed("photos")
        app._on_tab_changed("messages")
        assert not any(m["type"] == "sms_threads_request" for m in server.sent_messages)

        # Load More sends next_cursor and appends.
        app._on_sms_load_more_threads()
        assert server.sent_messages[-1]["type"] == "sms_threads_request"
        assert server.sent_messages[-1]["payload"] == {"limit": 30, "cursor": "2000:12"}

        t2 = _sample_thread("11", timestamp_ms=1000)
        resp2 = build_sms_threads_response(
            permission_granted=True,
            sims=[_sample_sim()],
            threads=[t2],
            next_cursor="",
            has_more=False,
        )
        asyncio.run(app._on_message(resp2))
        _drain_idle(local_idle)
        assert [t.thread_id for t in app._store.sms_threads] == ["12", "11"]
        assert app._store.sms_threads_has_more is False


def test_select_thread_and_focus_sms_thread_action():
    with _make_app() as (app_mod, app, win, server, spy_notifs, local_idle, _timers, _cancelled, _sn, _tmp):
        # Seed unread thread.
        resp = build_sms_threads_response(
            permission_granted=True,
            sims=[_sample_sim()],
            threads=[_sample_thread("12", unread_hint=True)],
            next_cursor="",
            has_more=False,
        )
        asyncio.run(app._on_message(resp))
        _drain_idle(local_idle)
        assert app._store.sms_threads[0].unread_hint is True

        # Test focus-sms-thread when sms_loaded is False and view stack emits tab change synchronously.
        app._store._sms_loaded = False
        app._sms_threads_fetching = False
        server.sent_messages.clear()
        win.visible_tab_name = "screen"
        win.on_tab_changed_hook = app._on_tab_changed
        app._on_focus_sms_thread_action(None, app_mod.GLib.Variant.new_string("12"))
        thread_reqs = [m for m in server.sent_messages if m["type"] == "sms_threads_request"]
        assert len(thread_reqs) == 1
        assert win.presented == 1
        assert win.visible_tab_name == "messages"
        assert win.selected_focused_sms_threads == ["12"]
        assert "12" in spy_notifs.withdrawn_sms
        assert app._store.sms_threads[0].unread_hint is False

        msg_reqs = [m for m in server.sent_messages if m["type"] == "sms_messages_request"]
        assert len(msg_reqs) == 1
        assert msg_reqs[0]["payload"] == {"thread_id": "12", "limit": 50, "cursor": ""}

        # Deliver messages page with has_more=True, then test load more messages.
        m2 = _sample_message("sms:102", "12", body="Second", timestamp_ms=2000)
        m_resp1 = build_sms_messages_response(
            permission_granted=True,
            thread_id="12",
            messages=[m2],
            next_cursor="2000:204",
            has_more=True,
        )
        asyncio.run(app._on_message(m_resp1))
        _drain_idle(local_idle)
        assert [m.msg_id for m in win.sms_messages_updates[-1][1]] == ["sms:102"]
        assert win.sms_messages_updates[-1][2] is True

        app._on_sms_load_more_messages("12")
        assert server.sent_messages[-1]["payload"] == {
            "thread_id": "12",
            "limit": 50,
            "cursor": "2000:204",
        }
        m1 = _sample_message("sms:101", "12", body="First", timestamp_ms=1000)
        m_resp2 = build_sms_messages_response(
            permission_granted=True,
            thread_id="12",
            messages=[m1],
            next_cursor="",
            has_more=False,
        )
        asyncio.run(app._on_message(m_resp2))
        _drain_idle(local_idle)
        assert [m.msg_id for m in app._store.get_sms_messages("12")] == ["sms:101", "sms:102"]


def test_optimistic_send_sms_sent_delivered_and_new_conversation_migration():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, local_timers, _cancelled, _sn, _tmp):
        # Mark SMS loaded so migration into unknown thread "42" schedules a 400ms refresh.
        asyncio.run(
            app._on_message(
                build_sms_threads_response(
                    permission_granted=True,
                    sims=[_sample_sim()],
                    threads=[_sample_thread("12")],
                    next_cursor="",
                    has_more=False,
                )
            )
        )
        _drain_idle(local_idle)
        server.sent_messages.clear()

        # New conversation uses normalized synthetic new:<addr> in MessagesView, so pass thread_id="" to store.
        win.active_sms_thread_id = "new:+15551234567"
        app._on_send_sms_from_ui("+1 555-123-4567", "Hello Alice!", 2)

        assert len(server.sent_messages) == 1
        sent_msg = server.sent_messages[0]
        assert sent_msg["type"] == "sms_send_request"
        req_id = sent_msg["payload"]["request_id"]
        assert re.fullmatch(r"sms-[0-9a-f]{16}", req_id) is not None
        assert sent_msg["payload"]["address"] == "+1 555-123-4567"
        assert sent_msg["payload"]["body"] == "Hello Alice!"
        assert sent_msg["payload"]["sub_id"] == 2

        pending_before = app._store.get_sms_messages("new:+15551234567")
        assert len(pending_before) == 1
        assert pending_before[0].status == "sending"
        assert pending_before[0].msg_id == req_id
        assert win.sms_messages_updates[-1][0] == "new:+15551234567"
        assert win.sms_messages_updates[-1][1][0].status == "sending"

        # Result "sent" migrates active UI thread and store bubble to real thread_id "42".
        res_sent = build_sms_send_result(req_id, "sent", error="", msg_id_sms="", thread_id="42")
        asyncio.run(app._on_message(res_sent))
        _drain_idle(local_idle)
        assert win.active_sms_thread_id == "42"
        assert app._store.get_sms_messages("new:+15551234567") == []
        migrated = app._store.get_sms_messages("42")
        assert len(migrated) == 1
        assert migrated[0].status == "sent"
        assert migrated[0].error == ""
        assert win.sms_messages_updates[-1][0] == "42"
        assert len(win.sms_messages_updates[-1][1]) == 1
        assert win.sms_messages_updates[-1][1][0].status == "sent"
        assert any(t[1] == 400 for t in local_timers)

        # Result "delivered" advances status and delivers update to active UI thread "42".
        res_deliv = build_sms_send_result(req_id, "delivered", error="", msg_id_sms="", thread_id="42")
        asyncio.run(app._on_message(res_deliv))
        _drain_idle(local_idle)
        delivered = app._store.get_sms_messages("42")
        assert len(delivered) == 1
        assert delivered[0].status == "delivered"
        assert win.sms_messages_updates[-1][0] == "42"
        assert len(win.sms_messages_updates[-1][1]) == 1
        assert win.sms_messages_updates[-1][1][0].status == "delivered"


def test_optimistic_send_sms_migration_leaves_switched_active_thread_untouched():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, _timers, _cancelled, _sn, _tmp):
        win.active_sms_thread_id = "new:+15551234567"
        app._on_send_sms_from_ui("+1 555-123-4567", "Hello Alice!", 2)
        req_id = server.sent_messages[0]["payload"]["request_id"]
        updates_before = len(win.sms_messages_updates)

        # User switched to existing thread "99" before sms_send_result arrived.
        win.active_sms_thread_id = "99"
        res_sent = build_sms_send_result(req_id, "sent", error="", msg_id_sms="", thread_id="42")
        asyncio.run(app._on_message(res_sent))
        _drain_idle(local_idle)

        assert win.active_sms_thread_id == "99"
        assert len(win.sms_messages_updates) == updates_before
        assert app._store.get_sms_messages("42")[0].status == "sent"


def test_optimistic_send_sms_failure_when_send_control_safe_returns_false():
    with _make_app() as (_mod, app, win, server, _notifs, _idle, _timers, _cancelled, _sn, _tmp):
        win.active_sms_thread_id = "12"
        app._connected = False  # Forces send_control_safe -> False
        app._on_send_sms_from_ui("+15551234567", "Offline msg", 1)

        assert server.sent_messages == []
        msgs = app._store.get_sms_messages("12")
        assert len(msgs) == 1
        assert msgs[0].status == "failed"
        assert msgs[0].error == "send_error"
        assert win.sms_messages_updates[-1][0] == "12"
        assert win.sms_messages_updates[-1][1][0].status == "failed"


def test_incoming_sms_popup_suppression_rules():
    with _make_app() as (_mod, app, win, _server, spy_notifs, local_idle, _timers, _cancelled, _sn, _tmp):
        incoming = build_sms_changed(
            reason="sms_received",
            thread_id="12",
            sender="+15551234567",
            display_name="Alice",
            body_preview="Dinner?",
        )

        # Case 1: Active, visible, on "messages", viewing exact thread "12" -> suppressed.
        win.active = True
        win.visible = True
        win.visible_tab_name = "messages"
        win.active_sms_thread_id = "12"
        asyncio.run(app._on_message(incoming))
        _drain_idle(local_idle)
        assert spy_notifs.sent_sms == []

        # Case 2: Viewing another thread "99" -> fires popup.
        win.active_sms_thread_id = "99"
        asyncio.run(app._on_message(incoming))
        _drain_idle(local_idle)
        assert len(spy_notifs.sent_sms) == 1
        assert spy_notifs.sent_sms[-1].thread_id == "12"

        # Case 3: On another tab -> fires popup.
        win.visible_tab_name = "photos"
        win.active_sms_thread_id = "12"
        asyncio.run(app._on_message(incoming))
        _drain_idle(local_idle)
        assert len(spy_notifs.sent_sms) == 2

        # Case 4: Window hidden -> fires popup.
        win.visible_tab_name = "messages"
        win.visible = False
        asyncio.run(app._on_message(incoming))
        _drain_idle(local_idle)
        assert len(spy_notifs.sent_sms) == 3

        # Case 5: Window inactive -> fires popup.
        win.visible = True
        win.active = False
        asyncio.run(app._on_message(incoming))
        _drain_idle(local_idle)
        assert len(spy_notifs.sent_sms) == 4


def test_debounced_refresh_contacts_search_and_disconnect_cleanup():
    with _make_app() as (_mod, app, win, server, _notifs, local_idle, local_timers, cancelled_timers, _sn, _tmp):
        # Load threads first so sms_loaded=True and refresh debounce activates.
        asyncio.run(
            app._on_message(
                build_sms_threads_response(
                    permission_granted=True,
                    sims=[_sample_sim()],
                    threads=[_sample_thread("12")],
                    next_cursor="",
                    has_more=False,
                )
            )
        )
        _drain_idle(local_idle)
        win.active_sms_thread_id = "12"

        # Multiple sms_changed events debounce to a single 400ms timer.
        asyncio.run(app._on_message(build_sms_changed("sms_store_changed", thread_id="12")))
        asyncio.run(app._on_message(build_sms_changed("sms_store_changed", thread_id="12")))
        _drain_idle(local_idle)
        refresh_timers = [t for t in local_timers if t[1] == 400]
        assert len(refresh_timers) == 1
        assert len(cancelled_timers) == 1

        # Fire refresh timer -> requests threads + active thread messages.
        tid, _iv, fn, args = refresh_timers[0]
        local_timers.remove(refresh_timers[0])
        assert fn(*args) is False
        types_sent = [m["type"] for m in server.sent_messages]
        assert "sms_threads_request" in types_sent
        assert "sms_messages_request" in types_sent
        server.sent_messages.clear()

        # Debounced contacts search (250ms).
        app._on_search_contacts_from_ui("A")
        app._on_search_contacts_from_ui("Alice")
        search_timers = [t for t in local_timers if t[1] == 250]
        assert len(search_timers) == 1
        _stid, _siv, sfn, sargs = search_timers[0]
        local_timers.remove(search_timers[0])
        assert sfn(*sargs) is False
        assert len(server.sent_messages) == 1
        assert server.sent_messages[0]["type"] == "contacts_search_request"
        assert server.sent_messages[0]["payload"] == {"query": "Alice", "limit": 20}

        # Contacts response delivered to UI.
        c_resp = build_contacts_search_response(
            permission_granted=True,
            contacts=[ContactEntry("c-1", "Alice", "+15551234567", "Mobile")],
        )
        asyncio.run(app._on_message(c_resp))
        _drain_idle(local_idle)
        assert len(win.contacts_updates) == 1
        assert [c.display_name for c in win.contacts_updates[-1][0]] == ["Alice"]

        # Schedule both timers and disconnect -> cancels timers and resets store SMS state.
        app._schedule_sms_refresh()
        app._on_search_contacts_from_ui("Bob")
        assert len(local_timers) == 2
        asyncio.run(app._on_connection_change(False, None))
        _drain_idle(local_idle)
        assert local_timers == []
        assert app._store.sms_loaded is False
        assert app._store.sms_threads == []
        assert app._store.contacts == []


def test_do_startup_registers_focus_sms_thread_action():
    with _make_app() as (app_mod, app, _win, server, _notifs, _idle, _timers, _cancelled, _sn, _tmp):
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
        app.hold = lambda: None  # type: ignore[method-assign]
        app._bt_hfp.start = lambda: None  # type: ignore[method-assign]
        app._bt_hfp.stop = lambda: None  # type: ignore[method-assign]

        try:
            app.do_startup()
            action = app.lookup_action("focus-sms-thread")
            assert action is not None
            if _USING_STUBS:
                assert action.param_type.signature == "s"
            else:
                assert action.get_parameter_type().dup_string() == "s"
        finally:
            app.do_shutdown()
            app_mod.Adw = orig_adw
            app_mod.ControlServer = orig_server
            app_mod.load_or_create_identity = orig_identity
            app_mod.TrustStore = orig_trust
            app_mod.AvahiPublisher = orig_avahi
            app_mod.SleepMonitor = orig_sleep
            app.hold = orig_hold
            app._bt_hfp.start = orig_bt_start  # type: ignore[method-assign]
            app._bt_hfp.stop = orig_bt_stop  # type: ignore[method-assign]


def test_send_sms_over_max_length_shows_toast_without_pending_bubble():
    from phonelink.state.models import SMS_SEND_BODY_MAX_CHARS

    with _make_app() as (_mod, app, win, server, _notifs, _idle, _timers, _cancelled, _sn, _tmp):
        win.active_sms_thread_id = "12"
        app._on_send_sms_from_ui("+15551234567", "x" * (SMS_SEND_BODY_MAX_CHARS + 1), 1)
        assert server.sent_messages == []
        assert app._store.get_sms_messages("12") == []
        assert len(win.toasts) == 1


def test_search_contacts_over_max_length_clamps_cleanly():
    from phonelink.state.models import CONTACTS_SEARCH_QUERY_MAX_CHARS

    with _make_app() as (_mod, app, _win, server, _notifs, _idle, local_timers, _cancelled, _sn, _tmp):
        app._on_search_contacts_from_ui("a" * (CONTACTS_SEARCH_QUERY_MAX_CHARS + 50))
        search_timers = [t for t in local_timers if t[1] == 250]
        assert len(search_timers) == 1
        _tid, _iv, sfn, sargs = search_timers[0]
        local_timers.remove(search_timers[0])
        assert sfn(*sargs) is False
        assert len(server.sent_messages) == 1
        sent_query = server.sent_messages[0]["payload"]["query"]
        assert len(sent_query) == CONTACTS_SEARCH_QUERY_MAX_CHARS
        assert sent_query == "a" * CONTACTS_SEARCH_QUERY_MAX_CHARS


def test_tab_changed_messages_ignores_duplicate_inflight_request():
    with _make_app() as (_mod, app, _win, server, _notifs, _idle, _timers, _cancelled, _sn, _tmp):
        app._on_tab_changed("messages")
        app._on_tab_changed("messages")
        assert len([m for m in server.sent_messages if m["type"] == "sms_threads_request"]) == 1


def test_reconnect_auto_reloads_visible_messages_and_photos_tab_only():
    with _make_app() as (_mod, app, win, server, _notifs, _idle, _timers, _cancelled, _sn, _tmp):
        # 1. Sitting on Messages tab: disconnect then reconnect auto-reloads SMS threads.
        win.visible_tab_name = "messages"
        app._connected = False
        app._handle_connection_change_on_main(False)
        server.sent_messages.clear()

        app._connected = True
        app._handle_connection_change_on_main(True)
        assert [m["type"] for m in server.sent_messages] == ["sms_threads_request"]

        # 2. Sitting on Photos tab: disconnect then reconnect auto-reloads Photos list.
        win.visible_tab_name = "photos"
        app._connected = False
        app._handle_connection_change_on_main(False)
        server.sent_messages.clear()

        app._connected = True
        app._handle_connection_change_on_main(True)
        assert [m["type"] for m in server.sent_messages] == ["photos_list_request"]

        # 3. Sitting on Screen tab: reconnect remains lazy (no SMS or Photos fetch).
        win.visible_tab_name = "screen"
        app._connected = False
        app._handle_connection_change_on_main(False)
        server.sent_messages.clear()

        app._connected = True
        app._handle_connection_change_on_main(True)
        assert server.sent_messages == []
