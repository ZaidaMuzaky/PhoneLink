"""Tests for Plan 2 PhoneLinkApp wiring, actions, thread-safe dispatch, and TLS 1.3 round-trip."""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import ssl
import subprocess
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gdk, GLib, Gtk
import pytest

from phonelink.net.server import DEFAULT_CAPABILITIES, ControlServer
from phonelink.protocol.framing import encode_frame, make_message, read_frame
from phonelink.security.identity import DeviceIdentity, TrustStore, load_or_create_identity
from phonelink.security.pairing import PairingSession
from phonelink.state.models import (
    DeviceStatus,
    LockState,
    MediaMetadata,
    NotificationFilterState,
    NotificationItem,
)

# Valid 1x1 transparent PNG (67 bytes).
VALID_1X1_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
VALID_1X1_PNG = base64.b64decode(VALID_1X1_PNG_B64)


def _gtk_available() -> bool:
    return bool(Gtk.init_check() and Gdk.Display.get_default() is not None)


def _drain_events(limit: int = 100) -> None:
    ctx = GLib.MainContext.default()
    count = 0
    while ctx.pending() and count < limit:
        ctx.iteration(False)
        count += 1


class FakeMainWindow:
    """Headless test double recording all MainWindow calls from PhoneLinkApp."""

    def __init__(self) -> None:
        self.presented = 0
        self.connection_updates: list[tuple[bool, str | None, bool | None]] = []
        self.device_statuses: list[DeviceStatus | None] = []
        self.lock_states: list[LockState | None] = []
        self.media_updates: list[MediaMetadata] = []
        self.notification_updates: list[tuple[list[NotificationItem], bool]] = []
        self.filter_dialog_updates: list[NotificationFilterState] = []
        self.filter_dialog_present_calls: list[NotificationFilterState] = []
        self.banner_errors: list[str] = []
        self.toasts: list[str] = []
        self.focused_reply_keys: list[str] = []
        self.screen_configs: list[object] = []
        self.screen_paintables: list[object] = []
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
        self.focus_notifications_count = 0
        self.stop_timers_count = 0

    def present(self) -> None:
        self.presented += 1

    def set_connection_status(
        self,
        connected: bool,
        device_label: str | None = None,
        *,
        has_paired_devices: bool | None = None,
    ) -> None:
        self.connection_updates.append((connected, device_label, has_paired_devices))

    def set_device_status(self, status: DeviceStatus | None) -> None:
        self.device_statuses.append(status)

    def set_lock_state(self, lock_state: LockState | None) -> None:
        self.lock_states.append(lock_state)

    def set_media_metadata(self, media: MediaMetadata) -> None:
        self.media_updates.append(media)

    def set_notifications(
        self,
        items: list[NotificationItem],
        icon_lookup,
        connected: bool = True,
    ) -> None:
        self.notification_updates.append((list(items), connected))

    def show_banner_error(self, message: str) -> None:
        self.banner_errors.append(message)

    def show_toast(self, message: str) -> None:
        self.toasts.append(message)

    def focus_notification_reply(self, key: str) -> bool:
        self.focused_reply_keys.append(key)
        return True

    def present_filter_dialog(self, filter_state, icon_lookup, on_update) -> None:
        self.filter_dialog_present_calls.append(filter_state)

    def update_filter_dialog_if_open(self, filter_state, icon_lookup) -> None:
        self.filter_dialog_updates.append(filter_state)

    def set_screen_config(self, config) -> None:
        self.screen_configs.append(config)

    def set_screen_paintable(self, paintable: object) -> None:
        self.screen_paintables.append(paintable)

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

    def focus_notifications_tab(self) -> None:
        self.focus_notifications_count += 1

    def stop_timers(self) -> None:
        self.stop_timers_count += 1


class SpyNotifications:
    """Records GNOME GNotification sends and withdrawals."""

    def __init__(self) -> None:
        self.sent: list[tuple[NotificationItem, bytes | None]] = []
        self.withdrawn: list[str] = []
        self.sent_sms: list[object] = []
        self.withdrawn_sms: list[str] = []
        self.incoming_calls: list[object] = []
        self.withdrawn_calls = 0

    def send(self, item: NotificationItem, icon_png: bytes | None = None) -> str:
        self.sent.append((item, icon_png))
        return item.key

    def withdraw(self, key: str) -> None:
        self.withdrawn.append(key)

    def withdraw_many(self, keys) -> None:
        for key in keys:
            self.withdraw(key)

    def send_sms(self, alert) -> str:
        self.sent_sms.append(alert)
        return alert.thread_id or alert.sender

    def withdraw_sms(self, thread_id: str) -> None:
        self.withdrawn_sms.append(thread_id)

    def send_incoming_call(self, call) -> str:
        self.incoming_calls.append(call)
        return "phonelink-incoming-call"

    def withdraw_incoming_call(self) -> None:
        self.withdrawn_calls += 1


def _make_client_ssl_ctx(
    server_identity: DeviceIdentity,
    client_identity: DeviceIdentity,
    tmp_path: Path,
) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=server_identity.cert_pem.decode("utf-8"))
    cert_file = tmp_path / f"client_{client_identity.sha256_hex[:8]}.pem"
    key_file = tmp_path / f"client_{client_identity.sha256_hex[:8]}.key"
    cert_file.write_bytes(client_identity.cert_pem)
    key_file.write_bytes(client_identity.key_pem)
    ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    return ctx


def test_control_server_default_capabilities_include_plan2():
    assert DEFAULT_CAPABILITIES == [
        "notifications",
        "device_status",
        "quick_toggles",
        "media",
        "screen",
        "files",
        "clipboard",
        "photos",
        "sms",
        "calls",
    ]


async def test_app_plan2_inbound_dispatch_marshals_to_main_thread_and_updates_ui(tmp_path: Path):
    from phonelink.app import PhoneLinkApp

    app = PhoneLinkApp(config_dir=tmp_path / "cfg", port=0, autostart_dir=tmp_path / "autostart")
    fake_win = FakeMainWindow()
    spy_notif = SpyNotifications()
    app._main_window = fake_win  # type: ignore[assignment]
    app._notifications = spy_notif  # type: ignore[assignment]

    await app._on_connection_change(True, "a" * 64)
    _drain_events()
    assert app._connected is True

    # hello updates device name label on main thread
    await app._on_message(
        make_message(
            "hello",
            {
                "channel": "control",
                "session_id": "s1",
                "device_id": "a" * 64,
                "device_name": "Xiaomi 12",
                "app_version": "0.1.0",
                "capabilities": DEFAULT_CAPABILITIES,
            },
        )
    )
    _drain_events()
    assert fake_win.connection_updates[-1][:2] == (True, "Xiaomi 12")

    # device_status is NOT mutated before GLib main loop drains
    await app._on_message(
        make_message(
            "device_status",
            {
                "battery_pct": 85,
                "charging": True,
                "wifi_connected": True,
                "wifi_ssid": "Home · 5GHz",
                "wifi_signal": 3,
                "dnd_enabled": False,
                "ringer_mode": "normal",
                "dnd_access": True,
            },
        )
    )
    assert app._store.device_status.battery_pct == -1
    _drain_events()
    assert app._store.device_status.battery_pct == 85
    assert fake_win.device_statuses[-1] == app._store.device_status

    # lock_state
    await app._on_message(make_message("lock_state", {"locked": True, "screen_on": False}))
    _drain_events()
    assert app._store.lock_state == LockState(locked=True, screen_on=False)
    assert fake_win.lock_states[-1] == LockState(locked=True, screen_on=False)

    # media_metadata
    await app._on_message(
        make_message(
            "media_metadata",
            {
                "active": True,
                "package_name": "com.spotify.music",
                "app_name": "Spotify",
                "title": "夜に駆ける",
                "artist": "YOASOBI",
                "album": "THE BOOK",
                "playback_state": "playing",
                "can_play_pause": True,
                "can_next": True,
                "can_previous": True,
            },
        )
    )
    _drain_events()
    assert app._store.media_metadata.title == "夜に駆ける"
    assert fake_win.media_updates[-1].title == "夜に駆ける"

    # notification_sync raises ZERO popups
    await app._on_message(
        make_message(
            "notification_sync",
            {
                "notifications": [
                    {
                        "key": "k1",
                        "package_name": "com.whatsapp",
                        "app_name": "WhatsApp",
                        "title": "Alice",
                        "body": "Sync item",
                        "post_time": 1000,
                        "clearable": True,
                        "ongoing": False,
                        "can_reply": True,
                        "reply_label": "Reply",
                        "icon_png_b64": "",
                    }
                ]
            },
        )
    )
    _drain_events()
    assert spy_notif.sent == []
    assert [n.key for n in app._store.notifications] == ["k1"]

    # subsequent notification_sync dropping k1 withdraws k1
    await app._on_message(make_message("notification_sync", {"notifications": []}))
    _drain_events()
    assert spy_notif.withdrawn == ["k1"]

    # notification_post raises 1 popup with decoded icon, dedups identical repost
    post_msg = make_message(
        "notification_post",
        {
            "notification": {
                "key": "k2",
                "package_name": "com.whatsapp",
                "app_name": "WhatsApp",
                "title": "Bob",
                "body": "On my way 🍜",
                "post_time": 2000,
                "clearable": True,
                "ongoing": False,
                "can_reply": True,
                "reply_label": "Reply",
                "icon_png_b64": VALID_1X1_PNG_B64,
            }
        },
    )
    await app._on_message(post_msg)
    await app._on_message(post_msg)
    _drain_events()
    assert len(spy_notif.sent) == 1
    assert spy_notif.sent[0][0].key == "k2"
    assert spy_notif.sent[0][1] == VALID_1X1_PNG

    # notification_dismiss withdraws from GNOME
    await app._on_message(make_message("notification_dismiss", {"key": "k2", "source": "android"}))
    _drain_events()
    assert spy_notif.withdrawn[-1] == "k2"
    assert app._store.notifications == []

    # notification_apps updates filter dialog
    await app._on_message(
        make_message(
            "notification_apps",
            {
                "default_allow": True,
                "apps": [
                    {
                        "package_name": "com.whatsapp",
                        "app_name": "WhatsApp",
                        "allowed": True,
                        "icon_png_b64": VALID_1X1_PNG_B64,
                    }
                ],
            },
        )
    )
    _drain_events()
    assert len(fake_win.filter_dialog_updates) == 1
    assert fake_win.filter_dialog_updates[0].apps[0].package_name == "com.whatsapp"

    # quick_toggle_state failure surfaces inline error banner
    await app._on_message(
        make_message(
            "quick_toggle_state",
            {
                "target": "dnd",
                "applied": False,
                "reason": "missing_dnd_access",
                "dnd_enabled": False,
                "ringer_mode": "normal",
                "dnd_access": False,
            },
        )
    )
    _drain_events()
    assert len(fake_win.banner_errors) == 1
    assert "Do Not Disturb Access" in fake_win.banner_errors[0]

    # invalid Plan 2 message is logged and ignored safely
    await app._on_message(make_message("device_status", {"battery_pct": "not-an-int"}))
    _drain_events()


def test_app_send_control_safe_handles_disconnected_and_async_errors(tmp_path: Path):
    from phonelink.app import PhoneLinkApp

    app = PhoneLinkApp(config_dir=tmp_path / "cfg", port=0, autostart_dir=tmp_path / "autostart")
    msg = make_message("quick_toggle", {"target": "dnd", "value": "on"})

    # 1. Disconnected / no loop -> returns False immediately.
    assert app.send_control_safe(msg) is False

    # 2. Connected, but send_message_threadsafe raises RuntimeError -> returns False.
    app._connected = True
    app._loop = type("FakeLoop", (), {"is_running": lambda self: True})()  # type: ignore[assignment]
    app._server = object()  # type: ignore[assignment]

    def _raise_runtime(*_args, **_kwargs):
        raise RuntimeError("loop closed")

    app.send_message_threadsafe = _raise_runtime  # type: ignore[method-assign]
    assert app.send_control_safe(msg) is False

    # 3. Connected, returned Future resolves with ConnectionError -> handled cleanly via done callback.
    fut: concurrent.futures.Future[None] = concurrent.futures.Future()
    fut.set_exception(ConnectionError("No active connection"))
    app._loop = type("FakeLoop", (), {"is_running": lambda self: True})()  # type: ignore[assignment]
    app.send_message_threadsafe = lambda *_a, **_kw: fut  # type: ignore[method-assign]

    assert app.send_control_safe(msg) is True


def test_app_outbound_callbacks_and_disconnect_cleanup(tmp_path: Path):
    from phonelink.app import PhoneLinkApp

    app = PhoneLinkApp(config_dir=tmp_path / "cfg", port=0, autostart_dir=tmp_path / "autostart")
    fake_win = FakeMainWindow()
    spy_notif = SpyNotifications()
    app._main_window = fake_win  # type: ignore[assignment]
    app._notifications = spy_notif  # type: ignore[assignment]
    app._connected = True

    sent_messages: list[dict] = []
    app.send_control_safe = lambda m: (sent_messages.append(m), True)[1]  # type: ignore[method-assign]

    # Quick toggle + media action
    app._on_quick_toggle_from_ui("dnd", "on")
    app._on_media_action_from_ui("play_pause", "com.spotify.music")
    assert sent_messages[0]["type"] == "quick_toggle"
    assert sent_messages[0]["payload"] == {"target": "dnd", "value": "on"}
    assert sent_messages[1]["type"] == "media_action"
    assert sent_messages[1]["payload"] == {"action": "play_pause", "package_name": "com.spotify.music"}

    # Seed notifications in store
    app._store.apply_message(
        make_message(
            "notification_sync",
            {
                "notifications": [
                    {
                        "key": "n1",
                        "package_name": "com.whatsapp",
                        "app_name": "WhatsApp",
                        "title": "A",
                        "body": "B",
                        "post_time": 100,
                        "clearable": True,
                        "ongoing": False,
                        "can_reply": True,
                        "reply_label": "Reply",
                        "icon_png_b64": "",
                    },
                    {
                        "key": "n2",
                        "package_name": "com.whatsapp",
                        "app_name": "WhatsApp",
                        "title": "C",
                        "body": "D",
                        "post_time": 200,
                        "clearable": True,
                        "ongoing": False,
                        "can_reply": False,
                        "reply_label": "",
                        "icon_png_b64": "",
                    },
                    {
                        "key": "n-ongoing",
                        "package_name": "com.sys",
                        "app_name": "System",
                        "title": "Ongoing",
                        "body": "Active",
                        "post_time": 300,
                        "clearable": False,
                        "ongoing": True,
                        "can_reply": False,
                        "reply_label": "",
                        "icon_png_b64": "",
                    },
                ]
            },
        )
    )

    # Dismiss single notification
    sent_messages.clear()
    app._on_dismiss_notification("n1")
    assert "n1" in spy_notif.withdrawn
    assert len(sent_messages) == 1
    assert sent_messages[0]["type"] == "notification_dismiss"
    assert sent_messages[0]["payload"] == {"key": "n1", "source": "desktop"}
    # Duplicate dismiss is a no-op
    app._on_dismiss_notification("n1")
    assert len(sent_messages) == 1

    # Reply shows toast
    sent_messages.clear()
    app._on_reply_notification("n2", "Hello!")
    assert sent_messages[0]["type"] == "notification_reply"
    assert sent_messages[0]["payload"] == {"key": "n2", "text": "Hello!"}
    assert fake_win.toasts == ["Reply sent"]

    # Clear all removes only clearable (n2) and keeps n-ongoing
    sent_messages.clear()
    app._on_clear_all_notifications()
    assert "n2" in spy_notif.withdrawn
    assert [n.key for n in app._store.notifications] == ["n-ongoing"]
    assert [m["payload"]["key"] for m in sent_messages] == ["n2"]

    # Filter update
    sent_messages.clear()
    app._on_filter_updated_from_ui(False, {"com.whatsapp": True})
    assert app._store.filter_state.default_allow is False
    assert sent_messages[0]["type"] == "notification_filter_update"
    assert sent_messages[0]["payload"] == {
        "default_allow": False,
        "overrides": {"com.whatsapp": True},
    }


async def test_app_disconnect_withdraws_gnome_notifications_and_resets_store(tmp_path: Path):
    from phonelink.app import PhoneLinkApp

    app = PhoneLinkApp(config_dir=tmp_path / "cfg", port=0, autostart_dir=tmp_path / "autostart")
    fake_win = FakeMainWindow()
    spy_notif = SpyNotifications()
    app._main_window = fake_win  # type: ignore[assignment]
    app._notifications = spy_notif  # type: ignore[assignment]

    await app._on_connection_change(True, "a" * 64)
    await app._on_message(
        make_message(
            "notification_post",
            {
                "notification": {
                    "key": "k-disc",
                    "package_name": "com.whatsapp",
                    "app_name": "WhatsApp",
                    "title": "Alice",
                    "body": "Hi",
                    "post_time": 1000,
                    "clearable": True,
                    "ongoing": False,
                    "can_reply": False,
                    "reply_label": "",
                    "icon_png_b64": "",
                }
            },
        )
    )
    _drain_events()
    assert len(app._store.notifications) == 1

    await app._on_connection_change(False, "a" * 64)
    _drain_events()

    assert "k-disc" in spy_notif.withdrawn
    assert app._store.notifications == []
    assert app._store.media_metadata.active is False
    assert fake_win.connection_updates[-1][0] is False
    assert fake_win.notification_updates[-1] == ([], False)


def test_app_actions_autostart_dismiss_reply_focus_and_filter(tmp_path: Path):
    from phonelink.app import PhoneLinkApp

    autostart_dir = tmp_path / "autostart"
    app = PhoneLinkApp(config_dir=tmp_path / "cfg", port=0, autostart_dir=autostart_dir)
    fake_win = FakeMainWindow()
    spy_notif = SpyNotifications()
    app._main_window = fake_win  # type: ignore[assignment]
    app._notifications = spy_notif  # type: ignore[assignment]
    app._connected = True

    sent_messages: list[dict] = []
    app.send_control_safe = lambda m: (sent_messages.append(m), True)[1]  # type: ignore[method-assign]

    app._register_actions()

    # 1. app.autostart toggles desktop entry and action state
    autostart_action = app.lookup_action("autostart")
    assert autostart_action is not None
    assert autostart_action.get_state().get_boolean() is False

    autostart_action.activate(None)
    assert autostart_action.get_state().get_boolean() is True
    desktop_entry = autostart_dir / "dev.phonelink.Desktop.desktop"
    assert desktop_entry.is_file()
    res = subprocess.run(["desktop-file-validate", str(desktop_entry)], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr

    autostart_action.activate(None)
    assert autostart_action.get_state().get_boolean() is False
    assert not desktop_entry.exists()

    # 2. app.dismiss-notification withdraws and sends dismiss
    app._store.apply_message(
        make_message(
            "notification_sync",
            {
                "notifications": [
                    {
                        "key": "act-1",
                        "package_name": "com.whatsapp",
                        "app_name": "WhatsApp",
                        "title": "Alice",
                        "body": "Hi",
                        "post_time": 1000,
                        "clearable": True,
                        "ongoing": False,
                        "can_reply": True,
                        "reply_label": "Reply",
                        "icon_png_b64": "",
                    }
                ]
            },
        )
    )
    dismiss_action = app.lookup_action("dismiss-notification")
    assert dismiss_action is not None
    dismiss_action.activate(GLib.Variant.new_string("act-1"))
    assert "act-1" in spy_notif.withdrawn
    assert sent_messages[-1]["type"] == "notification_dismiss"
    assert sent_messages[-1]["payload"] == {"key": "act-1", "source": "desktop"}

    # 3. app.reply-notification focuses notifications tab, presents MainWindow, and focuses reply entry
    reply_action = app.lookup_action("reply-notification")
    assert reply_action is not None
    reply_action.activate(GLib.Variant.new_string("act-2"))
    assert fake_win.focus_notifications_count == 1
    assert fake_win.presented >= 1
    assert fake_win.focused_reply_keys == ["act-2"]

    # 4. app.focus-notification focuses notifications tab and presents MainWindow
    prev_presented = fake_win.presented
    focus_action = app.lookup_action("focus-notification")
    assert focus_action is not None
    focus_action.activate(GLib.Variant.new_string("act-2"))
    assert fake_win.focus_notifications_count == 2
    assert fake_win.presented == prev_presented + 1

    # 5. app.notification-filter presents filter dialog on MainWindow
    filter_action = app.lookup_action("notification-filter")
    assert filter_action is not None
    filter_action.activate(None)
    assert len(fake_win.filter_dialog_present_calls) == 1

    # 6. app.pair and app.quit are registered
    assert app.lookup_action("pair") is not None
    assert app.lookup_action("quit") is not None


async def test_tls13_control_server_plan2_roundtrip_with_app(tmp_path: Path):
    from phonelink.app import PhoneLinkApp

    cfg_dir = tmp_path / "cfg"
    desktop_id = load_or_create_identity(cfg_dir)
    phone_id = load_or_create_identity(tmp_path / "phone")
    trust = TrustStore(cfg_dir / "trusted_devices.json")
    trust.pin(phone_id.sha256_hex, "Xiaomi 12", phone_id.cert_pem)

    app = PhoneLinkApp(config_dir=cfg_dir, port=0, autostart_dir=tmp_path / "autostart")
    app._identity = desktop_id
    app._trust_store = trust
    app._pairing = PairingSession()
    fake_win = FakeMainWindow()
    spy_notif = SpyNotifications()
    app._main_window = fake_win  # type: ignore[assignment]
    app._notifications = spy_notif  # type: ignore[assignment]

    loop = asyncio.get_running_loop()
    app._loop = loop
    app._server = ControlServer(
        identity=desktop_id,
        trust_store=trust,
        pairing=app._pairing,
        on_message=app._on_message,
        on_connection_change=app._on_connection_change,
        on_manual_confirm_request=app._on_manual_confirm_request,
        on_pairing_complete=app._on_pairing_complete,
        host_name="fedora-test",
    )
    bound_port = await app._server.start(host="127.0.0.1", port=0)

    try:
        mtls_ctx = _make_client_ssl_ctx(desktop_id, phone_id, tmp_path)
        reader, writer = await asyncio.open_connection("127.0.0.1", bound_port, ssl=mtls_ctx)
        try:
            writer.write(
                encode_frame(
                    make_message(
                        "hello",
                        {
                            "channel": "control",
                            "session_id": "plan2-rt",
                            "device_id": phone_id.sha256_hex,
                            "device_name": "Xiaomi 12",
                            "app_version": "0.1.0",
                            "capabilities": DEFAULT_CAPABILITIES,
                        },
                    )
                )
            )
            await writer.drain()

            server_hello = await asyncio.wait_for(read_frame(reader), timeout=2.0)
            assert server_hello["type"] == "hello"
            assert server_hello["payload"]["capabilities"] == DEFAULT_CAPABILITIES

            # Phone sends device_status & notification_post over real TLS 1.3
            writer.write(
                encode_frame(
                    make_message(
                        "device_status",
                        {
                            "battery_pct": 92,
                            "charging": False,
                            "wifi_connected": True,
                            "wifi_ssid": "Office",
                            "wifi_signal": 4,
                            "dnd_enabled": False,
                            "ringer_mode": "vibrate",
                            "dnd_access": True,
                        },
                    )
                )
            )
            writer.write(
                encode_frame(
                    make_message(
                        "notification_post",
                        {
                            "notification": {
                                "key": "tls-notif-1",
                                "package_name": "com.whatsapp",
                                "app_name": "WhatsApp",
                                "title": "Alice",
                                "body": "Over TLS 1.3",
                                "post_time": 1733068800000,
                                "clearable": True,
                                "ongoing": False,
                                "can_reply": True,
                                "reply_label": "Reply",
                                "icon_png_b64": VALID_1X1_PNG_B64,
                            }
                        },
                    )
                )
            )
            await writer.drain()

            # Allow asyncio server task to read frames and queue GLib idle callbacks
            await asyncio.sleep(0.05)
            _drain_events()

            assert app._store.device_status.battery_pct == 92
            assert app._store.device_status.ringer_mode == "vibrate"
            assert len(spy_notif.sent) == 1
            assert spy_notif.sent[0][0].key == "tls-notif-1"

            # Desktop sends quick_toggle back via app._server.send (same path as send_control_safe)
            await app._server.send(
                make_message("quick_toggle", {"target": "dnd", "value": "on"})
            )
            inbound = await asyncio.wait_for(read_frame(reader), timeout=2.0)
            assert inbound["type"] == "quick_toggle"
            assert inbound["payload"] == {"target": "dnd", "value": "on"}
        finally:
            writer.close()
            await writer.wait_closed()

        await asyncio.sleep(0.05)
        _drain_events()
        assert "tls-notif-1" in spy_notif.withdrawn
    finally:
        await app._server.stop()


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_app_do_activate_creates_main_and_pairing_windows_when_unpaired(tmp_path: Path):
    from phonelink.app import PhoneLinkApp
    from phonelink.ui.main_window import MainWindow
    from phonelink.ui.pairing_window import PairingWindow

    app = PhoneLinkApp(config_dir=tmp_path / "cfg", port=0, autostart_dir=tmp_path / "autostart")
    app._trust_store = TrustStore(tmp_path / "cfg" / "trusted_devices.json")
    app._register_actions()
    app.do_activate()

    assert isinstance(app._main_window, MainWindow)
    assert app._main_window.get_hide_on_close() is True
    assert isinstance(app._window, PairingWindow)
    assert app._window.get_hide_on_close() is True

    app._window.destroy()
    app._main_window.destroy()
