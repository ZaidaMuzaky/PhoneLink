"""GTK4 / Libadwaita user interface components for PhoneLink desktop."""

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
