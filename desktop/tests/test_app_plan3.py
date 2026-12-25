"""Tests for Plan 3 PhoneLinkApp wiring (runnable with or without gi/GTK4/pytest)."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import types
from pathlib import Path

from phonelink.protocol.framing import make_message
from phonelink.protocol.media_framing import MEDIA_FLAG_CONFIG, MEDIA_FLAG_KEYFRAME, MediaPacket
from phonelink.state.models import ScreenConfig

_IDLE_QUEUE: list[tuple] = []
_USING_STUBS = False


def _install_gi_stubs_if_missing() -> list[tuple]:
    """Install minimal stubs for gi/desktop modules when running headless without system RPMs."""
    global _USING_STUBS
    _IDLE_QUEUE.clear()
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
            pass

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

    adw_mod = types.ModuleType("gi.repository.Adw")
    adw_mod.Application = _FakeAdwApp  # type: ignore[attr-defined]

    gio_mod = types.ModuleType("gi.repository.Gio")
    gio_mod.ApplicationFlags = types.SimpleNamespace(DEFAULT_FLAGS=0)  # type: ignore[attr-defined]
    gio_mod.SimpleAction = object  # type: ignore[attr-defined]

    glib_mod = types.ModuleType("gi.repository.GLib")
    glib_mod.idle_add = lambda fn, *args: (_IDLE_QUEUE.append((fn, args)), 1)[1]  # type: ignore[attr-defined]
    glib_mod.get_user_config_dir = lambda: "/tmp"  # type: ignore[attr-defined]

    repo_mod.Adw = adw_mod  # type: ignore[attr-defined]
    repo_mod.Gio = gio_mod  # type: ignore[attr-defined]
    repo_mod.GLib = glib_mod  # type: ignore[attr-defined]
    gi_mod.repository = repo_mod  # type: ignore[attr-defined]

    sys.modules["gi"] = gi_mod
    sys.modules["gi.repository"] = repo_mod
    sys.modules["gi.repository.Adw"] = adw_mod
    sys.modules["gi.repository.Gio"] = gio_mod
    sys.modules["gi.repository.GLib"] = glib_mod

    # Stub modules that transitively import gi / cryptography when absent.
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


def _drain_idle(idle_queue: list[tuple]) -> None:
    if _USING_STUBS:
        while idle_queue:
            fn, args = idle_queue.pop(0)
            res = fn(*args)
            assert not res, f"GLib.idle_add callback {fn!r} returned truthy {res!r}"
        return
    from gi.repository import GLib

    ctx = GLib.MainContext.default()
    count = 0
    while ctx.pending() and count < 100:
        ctx.iteration(False)
        count += 1


class _FakeMainWindow:
    def __init__(self) -> None:
        self.screen_configs: list[ScreenConfig] = []
        self.paintables: list[object] = []
        self.banner_errors: list[str] = []
        self.device_statuses: list[object] = []
        self.lock_states: list[object] = []
        self.media_updates: list[object] = []
        self.notification_updates: list[tuple] = []
        self.connection_updates: list[tuple] = []
        self.filter_dialog_updates: list[object] = []
        self.clipboard_updates: list[tuple[object, bool]] = []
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

    def set_screen_config(self, config: ScreenConfig) -> None:
        self.screen_configs.append(config)

    def set_screen_paintable(self, paintable: object) -> None:
        self.paintables.append(paintable)

    def show_banner_error(self, message: str) -> None:
        self.banner_errors.append(message)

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

    def set_clipboard_state(self, state, *, auto_sync: bool = True) -> None:
        self.clipboard_updates.append((state, auto_sync))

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


class _FakePipeline:
    def __init__(self, *, on_error=None, on_need_keyframe=None) -> None:
        self.on_error = on_error
        self.on_need_keyframe = on_need_keyframe
        self.is_running = False
        self.paintable = object()
        self.start_calls = 0
        self.stop_calls = 0
        self.reset_calls = 0
        self.pushed_packets: list[MediaPacket] = []

    def start(self, *, decoder_name=None) -> None:
        self.start_calls += 1
        self.is_running = True

    def stop(self) -> None:
        self.stop_calls += 1
        self.is_running = False

    def reset(self) -> None:
        self.reset_calls += 1

    def push_packet(self, packet: MediaPacket) -> bool:
        self.pushed_packets.append(packet)
        return True


class _FakeLoop:
    def __init__(self) -> None:
        self.callbacks: list = []
        self.stopped = False

    def is_running(self) -> bool:
        return not self.stopped

    def call_soon_threadsafe(self, fn, *args) -> None:
        self.callbacks.append((fn, args))
        fn(*args)

    def stop(self) -> None:
        self.stopped = True


class _FakeServer:
    def __init__(self) -> None:
        self.media_closes = 0
        self.sent_messages: list[dict] = []
        self.stopped = False

    def close_media_connections(self) -> None:
        self.media_closes += 1

    async def send(self, message: dict, *, channel: str = "control", device_id: str | None = None) -> None:
        self.sent_messages.append(message)

    async def stop(self) -> None:
        self.stopped = True


@contextlib.contextmanager
def _make_app(tmp_path: Path = Path("/tmp/phonelink-plan3-test")):
    idle_queue = _install_gi_stubs_if_missing()
    import phonelink.app as app_mod

    orig_video_pipeline = app_mod.VideoPipeline
    orig_idle_add = app_mod.GLib.idle_add
    app = app_mod.PhoneLinkApp(config_dir=tmp_path / "cfg", port=0, autostart_dir=tmp_path / "auto")
    win = _FakeMainWindow()
    loop = _FakeLoop()
    server = _FakeServer()
    sent: list[dict] = []
    pipelines: list[_FakePipeline] = []

    def _pipeline_factory(**kwargs):
        p = _FakePipeline(**kwargs)
        pipelines.append(p)
        return p

    app_mod.VideoPipeline = _pipeline_factory  # type: ignore[assignment]
    app._main_window = win  # type: ignore[assignment]
    app._loop = loop  # type: ignore[assignment]
    app._server = server  # type: ignore[assignment]
    app._connected = True
    app.send_control_safe = lambda msg: (sent.append(msg), True)[1]  # type: ignore[method-assign]
    try:
        yield app_mod, app, win, server, sent, pipelines, idle_queue
    finally:
        app_mod.VideoPipeline = orig_video_pipeline
        app_mod.GLib.idle_add = orig_idle_add


def test_app_plan3_screen_config_and_stop_flow():
    with _make_app() as (_app_mod, app, win, server, sent, pipelines, idle_queue):
        # Inbound screen_config(active=True) is dispatched through GLib.idle_add
        asyncio.run(
            app._on_message(
                make_message(
                    "screen_config",
                    {
                        "active": True,
                        "width": 1080,
                        "height": 2400,
                        "rotation": 0,
                        "accessibility_enabled": True,
                        "state": "streaming",
                        "reason": "",
                    },
                )
            )
        )
        assert app._store.screen_config.active is False
        _drain_idle(idle_queue)
        assert app._store.screen_config.active is True
        assert len(pipelines) == 1
        assert pipelines[0].is_running is True
        assert win.paintables[-1] is pipelines[0].paintable
        assert win.screen_configs[-1].state == "streaming"

        # Inbound screen_stop preserves accessibility_enabled and stops pipeline
        asyncio.run(app._on_message(make_message("screen_stop", {"reason": "user_stopped"})))
        _drain_idle(idle_queue)
        assert app._store.screen_config.active is False
        assert app._store.screen_config.state == "stopped"
        assert app._store.screen_config.accessibility_enabled is True
        assert pipelines[0].stop_calls == 1
        assert win.paintables[-1] is None


def test_app_plan3_media_frame_fast_path_skips_glib_idle():
    with _make_app() as (app_mod, app, _win, _server, sent, pipelines, _idle_queue):
        recorded_idle: list[tuple] = []
        app_mod.GLib.idle_add = lambda fn, *args: (recorded_idle.append((fn, args)), 1)[1]  # type: ignore[attr-defined]

        app._on_screen_start_from_ui()
        assert sent[-1]["type"] == "screen_start"
        assert len(pipelines) == 1
        assert pipelines[0].is_running is True

        sent.clear()
        asyncio.run(app._on_media_connection_change(True, "a" * 64))
        assert app._media_connected is True
        assert pipelines[0].reset_calls == 1
        assert sent[-1]["type"] == "request_keyframe"
        assert recorded_idle == []

        pkt = MediaPacket(pts_us=1000, flags=MEDIA_FLAG_CONFIG | MEDIA_FLAG_KEYFRAME, data=b"\x00\x00\x00\x01\x67")
        asyncio.run(app._on_media_frame("a" * 64, pkt))
        # Must NOT enqueue onto GLib main loop!
        assert recorded_idle == []
        assert pipelines[0].pushed_packets == [pkt]

        # Media disconnect resets pipeline without disconnecting control channel
        asyncio.run(app._on_media_connection_change(False, "a" * 64))
        assert app._media_connected is False
        assert app._connected is True
        assert pipelines[0].reset_calls == 2


def test_app_plan3_media_connect_without_pipeline_starts_and_requests_keyframe_after():
    with _make_app() as (app_mod, app, _win, _server, sent, pipelines, _idle_queue):
        recorded_idle: list[tuple] = []
        app_mod.GLib.idle_add = lambda fn, *args: (recorded_idle.append((fn, args)), 1)[1]  # type: ignore[attr-defined]

        # 1. Media connects while pipeline is None -> must NOT send request_keyframe prematurely;
        #    must queue a one-shot callback returning False that starts pipeline and then requests keyframe.
        asyncio.run(app._on_media_connection_change(True, "a" * 64))
        assert app._media_connected is True
        assert pipelines == []
        assert sent == []
        assert len(recorded_idle) == 1

        fn, args = recorded_idle.pop(0)
        ret = fn(*args)
        assert ret is False
        assert len(pipelines) == 1
        assert pipelines[0].is_running is True
        assert [m["type"] for m in sent] == ["request_keyframe"]

        # 2. Immediate connect then disconnect before queued callback runs -> must NOT start stray pipeline.
        pipelines[0].stop()
        sent.clear()
        asyncio.run(app._on_media_connection_change(True, "a" * 64))
        asyncio.run(app._on_media_connection_change(False, "a" * 64))
        assert len(recorded_idle) == 1
        fn2, args2 = recorded_idle.pop(0)
        ret2 = fn2(*args2)
        assert ret2 is False
        assert pipelines[0].is_running is False
        assert sent == []


def test_app_plan3_pipeline_error_stops_sends_error_and_updates_banner():
    with _make_app() as (_app_mod, app, win, server, sent, pipelines, idle_queue):
        app._on_screen_start_from_ui()
        sent.clear()

        assert pipelines[0].on_error is not None
        pipelines[0].on_error("decoder crashed")
        _drain_idle(idle_queue)

        assert pipelines[0].stop_calls == 1
        assert win.paintables[-1] is None
        assert server.media_closes == 1
        assert sent[-1]["type"] == "screen_stop"
        assert sent[-1]["payload"] == {"reason": "encoder_error"}
        assert app._store.screen_config.state == "error"
        assert win.screen_configs[-1].state == "error"
        assert win.banner_errors and "decoder crashed" in win.banner_errors[-1]


def test_app_plan3_pipeline_need_keyframe_sends_request():
    with _make_app() as (_app_mod, app, _win, _server, sent, pipelines, _idle_queue):
        app._on_screen_start_from_ui()
        sent.clear()

        assert pipelines[0].on_need_keyframe is not None
        pipelines[0].on_need_keyframe()
        assert sent[-1]["type"] == "request_keyframe"


def test_app_plan3_ui_callbacks_and_auto_stop_on_hide_and_disconnect():
    with _make_app() as (_app_mod, app, win, server, sent, pipelines, idle_queue):
        # Input event forwards verbatim
        input_msg = make_message("input_event", {"kind": "nav_action", "action": "back"})
        app._on_input_event_from_ui(input_msg)
        assert sent[-1] == input_msg

        # Window hidden stops active mirroring
        app._on_screen_start_from_ui()
        sent.clear()
        app._on_window_hidden()
        assert pipelines[0].stop_calls == 1
        assert server.media_closes == 1
        assert sent[-1]["type"] == "screen_stop"
        assert sent[-1]["payload"] == {"reason": "user_stopped"}

        # Control disconnect stops pipeline & resets screen config to idle without sending screen_stop
        app._on_screen_start_from_ui()
        sent.clear()
        asyncio.run(app._on_connection_change(False, "a" * 64))
        _drain_idle(idle_queue)
        assert pipelines[0].stop_calls == 2
        assert app._store.screen_config == ScreenConfig.idle()
        assert win.paintables[-1] is None
        assert sent == []


def test_app_plan3_do_shutdown_flushes_screen_stop_when_mirroring():
    with _make_app() as (app_mod, app, _win, server, _sent, pipelines, _idle_queue):
        orig_rct = app_mod.asyncio.run_coroutine_threadsafe

        class _DoneFuture:
            def result(self, timeout=None):
                return None

        def _sync_rct(coro, _loop):
            asyncio.run(coro)
            return _DoneFuture()

        app_mod.asyncio.run_coroutine_threadsafe = _sync_rct  # type: ignore[assignment]
        try:
            app._on_screen_start_from_ui()
            app.do_shutdown()
        finally:
            app_mod.asyncio.run_coroutine_threadsafe = orig_rct  # type: ignore[assignment]

        assert pipelines[0].stop_calls == 1
        assert server.media_closes == 1
        assert server.stopped is True
        assert [m["type"] for m in server.sent_messages] == ["screen_stop"]
        assert server.sent_messages[0]["payload"] == {"reason": "user_stopped"}
