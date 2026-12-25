"""GTK4 / Libadwaita pairing window with pure-Python QR matrix rendering (zero Pillow)."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

import qrcode
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from phonelink.security.pairing import PairingBundle
from phonelink.ui.theme import create_logo_widget


def qr_matrix_to_rgb_bytes(
    data: str,
    box_size: int = 8,
    border: int = 4,
) -> tuple[bytes, int, int]:
    """Render `data` into packed R8G8B8 bytes `(rgb_bytes, width, height)` without Pillow."""
    if box_size < 1:
        raise ValueError("box_size must be >= 1")
    if border < 0:
        raise ValueError("border must be >= 0")

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=border,
    )
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()

    rows = len(matrix)
    cols = len(matrix[0]) if rows else 0
    width = cols * box_size
    height = rows * box_size

    dark_cell = b"\x00\x00\x00" * box_size
    light_cell = b"\xff\xff\xff" * box_size

    buf = bytearray()
    for row in matrix:
        row_bytes = b"".join(dark_cell if cell else light_cell for cell in row)
        for _ in range(box_size):
            buf.extend(row_bytes)

    return bytes(buf), width, height


def qr_data_to_texture(
    data: str,
    box_size: int = 8,
    border: int = 4,
) -> Gdk.MemoryTexture:
    """Create a `Gdk.MemoryTexture` (R8G8B8) directly from a QR matrix without Pillow."""
    rgb, width, height = qr_matrix_to_rgb_bytes(data, box_size=box_size, border=border)
    return Gdk.MemoryTexture.new(
        width,
        height,
        Gdk.MemoryFormat.R8G8B8,
        GLib.Bytes.new(rgb),
        width * 3,
    )


class PairingWindow(Adw.ApplicationWindow):
    """Main pairing and status window (hides on close so the background service keeps running)."""

    def __init__(
        self,
        application: Adw.Application,
        on_refresh_pairing: Callable[[], None],
    ) -> None:
        super().__init__(application=application)
        self._on_refresh_pairing = on_refresh_pairing
        self._device_rows: list[Gtk.Widget] = []

        self.set_title("PhoneLink")
        self.set_default_size(460, 680)
        self.set_hide_on_close(True)

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header = Adw.HeaderBar()
        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Generate New Pairing Code")
        refresh_btn.connect("clicked", lambda _btn: self._on_refresh_pairing())
        header.pack_start(refresh_btn)

        menu = Gio.Menu()
        menu.append("Quit PhoneLink", "app.quit")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Main Menu")
        header.pack_end(menu_btn)
        toolbar_view.add_top_bar(header)

        top_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self._lan_banner = Adw.Banner(
            title="No active LAN network detected. Connect to Wi-Fi or Ethernet to pair.",
            button_label="Retry",
        )
        self._lan_banner.set_revealed(False)
        self._lan_banner.connect("button-clicked", lambda _b: self._on_refresh_pairing())
        top_box.append(self._lan_banner)

        self._status_banner = Adw.Banner(title="Waiting for phone connection...")
        self._status_banner.set_revealed(True)
        top_box.append(self._status_banner)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        top_box.append(scrolled)
        toolbar_view.set_content(top_box)

        clamp = Adw.Clamp(maximum_size=440, tightening_threshold=360)
        clamp.set_margin_top(16)
        clamp.set_margin_bottom(24)
        clamp.set_margin_start(16)
        clamp.set_margin_end(16)
        scrolled.set_child(clamp)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        clamp.set_child(content)

        # QR Code section
        qr_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        qr_box.set_halign(Gtk.Align.CENTER)

        qr_heading_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        qr_heading_row.set_halign(Gtk.Align.CENTER)
        qr_heading_row.append(create_logo_widget(24))

        qr_heading = Gtk.Label(label="Scan with PhoneLink on Android")
        qr_heading.add_css_class("title-3")
        qr_heading_row.append(qr_heading)
        qr_box.append(qr_heading_row)

        qr_frame = Gtk.Frame()
        self._qr_picture = Gtk.Picture()
        self._qr_picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._qr_picture.set_size_request(240, 240)
        self._qr_picture.set_can_shrink(True)
        qr_frame.set_child(self._qr_picture)
        qr_box.append(qr_frame)

        self._qr_hint = Gtk.Label(label="Single-use QR code expires in 3 minutes.")
        self._qr_hint.add_css_class("dim-label")
        self._qr_hint.set_wrap(True)
        self._qr_hint.set_justify(Gtk.Justification.CENTER)
        qr_box.append(self._qr_hint)

        content.append(qr_box)

        # Manual Pairing section
        manual_group = Adw.PreferencesGroup(
            title="Manual Pairing",
            description="Or enter the desktop address and 6-digit code in the Android app.",
        )

        self._ip_row = Adw.ActionRow(title="Desktop Address", subtitle="Unavailable")
        manual_group.add(self._ip_row)

        self._code_row = Adw.ActionRow(title="6-Digit Pairing Code")
        self._code_label = Gtk.Label(label="------")
        self._code_label.add_css_class("title-2")
        self._code_label.add_css_class("monospace")
        self._code_label.set_selectable(True)
        self._code_row.add_suffix(self._code_label)
        manual_group.add(self._code_row)

        new_code_btn = Gtk.Button(label="Generate New Code")
        new_code_btn.set_halign(Gtk.Align.CENTER)
        new_code_btn.set_margin_top(8)
        new_code_btn.add_css_class("pill")
        new_code_btn.connect("clicked", lambda _btn: self._on_refresh_pairing())

        content.append(manual_group)
        content.append(new_code_btn)

        # Paired Devices section
        self._devices_group = Adw.PreferencesGroup(title="Paired Devices")
        content.append(self._devices_group)
        self.set_paired_devices([])

    def set_no_lan_warning(self, visible: bool) -> None:
        """Show or hide the inline missing-LAN-network Adw.Banner."""
        self._lan_banner.set_revealed(visible)

    def set_connection_status(self, connected: bool, device_label: str | None = None) -> None:
        """Update the live Connected / Waiting status banner."""
        if connected:
            label = device_label or "Android Device"
            self._status_banner.set_title(f"Connected: {label}")
        else:
            self._status_banner.set_title("Waiting for phone connection...")
        self._status_banner.set_revealed(True)

    def set_pairing_bundle(
        self,
        bundle: PairingBundle | None,
        ips: list[str],
        port: int,
    ) -> None:
        """Render the QR texture and manual pairing IP + 6-digit code."""
        if bundle is None or not ips:
            self._qr_picture.set_paintable(None)
            self._ip_row.set_subtitle("No active LAN IP")
            self._code_label.set_label("------")
            self._qr_hint.set_label("Connect to a local Wi-Fi or Ethernet network to generate a pairing code.")
            return

        texture = qr_data_to_texture(bundle.qr_json, box_size=8, border=4)
        self._qr_picture.set_paintable(texture)
        self._ip_row.set_subtitle(", ".join(f"{ip}:{port}" for ip in ips))
        self._code_label.set_label(bundle.manual_code)
        self._qr_hint.set_label("Single-use QR code expires in 3 minutes.")

    def mark_pairing_code_used(self) -> None:
        """Clear consumed single-use QR texture and 6-digit manual code after pairing completes."""
        self._qr_picture.set_paintable(None)
        self._code_label.set_label("------")
        self._qr_hint.set_label("Pairing code used — click Generate New Code to pair another device")

    def set_paired_devices(self, devices: list[dict]) -> None:
        """Refresh the paired devices list."""
        for row in self._device_rows:
            self._devices_group.remove(row)
        self._device_rows.clear()

        if not devices:
            empty_row = Adw.ActionRow(title="No devices paired yet")
            self._devices_group.add(empty_row)
            self._device_rows.append(empty_row)
            return

        for entry in devices:
            name = str(entry.get("name") or "Android Device")
            fp = str(entry.get("sha256_hex") or entry.get("device_id") or "")
            subtitle = f"Fingerprint: {fp[:16]}..." if fp else ""
            row = Adw.ActionRow(title=name, subtitle=subtitle)
            self._devices_group.add(row)
            self._device_rows.append(row)

    def prompt_manual_confirm(
        self,
        device_id: str,
        device_name: str,
        sas_code: str,
        on_decision: Callable[[bool], None],
    ) -> None:
        """Show an explicit Confirm / Reject Adw.AlertDialog for manual SAS verification."""
        decided = False

        def _finish(approved: bool) -> None:
            nonlocal decided
            if decided:
                return
            decided = True
            on_decision(approved)

        dialog = Adw.AlertDialog(
            heading="Confirm Pairing?",
            body=(
                f"{device_name} ({device_id[:12]}...) wants to pair.\n\n"
                f"Confirm that this 6-digit verification code matches your phone:\n\n"
                f"{sas_code}"
            ),
        )
        dialog.add_response("reject", "Reject")
        dialog.set_response_appearance("reject", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.add_response("confirm", "Confirm")
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("reject")
        dialog.set_close_response("reject")

        dialog.connect("response", lambda _dlg, response: _finish(response == "confirm"))
        dialog.present(self)
