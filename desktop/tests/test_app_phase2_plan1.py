"""Tests for Phase 2 Plan 1 PhoneLinkApp file transfer wiring (runnable with or without gi/GTK4/pytest)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import sys
import tempfile
import types
from pathlib import Path

from phonelink.protocol.framing import make_message
from phonelink.protocol.transfer_framing import (
    TRANSFER_FLAG_DATA,
    TRANSFER_FLAG_EOF,
    encode_transfer_frame,
)
from phonelink.state.models import build_transfer_offer
from phonelink.transfer.manager import TransferManager, TransferRecord

_IDLE_QUEUE: list[tuple] = []
_SENT_NOTIFICATIONS: list[tuple[str, object]] = []
_LAUNCHED_URIS: list[tuple[str, object]] = []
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


class _FakeThemedIcon:
    def __init__(self, name: str) -> None:
        self.name = name

    @classmethod
    def new(cls, name: str) -> _FakeThemedIcon:
        return cls(name)


def _install_gi_stubs_if_missing() -> list[tuple]:
    """Install minimal stubs for gi/desktop modules when running headless without system RPMs."""
    global _USING_STUBS
    _IDLE_QUEUE.clear()
    _SENT_NOTIFICATIONS.clear()
    _LAUNCHED_URIS.clear()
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

        def send_notification(self, notif_id: str, notification: object) -> None:
            _SENT_NOTIFICATIONS.append((notif_id, notification))

    adw_mod = types.ModuleType("gi.repository.Adw")
    adw_mod.Application = _FakeAdwApp  # type: ignore[attr-defined]

    gio_mod = types.ModuleType("gi.repository.Gio")
    gio_mod.ApplicationFlags = types.SimpleNamespace(DEFAULT_FLAGS=0)  # type: ignore[attr-defined]
    gio_mod.SimpleAction = object  # type: ignore[attr-defined]
    gio_mod.Notification = _FakeNotification  # type: ignore[attr-defined]
    gio_mod.ThemedIcon = _FakeThemedIcon  # type: ignore[attr-defined]
    gio_mod.AppInfo = types.SimpleNamespace(  # type: ignore[attr-defined]
        launch_default_for_uri=lambda uri, ctx=None: (_LAUNCHED_URIS.append((uri, ctx)), True)[1]
    )

    class _FakeMainContext:
        @classmethod
        def default(cls) -> _FakeMainContext:
            return cls()

        def pending(self) -> bool:
            return bool(_IDLE_QUEUE)

        def iteration(self, _may_block: bool = False) -> bool:
            if not _IDLE_QUEUE:
                return False
            fn, args = _IDLE_QUEUE.pop(0)
            res = fn(*args)
            assert not res, f"GLib.idle_add callback {fn!r} returned truthy {res!r}"
            return True

    glib_mod = types.ModuleType("gi.repository.GLib")
    glib_mod.idle_add = lambda fn, *args: (_IDLE_QUEUE.append((fn, args)), 1)[1]  # type: ignore[attr-defined]
    glib_mod.get_user_config_dir = lambda: "/tmp"  # type: ignore[attr-defined]
    glib_mod.UserDirectory = types.SimpleNamespace(DIRECTORY_DOWNLOAD=2)  # type: ignore[attr-defined]
    glib_mod.get_user_special_dir = lambda _d: "/tmp/phonelink-xdg-downloads"  # type: ignore[attr-defined]
    glib_mod.MainContext = _FakeMainContext  # type: ignore[attr-defined]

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


class _FakeMainWindow:
    def __init__(self) -> None:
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
        self.events: list[str] = []
        self.stopped = False
        self.send_error: Exception | None = None

    def close_media_connections(self) -> None:
        pass

    async def send(self, message: dict, *, channel: str = "control", device_id: str | None = None) -> None:
        if self.send_error is not None:
            raise self.send_error
        self.sent_messages.append(message)

    async def stop(self) -> None:
        self.events.append("server.stop")
        self.stopped = True


class _FakeWriter:
    def __init__(self) -> None:
        self.written = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written.extend(data)

    async def drain(self) -> None:
        return None

    def is_closing(self) -> bool:
        return self.closed

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


@contextlib.contextmanager
def _make_app(*, pass_downloads_dir: bool = True):
    _install_gi_stubs_if_missing()
    import phonelink.app as app_mod

    orig_idle_add = app_mod.GLib.idle_add
    orig_notif = getattr(app_mod.Gio, "Notification", None)
    orig_themed = getattr(app_mod.Gio, "ThemedIcon", None)
    has_orig_notif = hasattr(app_mod.Gio, "Notification")
    has_orig_themed = hasattr(app_mod.Gio, "ThemedIcon")

    local_idle: list[tuple] = []
    app_mod.GLib.idle_add = lambda fn, *args: (local_idle.append((fn, args)), 1)[1]  # type: ignore[attr-defined]
    app_mod.Gio.Notification = _FakeNotification  # type: ignore[attr-defined]
    app_mod.Gio.ThemedIcon = _FakeThemedIcon  # type: ignore[attr-defined]

    with tempfile.TemporaryDirectory(prefix="phonelink-p2p1-test-") as td:
        tmp_path = Path(td)
        downloads_dir = tmp_path / "downloads"
        kwargs = {
            "config_dir": tmp_path / "cfg",
            "port": 0,
            "autostart_dir": tmp_path / "auto",
        }
        if pass_downloads_dir:
            kwargs["downloads_dir"] = downloads_dir

        app = app_mod.PhoneLinkApp(**kwargs)
        win = _FakeMainWindow()
        loop = _FakeLoop()
        server = _FakeServer()
        sent_notifs: list[tuple[str, object]] = []

        app._main_window = win  # type: ignore[assignment]
        app._loop = loop  # type: ignore[assignment]
        app._server = server  # type: ignore[assignment]
        app._connected = True
        app.send_notification = lambda notif_id, notif: sent_notifs.append((notif_id, notif))  # type: ignore[method-assign]

        try:
            yield app_mod, app, win, server, sent_notifs, local_idle, tmp_path, downloads_dir
        finally:
            app_mod.GLib.idle_add = orig_idle_add
            if has_orig_notif:
                app_mod.Gio.Notification = orig_notif  # type: ignore[attr-defined]
            elif hasattr(app_mod.Gio, "Notification"):
                delattr(app_mod.Gio, "Notification")
            if has_orig_themed:
                app_mod.Gio.ThemedIcon = orig_themed  # type: ignore[attr-defined]
            elif hasattr(app_mod.Gio, "ThemedIcon"):
                delattr(app_mod.Gio, "ThemedIcon")


def test_app_phase2_plan1_downloads_dir_defaults_and_override():
    with _make_app(pass_downloads_dir=False) as (app_mod, app, *_rest):
        orig_get = getattr(app_mod.GLib, "get_user_special_dir", None)
        orig_ud = getattr(app_mod.GLib, "UserDirectory", None)
        try:
            # When GLib returns a custom downloads path
            app_mod.GLib.UserDirectory = types.SimpleNamespace(DIRECTORY_DOWNLOAD=2)  # type: ignore[attr-defined]
            app_mod.GLib.get_user_special_dir = lambda _d: "/custom/dl"  # type: ignore[attr-defined]
            app2 = app_mod.PhoneLinkApp(config_dir=Path("/tmp/pl-cfg-1"), port=0)
            assert app2._downloads_dir == Path("/custom/dl/PhoneLink")

            # When GLib returns None -> falls back to ~/Downloads/PhoneLink
            app_mod.GLib.get_user_special_dir = lambda _d: None  # type: ignore[attr-defined]
            app3 = app_mod.PhoneLinkApp(config_dir=Path("/tmp/pl-cfg-2"), port=0)
            assert app3._downloads_dir == Path.home() / "Downloads" / "PhoneLink"
        finally:
            if orig_get is None:
                if hasattr(app_mod.GLib, "get_user_special_dir"):
                    delattr(app_mod.GLib, "get_user_special_dir")
            else:
                app_mod.GLib.get_user_special_dir = orig_get
            if orig_ud is None:
                if hasattr(app_mod.GLib, "UserDirectory"):
                    delattr(app_mod.GLib, "UserDirectory")
            else:
                app_mod.GLib.UserDirectory = orig_ud

        # Default passed by _make_app uses downloads_dir override
        assert isinstance(app._transfer_manager, TransferManager)

    with _make_app(pass_downloads_dir=True) as (_app_mod, app, _win, _server, _notifs, _idle, _tmp, downloads_dir):
        assert app._downloads_dir == downloads_dir


def test_app_phase2_plan1_inbound_transfer_offer_routes_directly_to_manager():
    with _make_app() as (_app_mod, app, win, server, _notifs, local_idle, _tmp, downloads_dir):
        offer = build_transfer_offer(
            "tx-offer-01",
            "phone_to_desktop",
            "file",
            "hello.txt",
            "text/plain",
            5,
        )
        asyncio.run(app._on_message(offer))

        # Control message MUST have been processed immediately on asyncio loop (not deferred to GLib.idle_add)
        assert len(server.sent_messages) == 1
        assert server.sent_messages[0]["type"] == "transfer_accept"
        assert server.sent_messages[0]["payload"] == {
            "transfer_id": "tx-offer-01",
            "accepted": True,
            "reason": "ok",
        }
        # Store must NOT be mutated before GLib.idle_add callbacks drain
        assert app._store.transfers == []
        assert len(local_idle) == 1

        _drain_idle(local_idle)
        assert len(app._store.transfers) == 1
        rec = app._store.transfers[0]
        assert rec.transfer_id == "tx-offer-01"
        assert rec.filename == "hello.txt"
        assert rec.state == "offering"
        assert win.transfer_updates[-1][0].transfer_id == "tx-offer-01"
        assert downloads_dir.is_dir()


def test_app_phase2_plan1_send_control_propagates_connection_error():
    with _make_app() as (_app_mod, app, win, server, _notifs, local_idle, _tmp, _dl):
        # 1. Server missing -> raises ConnectionError
        app._server = None
        raised = False
        try:
            asyncio.run(app._send_control_async(make_message("ping", {})))
        except ConnectionError:
            raised = True
        assert raised is True

        # 2. Server.send raises ConnectionError -> propagated directly (not swallowed)
        app._server = server  # type: ignore[assignment]
        server.send_error = ConnectionError("broken pipe")
        raised = False
        try:
            asyncio.run(app._send_control_async(make_message("ping", {})))
        except ConnectionError:
            raised = True
        assert raised is True

        # 3. TransferManager observes send failure on incoming accept and marks transfer failed
        offer = build_transfer_offer(
            "tx-fail-accept",
            "phone_to_desktop",
            "file",
            "fail.txt",
            "text/plain",
            10,
        )
        asyncio.run(app._on_message(offer))
        _drain_idle(local_idle)
        assert len(app._store.transfers) == 1
        assert app._store.transfers[0].state == "failed"
        assert "broken pipe" in app._store.transfers[0].error
        assert win.transfer_updates[-1][0].state == "failed"


def test_app_phase2_plan1_end_to_end_incoming_file_completes_and_notifies():
    with _make_app() as (_app_mod, app, win, server, sent_notifs, local_idle, _tmp, downloads_dir):
        payload = b"hello phonelink!"
        digest = hashlib.sha256(payload).digest()

        async def _run() -> None:
            offer = build_transfer_offer(
                "tx-e2e-file",
                "phone_to_desktop",
                "file",
                "report.txt",
                "text/plain",
                len(payload),
            )
            await app._on_message(offer)
            reader = asyncio.StreamReader()
            reader.feed_data(encode_transfer_frame(TRANSFER_FLAG_DATA, 0, payload))
            reader.feed_data(encode_transfer_frame(TRANSFER_FLAG_EOF, len(payload), digest))
            reader.feed_eof()
            writer = _FakeWriter()
            await app._on_transfer_connected("a" * 64, "tx-e2e-file", reader, writer)  # type: ignore[arg-type]

        asyncio.run(_run())
        assert [m["type"] for m in server.sent_messages] == ["transfer_accept", "transfer_complete"]
        assert server.sent_messages[-1]["payload"]["status"] == "completed"
        assert (downloads_dir / "report.txt").read_bytes() == payload

        # Not yet notified before GLib main thread drains
        assert sent_notifs == []
        assert win.toasts == []

        _drain_idle(local_idle)
        assert len(sent_notifs) == 1
        notif_id, notif = sent_notifs[0]
        assert notif_id == "transfer-tx-e2e-file"
        assert notif.title == "File received"  # type: ignore[attr-defined]
        assert notif.body == "report.txt"  # type: ignore[attr-defined]
        assert win.toasts == ["Received report.txt"]
        assert app._store.transfers[0].state == "completed"


def test_app_phase2_plan1_completion_notifications_respect_purpose_direction_and_state():
    with _make_app() as (_app_mod, app, win, _server, sent_notifs, local_idle, _tmp, _dl):
        # 1. Outgoing file completed -> toast only, NO GNotification
        app._on_transfer_completed(
            TransferRecord(
                transfer_id="tx-out-1",
                direction="desktop_to_phone",
                purpose="file",
                filename="sent.pdf",
                mime_type="application/pdf",
                size_bytes=42,
                bytes_transferred=42,
                state="completed",
            )
        )
        # 2. Failed file transfer -> toast only, NO GNotification
        app._on_transfer_completed(
            TransferRecord(
                transfer_id="tx-fail-1",
                direction="phone_to_desktop",
                purpose="file",
                filename="broken.zip",
                mime_type="application/zip",
                size_bytes=100,
                bytes_transferred=10,
                state="failed",
                error="io_error",
            )
        )
        # 3. Non-file purposes -> NO GNotification and NO toast
        for purpose in ("clipboard_image", "photo"):
            app._on_transfer_completed(
                TransferRecord(
                    transfer_id=f"tx-{purpose}",
                    direction="phone_to_desktop",
                    purpose=purpose,
                    filename="img.png",
                    mime_type="image/png",
                    size_bytes=123,
                    bytes_transferred=123,
                    state="completed",
                )
            )
        # 4. Incoming file completed -> GNotification + toast
        app._on_transfer_completed(
            TransferRecord(
                transfer_id="tx-in-1",
                direction="phone_to_desktop",
                purpose="file",
                filename="notes.md",
                mime_type="text/markdown",
                size_bytes=10,
                bytes_transferred=10,
                state="completed",
            )
        )

        _drain_idle(local_idle)
        assert [nid for nid, _n in sent_notifs] == ["transfer-tx-in-1"]
        assert win.toasts == [
            "Sent sent.pdf",
            "Transfer failed: broken.zip",
            "Received notes.md",
        ]


def test_app_phase2_plan1_disconnect_cancels_active_transfers_and_cleans_part():
    with _make_app() as (_app_mod, app, win, server, _notifs, local_idle, _tmp, downloads_dir):
        offer = build_transfer_offer(
            "tx-disc-1",
            "phone_to_desktop",
            "file",
            "large.bin",
            "application/octet-stream",
            1024,
        )
        asyncio.run(app._on_message(offer))
        part_path = downloads_dir / ".tx-disc-1.part"
        part_path.write_bytes(b"partial")
        server.sent_messages.clear()

        asyncio.run(app._on_connection_change(False, "a" * 64))
        assert not part_path.exists()
        # reason="disconnected" must NOT attempt to send transfer_cancel over dead control socket
        assert server.sent_messages == []

        _drain_idle(local_idle)
        assert len(app._store.transfers) == 1
        assert app._store.transfers[0].state == "cancelled"
        assert app._store.transfers[0].error == "disconnected"
        assert win.transfer_updates[-1][0].state == "cancelled"


def test_app_phase2_plan1_shutdown_cancels_transfers_before_server_stop():
    with _make_app() as (app_mod, app, _win, server, _notifs, local_idle, _tmp, downloads_dir):
        offer = build_transfer_offer(
            "tx-shut-1",
            "phone_to_desktop",
            "file",
            "shut.bin",
            "application/octet-stream",
            1024,
        )
        asyncio.run(app._on_message(offer))
        part_path = downloads_dir / ".tx-shut-1.part"
        part_path.write_bytes(b"partial")

        orig_cancel_all = app._transfer_manager.cancel_all

        async def _spy_cancel_all(reason: str = "disconnected") -> None:
            server.events.append(f"cancel_all:{reason}")
            await orig_cancel_all(reason)

        app._transfer_manager.cancel_all = _spy_cancel_all  # type: ignore[method-assign]

        orig_rct = app_mod.asyncio.run_coroutine_threadsafe

        class _DoneFuture:
            def result(self, timeout=None):
                return None

        def _sync_rct(coro, _loop):
            asyncio.run(coro)
            return _DoneFuture()

        app_mod.asyncio.run_coroutine_threadsafe = _sync_rct  # type: ignore[assignment]
        try:
            app.do_shutdown()
        finally:
            app_mod.asyncio.run_coroutine_threadsafe = orig_rct  # type: ignore[assignment]

        assert server.events == ["cancel_all:disconnected", "server.stop"]
        assert server.stopped is True
        assert not part_path.exists()
        _drain_idle(local_idle)


def test_app_phase2_plan1_ui_callbacks_open_downloads_and_sync_all():
    with _make_app() as (app_mod, app, win, server, _notifs, local_idle, tmp_path, downloads_dir):
        orig_rct = app_mod.asyncio.run_coroutine_threadsafe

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

        sample_file = tmp_path / "send_me.txt"
        sample_file.write_bytes(b"abc")

        app_mod.asyncio.run_coroutine_threadsafe = _sync_rct  # type: ignore[assignment]
        try:
            app._on_send_files_from_ui([sample_file])
            _drain_idle(local_idle)
            assert len(app._store.transfers) == 1
            tid = app._store.transfers[0].transfer_id
            assert app._store.transfers[0].filename == "send_me.txt"

            app._on_cancel_transfer_from_ui(tid)
            _drain_idle(local_idle)
            assert app._store.transfers[0].state == "cancelled"
        finally:
            app_mod.asyncio.run_coroutine_threadsafe = orig_rct  # type: ignore[assignment]

        # Clear finished removes cancelled record from both manager and store + updates window
        app._on_clear_finished_transfers_from_ui()
        assert app._transfer_manager.records() == []
        assert app._store.transfers == []
        assert win.transfer_updates[-1] == []

        # _sync_main_window_all pushes transfers
        win.transfer_updates.clear()
        app._sync_main_window_all()
        assert win.transfer_updates == [[]]

        # open_downloads creates directory and invokes Gio.AppInfo.launch_default_for_uri
        launched: list[tuple[str, object]] = []
        orig_appinfo = getattr(app_mod.Gio, "AppInfo", None)
        app_mod.Gio.AppInfo = types.SimpleNamespace(  # type: ignore[attr-defined]
            launch_default_for_uri=lambda uri, ctx=None: (launched.append((uri, ctx)), True)[1]
        )
        try:
            assert not downloads_dir.exists()
            app._on_open_downloads_from_ui()
            assert downloads_dir.is_dir()
            assert launched == [(downloads_dir.as_uri(), None)]

            # Handles failure cleanly without raising
            def _boom(_uri, _ctx=None):
                raise RuntimeError("no default handler")

            app_mod.Gio.AppInfo = types.SimpleNamespace(launch_default_for_uri=_boom)  # type: ignore[attr-defined]
            app._on_open_downloads_from_ui()
            assert win.toasts[-1] == "Could not open Downloads folder"
        finally:
            if orig_appinfo is not None:
                app_mod.Gio.AppInfo = orig_appinfo  # type: ignore[attr-defined]
            elif hasattr(app_mod.Gio, "AppInfo"):
                delattr(app_mod.Gio, "AppInfo")


def test_app_phase2_plan1_do_startup_wires_on_transfer_connected():
    with _make_app() as (app_mod, app, _win, _server, _notifs, _idle, tmp_path, _dl):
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
