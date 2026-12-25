"""GTK4 / Libadwaita user interface components for PhoneLink desktop."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from phonelink.ui.calls_view import CallsView
    from phonelink.ui.files_view import FilesView
    from phonelink.ui.messages_view import MessagesView
    from phonelink.ui.pairing_window import (
        PairingWindow,
        qr_data_to_texture,
        qr_matrix_to_rgb_bytes,
    )
    from phonelink.ui.photos_view import PhotoLightboxDialog, PhotosView
    from phonelink.ui.theme import (
        APP_CSS,
        APP_ICON_NAME,
        create_logo_widget,
        desktop_icons_dir,
        install_theme,
    )

_PAIRING_EXPORTS = frozenset(
    {
        "PairingWindow",
        "qr_data_to_texture",
        "qr_matrix_to_rgb_bytes",
    }
)
_PHOTOS_EXPORTS = frozenset(
    {
        "PhotoLightboxDialog",
        "PhotosView",
    }
)
_THEME_EXPORTS = frozenset(
    {
        "APP_CSS",
        "APP_ICON_NAME",
        "create_logo_widget",
        "desktop_icons_dir",
        "install_theme",
    }
)

__all__ = [
    "APP_CSS",
    "APP_ICON_NAME",
    "CallsView",
    "FilesView",
    "MessagesView",
    "PairingWindow",
    "PhotoLightboxDialog",
    "PhotosView",
    "create_logo_widget",
    "desktop_icons_dir",
    "install_theme",
    "qr_data_to_texture",
    "qr_matrix_to_rgb_bytes",
]


def __getattr__(name: str) -> object:
    if name in _PAIRING_EXPORTS:
        from phonelink.ui import pairing_window

        return getattr(pairing_window, name)
    if name == "CallsView":
        from phonelink.ui import calls_view

        return getattr(calls_view, name)
    if name == "FilesView":
        from phonelink.ui import files_view

        return getattr(files_view, name)
    if name == "MessagesView":
        from phonelink.ui import messages_view

        return getattr(messages_view, name)
    if name in _PHOTOS_EXPORTS:
        from phonelink.ui import photos_view

        return getattr(photos_view, name)
    if name in _THEME_EXPORTS:
        from phonelink.ui import theme

        return getattr(theme, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
