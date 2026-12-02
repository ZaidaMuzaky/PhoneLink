"""Tests for GNOME GNotification bridge and XDG login autostart manager."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from phonelink.desktop_integration.autostart import AutostartManager
from phonelink.desktop_integration.notifications import (
    GnomeNotificationBridge,
    notification_dbus_id,
)
from phonelink.state.models import NotificationItem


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
