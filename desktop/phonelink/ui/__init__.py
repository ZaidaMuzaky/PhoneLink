"""GTK4 / Libadwaita user interface components for PhoneLink desktop."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from phonelink.ui.files_view import FilesView
    from phonelink.ui.pairing_window import (
        PairingWindow,
        qr_data_to_texture,
        qr_matrix_to_rgb_bytes,
    )

_PAIRING_EXPORTS = frozenset(
    {
        "PairingWindow",
        "qr_data_to_texture",
        "qr_matrix_to_rgb_bytes",
    }
)

__all__ = [
    "FilesView",
    "PairingWindow",
    "qr_data_to_texture",
    "qr_matrix_to_rgb_bytes",
]


def __getattr__(name: str) -> object:
    if name in _PAIRING_EXPORTS:
        from phonelink.ui import pairing_window

        return getattr(pairing_window, name)
    if name == "FilesView":
        from phonelink.ui import files_view

        return getattr(files_view, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
