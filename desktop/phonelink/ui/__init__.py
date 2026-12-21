"""GTK4 / Libadwaita user interface components for PhoneLink desktop."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from phonelink.ui.pairing_window import (
        PairingWindow,
        qr_data_to_texture,
        qr_matrix_to_rgb_bytes,
    )

__all__ = [
    "PairingWindow",
    "qr_data_to_texture",
    "qr_matrix_to_rgb_bytes",
]


def __getattr__(name: str) -> object:
    if name in __all__:
        from phonelink.ui import pairing_window

        return getattr(pairing_window, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
