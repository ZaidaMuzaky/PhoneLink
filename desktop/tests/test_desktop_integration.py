"""Tests for GNOME GNotification bridge and XDG login autostart manager."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from phonelink.desktop_integration.autostart import AutostartManager
from phonelink.desktop_integration.notifications import (
    GnomeNotificationBridge,
    notification_dbus_id,
    sms_notification_dbus_id,
)
from phonelink.state.models import NotificationItem
from phonelink.state.store import IncomingSmsAlert


class FakeGioApp:
    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []
        self.withdrawn: list[str] = []

    def send_notification(self, notif_id: str, notification: object) -> None:
        self.sent.append((notif_id, notification))

    def withdraw_notification(self, notif_id: str) -> None:
        self.withdrawn.append(notif_id)


def test_notification_dbus_id_is_deterministic_and_safe():
    id_a1 = notification_dbus_id("0|com.whatsapp|102|null|1001 🍜")
    id_a2 = notification_dbus_id("0|com.whatsapp|102|null|1001 🍜")
    id_b = notification_dbus_id("0|com.whatsapp|103|null|1001")

    assert id_a1 == id_a2
    assert id_a1 != id_b
    assert re.fullmatch(r"phonelink-notif-[0-9a-f]{16}", id_a1)


def test_gnome_notification_bridge_send_and_withdraw():
    fake_app = FakeGioApp()
    bridge = GnomeNotificationBridge(fake_app)  # type: ignore[arg-type]

    item = NotificationItem(
        key="0|com.whatsapp|102|null|1001",
        package_name="com.whatsapp",
        app_name="WhatsApp",
        title="Bob",
        body="On my way 🍜",
        post_time=1733068800015,
        clearable=True,
        ongoing=False,
        can_reply=True,
        reply_label="Reply",
    )
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x00"
    notif_id = bridge.send(item, icon_png=png_bytes)

    assert notif_id == notification_dbus_id(item.key)
    assert len(fake_app.sent) == 1
    sent_id, sent_notif = fake_app.sent[0]
    assert sent_id == notif_id
    assert sent_notif is not None

    # Fallback themed icon and non-clearable / non-replyable notification.
    item2 = NotificationItem(
        key="0|com.system|1|null|1000",
        package_name="com.system",
        app_name="System",
        title="",
        body="Connected",
        post_time=1733068800020,
        clearable=False,
        ongoing=True,
        can_reply=False,
        reply_label="",
    )
    notif_id2 = bridge.send(item2, icon_png=None)
    assert notif_id2 == notification_dbus_id(item2.key)
    assert len(fake_app.sent) == 2

    bridge.withdraw(item.key)
    assert fake_app.withdrawn == [notif_id]

    bridge.withdraw_many([item.key, item2.key])
    assert fake_app.withdrawn == [notif_id, notif_id, notif_id2]


def test_autostart_manager_enable_disable_and_desktop_file_validate(tmp_path: Path):
    autostart_dir = tmp_path / "autostart"
    exec_path = "/usr/bin/true"
    mgr = AutostartManager(autostart_dir=autostart_dir, exec_path=exec_path)

    assert mgr.entry_path == autostart_dir / "dev.phonelink.Desktop.desktop"
    assert mgr.is_enabled() is False

    assert mgr.set_enabled(True) is True
    assert mgr.is_enabled() is True
    assert mgr.entry_path.is_file()

    content = mgr.entry_path.read_text(encoding="utf-8")
    assert f"Exec={exec_path} --gapplication-service" in content
    assert "Icon=dev.phonelink.Desktop" in content
    assert "X-GNOME-Autostart-enabled=true" in content
    assert "DBusActivatable=true" in content
    assert "StartupWMClass=dev.phonelink.Desktop" in content

    result = subprocess.run(
        ["desktop-file-validate", str(mgr.entry_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"desktop-file-validate failed: {result.stdout}{result.stderr}"

    assert mgr.set_enabled(False) is False
    assert mgr.is_enabled() is False
    assert not mgr.entry_path.exists()

    # Disabling again when already absent stays clean.
    assert mgr.set_enabled(False) is False


def test_sms_notification_dbus_id_is_deterministic_and_safe():
    id_a1 = sms_notification_dbus_id("12")
    id_a2 = sms_notification_dbus_id("12")
    id_b = sms_notification_dbus_id("15")
    id_sender = sms_notification_dbus_id("+15551234567")

    assert id_a1 == id_a2
    assert id_a1 != id_b
    assert id_a1 != id_sender
    assert re.fullmatch(r"phonelink-sms-[0-9a-f]{16}", id_a1)


def test_gnome_notification_bridge_send_sms_and_withdraw(monkeypatch):
    import phonelink.desktop_integration.notifications as notif_mod
    from gi.repository import Gio

    fake_app = FakeGioApp()
    bridge = GnomeNotificationBridge(fake_app)  # type: ignore[arg-type]

    # 1. Smoke-test against the real Gio.Notification (PyGObject does not expose
    # GLib's private g_notification_serialize() symbol).
    alert = IncomingSmsAlert(
        thread_id="12",
        sender="+15551234567",
        display_name="Alice & <Bob>",
        body_preview="Dinner at 7? 🍜",
    )
    notif_id = bridge.send_sms(alert)
    assert notif_id == sms_notification_dbus_id("12")
    assert len(fake_app.sent) == 1
    sent_id, sent_notif = fake_app.sent[0]
    assert sent_id == notif_id
    assert isinstance(sent_notif, Gio.Notification)

    bridge.withdraw_sms("12")
    assert fake_app.withdrawn == [notif_id]

    # 2. Record exact Gio.Notification builder calls for title/body/action/button parity.
    class RecordingNotification:
        def __init__(self, title: str) -> None:
            self.title = title
            self.body = ""
            self.icon = None
            self.default_action: tuple[str, object] | None = None
            self.buttons: list[tuple[str, str, object]] = []

        @classmethod
        def new(cls, title: str) -> RecordingNotification:
            return cls(title)

        def set_body(self, body: str) -> None:
            self.body = body

        def set_icon(self, icon: object) -> None:
            self.icon = icon

        def set_default_action_and_target(self, action: str, target: object) -> None:
            self.default_action = (action, target.unpack() if hasattr(target, "unpack") else target)

        def add_button_with_target(self, label: str, action: str, target: object) -> None:
            self.buttons.append(
                (label, action, target.unpack() if hasattr(target, "unpack") else target)
            )

    monkeypatch.setattr(notif_mod.Gio, "Notification", RecordingNotification)
    rec_app = FakeGioApp()
    rec_bridge = GnomeNotificationBridge(rec_app)  # type: ignore[arg-type]

    rec_id = rec_bridge.send_sms(alert)
    assert rec_id == sms_notification_dbus_id("12")
    rec_notif = rec_app.sent[0][1]
    assert isinstance(rec_notif, RecordingNotification)
    assert rec_notif.title == "Alice & <Bob>"
    assert rec_notif.body == "Dinner at 7? 🍜"
    assert rec_notif.default_action == ("app.focus-sms-thread", "12")
    assert rec_notif.buttons == [("Reply", "app.focus-sms-thread", "12")]

    # Empty thread_id falls back to sender for notification ID, action target stays alert.thread_id.
    alert_no_tid = IncomingSmsAlert(
        thread_id="",
        sender="+15559876543",
        display_name="",
        body_preview="",
    )
    notif_id_sender = rec_bridge.send_sms(alert_no_tid)
    assert notif_id_sender == sms_notification_dbus_id("+15559876543")
    rec_sender = rec_app.sent[1][1]
    assert isinstance(rec_sender, RecordingNotification)
    assert rec_sender.title == "+15559876543"
    assert rec_sender.body != ""
    assert rec_sender.default_action == ("app.focus-sms-thread", "")

    # Empty sender, display_name, and body_preview fall back to non-empty strings.
    alert_empty = IncomingSmsAlert(
        thread_id="99",
        sender="",
        display_name="",
        body_preview="",
    )
    rec_bridge.send_sms(alert_empty)
    rec_empty = rec_app.sent[2][1]
    assert isinstance(rec_empty, RecordingNotification)
    assert rec_empty.title != ""
    assert rec_empty.body != ""
    assert rec_empty.default_action == ("app.focus-sms-thread", "99")


def test_gnome_notification_bridge_send_incoming_call_and_withdraw(monkeypatch):
    import phonelink.desktop_integration.notifications as notif_mod
    from gi.repository import Gio
    from phonelink.desktop_integration.notifications import INCOMING_CALL_NOTIF_ID
    from phonelink.state.models import CallState

    assert INCOMING_CALL_NOTIF_ID == "phonelink-incoming-call"

    fake_app = FakeGioApp()
    bridge = GnomeNotificationBridge(fake_app)  # type: ignore[arg-type]

    # 1. Smoke-test against real Gio.Notification (PyGObject lacks g_notification_serialize()).
    call_named = CallState(
        state="ringing",
        call_id="call-1",
        number="+15551234567",
        display_name="Alice & <Bob>",
        direction="incoming",
        started_at_ms=0,
        muted=False,
        bt_hfp_active=True,
    )
    notif_id = bridge.send_incoming_call(call_named)
    assert notif_id == INCOMING_CALL_NOTIF_ID
    assert len(fake_app.sent) == 1
    sent_id, sent_notif = fake_app.sent[0]
    assert sent_id == INCOMING_CALL_NOTIF_ID
    assert isinstance(sent_notif, Gio.Notification)

    bridge.withdraw_incoming_call()
    assert fake_app.withdrawn == [INCOMING_CALL_NOTIF_ID]

    # 2. Record exact Gio.Notification builder calls for title/body/icon/priority/actions/buttons.
    class RecordingNotification:
        def __init__(self, title: str) -> None:
            self.title = title
            self.body = ""
            self.icon = None
            self.priority = None
            self.default_action: str | None = None
            self.buttons: list[tuple[str, str]] = []

        @classmethod
        def new(cls, title: str) -> RecordingNotification:
            return cls(title)

        def set_body(self, body: str) -> None:
            self.body = body

        def set_icon(self, icon: object) -> None:
            self.icon = icon

        def set_priority(self, priority: object) -> None:
            self.priority = priority

        def set_default_action(self, action: str) -> None:
            self.default_action = action

        def add_button(self, label: str, action: str) -> None:
            self.buttons.append((label, action))

    monkeypatch.setattr(notif_mod.Gio, "Notification", RecordingNotification)
    rec_app = FakeGioApp()
    rec_bridge = GnomeNotificationBridge(rec_app)  # type: ignore[arg-type]

    rec_id = rec_bridge.send_incoming_call(call_named)
    assert rec_id == INCOMING_CALL_NOTIF_ID
    rec_notif = rec_app.sent[0][1]
    assert isinstance(rec_notif, RecordingNotification)
    assert rec_notif.title == "Incoming Call"
    assert rec_notif.body == "Alice & <Bob> (+15551234567)"
    assert rec_notif.icon is not None
    assert isinstance(rec_notif.icon, Gio.ThemedIcon)
    assert rec_notif.icon.get_names()[0] == "call-start-symbolic"
    assert rec_notif.priority == Gio.NotificationPriority.URGENT
    assert rec_notif.default_action == "app.focus-calls"
    assert rec_notif.buttons == [
        ("Answer", "app.call-answer"),
        ("Decline", "app.call-decline"),
    ]

    # Display name only (no number)
    call_name_only = CallState(
        state="ringing",
        call_id="call-2",
        number="",
        display_name="Mom",
        direction="incoming",
        started_at_ms=0,
        muted=False,
        bt_hfp_active=False,
    )
    rec_bridge.send_incoming_call(call_name_only)
    assert rec_app.sent[1][1].body == "Mom"

    # Number only (no display name)
    call_num_only = CallState(
        state="ringing",
        call_id="call-3",
        number="+15550009999",
        display_name="   ",
        direction="incoming",
        started_at_ms=0,
        muted=False,
        bt_hfp_active=False,
    )
    rec_bridge.send_incoming_call(call_num_only)
    assert rec_app.sent[2][1].body == "+15550009999"

    # Identical display_name and number avoids duplicate "(+1555...)"
    call_same = CallState(
        state="ringing",
        call_id="call-4",
        number="+15550009999",
        display_name="+15550009999",
        direction="incoming",
        started_at_ms=0,
        muted=False,
        bt_hfp_active=False,
    )
    rec_bridge.send_incoming_call(call_same)
    assert rec_app.sent[3][1].body == "+15550009999"

    # Blank display_name and number fall back to "Unknown Caller"
    call_unknown = CallState(
        state="ringing",
        call_id="call-5",
        number="",
        display_name="",
        direction="incoming",
        started_at_ms=0,
        muted=False,
        bt_hfp_active=False,
    )
    rec_bridge.send_incoming_call(call_unknown)
    assert rec_app.sent[4][1].title == "Incoming Call"
    assert rec_app.sent[4][1].body == "Unknown Caller"

    rec_bridge.withdraw_incoming_call()
    assert rec_app.withdrawn == [INCOMING_CALL_NOTIF_ID]

