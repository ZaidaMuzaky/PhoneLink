"""Native GNOME `Gio.Notification` bridge for incoming phone notifications."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

import gi

gi.require_version("Gio", "2.0")

from gi.repository import Gio, GLib

from phonelink.state.models import CallState, NotificationItem
from phonelink.state.store import IncomingSmsAlert

INCOMING_CALL_NOTIF_ID = "phonelink-incoming-call"


def notification_dbus_id(key: str) -> str:
    """Compute a deterministic, D-Bus-safe notification identifier from a phone key."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"phonelink-notif-{digest}"


def sms_notification_dbus_id(key: str) -> str:
    """Compute a deterministic, D-Bus-safe notification ID for an SMS thread/sender key."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"phonelink-sms-{digest}"


def _format_notification_text(item: NotificationItem) -> tuple[str, str]:
    title = item.title or item.app_name or "Phone Notification"
    if item.title and item.app_name and item.body:
        body = f"{item.app_name}: {item.body}"
    elif item.title:
        body = item.body or item.app_name
    else:
        body = item.body
    return title, body


def _format_sms_notification_text(alert: IncomingSmsAlert) -> tuple[str, str]:
    title = alert.display_name or alert.sender or "New SMS Message"
    body = alert.body_preview or "Open PhoneLink to view message"
    return title, body


def _format_incoming_call_text(call: CallState) -> tuple[str, str]:
    name = call.display_name.strip()
    number = call.number.strip()
    if name and number and name != number:
        body = f"{name} ({number})"
    else:
        body = name or number or "Unknown Caller"
    return "Incoming Call", body


class GnomeNotificationBridge:
    """Publishes and withdraws `Gio.Notification` banners via `Gio.Application`."""

    def __init__(self, app: Gio.Application) -> None:
        self._app = app

    def send(self, item: NotificationItem, icon_png: bytes | None = None) -> str:
        """Send or update a GNOME notification banner and return its D-Bus notification ID."""
        notif_id = notification_dbus_id(item.key)
        title, body = _format_notification_text(item)
        notif = Gio.Notification.new(title)
        if body:
            notif.set_body(body)

        icon: Gio.Icon = (
            Gio.BytesIcon.new(GLib.Bytes.new(icon_png))
            if icon_png
            else Gio.ThemedIcon.new("phone-symbolic")
        )
        notif.set_icon(icon)

        target = GLib.Variant.new_string(item.key)
        notif.set_default_action_and_target("app.focus-notification", target)
        if item.clearable:
            notif.add_button_with_target("Dismiss", "app.dismiss-notification", target)
        if item.can_reply:
            notif.add_button_with_target(
                item.reply_label or "Reply",
                "app.reply-notification",
                target,
            )

        self._app.send_notification(notif_id, notif)
        return notif_id

    def withdraw(self, key: str) -> None:
        """Withdraw a previously published notification by its phone key."""
        self._app.withdraw_notification(notification_dbus_id(key))

    def withdraw_many(self, keys: Iterable[str]) -> None:
        """Withdraw multiple notifications by their phone keys."""
        for key in keys:
            self.withdraw(key)

    def send_sms(self, alert: IncomingSmsAlert) -> str:
        """Send or update a GNOME notification for an incoming SMS alert and return its ID."""
        key = alert.thread_id or alert.sender
        notif_id = sms_notification_dbus_id(key)
        title, body = _format_sms_notification_text(alert)
        notif = Gio.Notification.new(title)
        if body:
            notif.set_body(body)
        notif.set_icon(Gio.ThemedIcon.new("mail-unread-symbolic"))

        target = GLib.Variant.new_string(alert.thread_id)
        notif.set_default_action_and_target("app.focus-sms-thread", target)
        notif.add_button_with_target("Reply", "app.focus-sms-thread", target)

        self._app.send_notification(notif_id, notif)
        return notif_id

    def withdraw_sms(self, thread_id: str) -> None:
        """Withdraw a previously published SMS notification by its thread ID."""
        self._app.withdraw_notification(sms_notification_dbus_id(thread_id))

    def send_incoming_call(self, call: CallState) -> str:
        """Send or replace an urgent GNOME notification for an incoming phone call."""
        title, body = _format_incoming_call_text(call)
        notif = Gio.Notification.new(title)
        notif.set_body(body)
        notif.set_icon(Gio.ThemedIcon.new("call-start-symbolic"))
        notif.set_priority(Gio.NotificationPriority.URGENT)
        notif.set_default_action("app.focus-calls")
        notif.add_button("Answer", "app.call-answer")
        notif.add_button("Decline", "app.call-decline")

        self._app.send_notification(INCOMING_CALL_NOTIF_ID, notif)
        return INCOMING_CALL_NOTIF_ID

    def withdraw_incoming_call(self) -> None:
        """Withdraw any active incoming call notification."""
        self._app.withdraw_notification(INCOMING_CALL_NOTIF_ID)
