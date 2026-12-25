"""Shared GTK4 / Libadwaita CSS theme and branding helpers (zero top-level `gi` import)."""

from __future__ import annotations

import weakref
from pathlib import Path

APP_ICON_NAME = "dev.phonelink.Desktop"

APP_CSS = """
.phonelink-sidebar {
    background-color: @headerbar_bg_color;
    border-right: 1px solid @borders;
    color: @window_fg_color;
}

.phonelink-rail {
    background-color: @headerbar_bg_color;
    border-right: 1px solid @borders;
    color: @window_fg_color;
}

.phonelink-device-card {
    background-color: @card_bg_color;
    border: 1px solid @borders;
    border-radius: 12px;
    padding: 8px 10px;
}

.phonelink-quick-controls {
    background-color: transparent;
    padding-top: 2px;
}

.phonelink-nav-row {
    border-radius: 8px;
    min-height: 36px;
    padding: 4px 10px;
}

.phonelink-nav-row:selected {
    background-color: alpha(@accent_bg_color, 0.16);
    color: @accent_bg_color;
}

.phonelink-rail-btn {
    min-width: 44px;
    min-height: 44px;
    border-radius: 10px;
    padding: 0;
}

.phonelink-rail-btn.suggested-action {
    background-color: @accent_bg_color;
    color: @accent_fg_color;
}

.phonelink-badge {
    background-color: @accent_bg_color;
    color: @accent_fg_color;
    border-radius: 9999px;
    font-size: 11px;
    font-weight: 700;
    min-width: 18px;
    min-height: 18px;
    padding: 1px 6px;
}

.phonelink-status-online {
    color: @success_color;
}

.phonelink-content {
    background-color: @window_bg_color;
    color: @window_fg_color;
}
"""

_INSTALLED_DISPLAY_REFS: list[weakref.ref[object]] = []
_INSTALLED_DISPLAY_IDS: set[int] = set()
_CSS_PROVIDER: object | None = None


def desktop_icons_dir() -> Path:
    """Resolve `desktop/data/icons` relative to this module."""
    return Path(__file__).resolve().parents[2] / "data" / "icons"


def _is_display_installed(display: object) -> bool:
    alive_refs: list[weakref.ref[object]] = []
    found = False
    for ref in _INSTALLED_DISPLAY_REFS:
        obj = ref()
        if obj is not None:
            alive_refs.append(ref)
            if obj is display:
                found = True
    _INSTALLED_DISPLAY_REFS[:] = alive_refs
    return found or id(display) in _INSTALLED_DISPLAY_IDS


def _mark_display_installed(display: object) -> None:
    try:
        _INSTALLED_DISPLAY_REFS.append(weakref.ref(display))
    except TypeError:
        _INSTALLED_DISPLAY_IDS.add(id(display))


def install_theme(display: object | None = None) -> bool:
    """Register bundled icons and load `APP_CSS` onto `display` idempotently."""
    global _CSS_PROVIDER

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gtk

    target = display if display is not None else Gdk.Display.get_default()
    if target is None:
        return False

    if _is_display_installed(target):
        return True

    icons_dir = desktop_icons_dir()
    if icons_dir.is_dir():
        icon_theme = Gtk.IconTheme.get_for_display(target)
        if icon_theme is not None:
            icons_str = str(icons_dir)
            existing_paths = icon_theme.get_search_path() or []
            if icons_str not in existing_paths:
                icon_theme.add_search_path(icons_str)

    provider = Gtk.CssProvider()
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(APP_CSS)
    else:
        provider.load_from_data(APP_CSS.encode("utf-8"))

    Gtk.StyleContext.add_provider_for_display(
        target,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )
    _CSS_PROVIDER = provider
    _mark_display_installed(target)
    return True


def create_logo_widget(pixel_size: int = 24) -> object:
    """Create a `Gtk.Image` displaying the unified Synced Link app icon."""
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    image = Gtk.Image.new_from_icon_name(APP_ICON_NAME)
    image.set_pixel_size(int(pixel_size))
    return image
