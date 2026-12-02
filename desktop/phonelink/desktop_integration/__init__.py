"""GNOME desktop integration helpers (GNotification bridge and XDG login autostart)."""

from phonelink.desktop_integration.autostart import AutostartManager
from phonelink.desktop_integration.notifications import (
    GnomeNotificationBridge,
    notification_dbus_id,
)

__all__ = [
    "AutostartManager",
    "GnomeNotificationBridge",
    "notification_dbus_id",
]
