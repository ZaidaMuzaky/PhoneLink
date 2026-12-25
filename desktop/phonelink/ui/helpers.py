"""GTK4 / Libadwaita UI helpers for status icons, timestamps, and safe PNG decoding."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, GLib, Gtk

from phonelink.state.models import MAX_ICON_PNG_BYTES

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

_WIFI_SIGNAL_ICONS = (
    "network-wireless-signal-none-symbolic",
    "network-wireless-signal-weak-symbolic",
    "network-wireless-signal-ok-symbolic",
    "network-wireless-signal-good-symbolic",
    "network-wireless-signal-excellent-symbolic",
)

_RINGER_ICONS = {
    "normal": "audio-volume-high-symbolic",
    "vibrate": "preferences-system-notifications-symbolic",
    "silent": "audio-volume-muted-symbolic",
}

_RINGER_LABELS = {
    "normal": "Ring",
    "vibrate": "Vibrate",
    "silent": "Silent",
}

_NEXT_RINGER_MODE = {
    "normal": "vibrate",
    "vibrate": "silent",
    "silent": "normal",
}


def battery_icon_name(pct: int, charging: bool) -> str:
    """Return the symbolic battery icon name for `pct` (-1..100) and `charging`."""
    if pct < 0:
        return "battery-missing-symbolic"
    bucket = (min(100, max(0, pct)) // 10) * 10
    if charging:
        if bucket == 100:
            return "battery-level-100-charged-symbolic"
        return f"battery-level-{bucket}-charging-symbolic"
    return f"battery-level-{bucket}-symbolic"


def wifi_icon_name(connected: bool, signal: int) -> str:
    """Return the symbolic Wi-Fi icon name for `connected` and signal level (0..4)."""
    if not connected:
        return "network-wireless-offline-symbolic"
    clamped = min(4, max(0, signal))
    return _WIFI_SIGNAL_ICONS[clamped]


def ringer_icon_name(mode: str) -> str:
    """Return the symbolic icon name for ringer mode (`normal`, `vibrate`, `silent`)."""
    return _RINGER_ICONS.get(mode, "audio-volume-high-symbolic")


def ringer_label(mode: str) -> str:
    """Return the human-readable label for a ringer mode."""
    return _RINGER_LABELS.get(mode, "Ring")


def next_ringer_mode(current: str) -> str:
    """Cycle ringer mode: normal -> vibrate -> silent -> normal (unknown -> normal)."""
    return _NEXT_RINGER_MODE.get(current, "normal")


def format_timestamp_ms(post_time_ms: int, now_ms: int | None = None) -> str:
    """Format a millisecond timestamp as a short relative age string."""
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    diff_sec = max(0, (now_ms - post_time_ms) // 1000)
    if diff_sec < 60:
        return "Just now"
    if diff_sec < 3600:
        return f"{diff_sec // 60}m ago"
    if diff_sec < 86_400:
        return f"{diff_sec // 3600}h ago"
    return f"{diff_sec // 86_400}d ago"


def png_bytes_to_texture(png_bytes: bytes | None) -> Gdk.Texture | None:
    """Safely decode PNG bytes (<= 32 KiB) into a `Gdk.Texture`, or `None` if invalid."""
    if not isinstance(png_bytes, (bytes, bytearray)) or not png_bytes:
        return None
    raw = bytes(png_bytes)
    if len(raw) > MAX_ICON_PNG_BYTES or not raw.startswith(PNG_MAGIC):
        return None
    try:
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(raw))
    except (GLib.Error, Exception):
        return None


def make_app_image(
    png_bytes: bytes | None,
    pixel_size: int = 24,
    fallback_icon: str = "phone-symbolic",
) -> Gtk.Image:
    """Build a `Gtk.Image` from validated PNG bytes, falling back to a symbolic icon."""
    texture = png_bytes_to_texture(png_bytes)
    if texture is not None:
        image = Gtk.Image.new_from_paintable(texture)
    else:
        image = Gtk.Image.new_from_icon_name(fallback_icon)
    image.set_pixel_size(pixel_size)
    return image
