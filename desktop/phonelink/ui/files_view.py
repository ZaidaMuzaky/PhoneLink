"""GTK4 / Libadwaita FilesView widget for sending, receiving, and tracking file transfers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from phonelink.transfer.manager import TERMINAL_STATES, TransferRecord

_STATUS_LABELS = {
    "queued": "Queued",
    "offering": "Waiting for phone…",
    "transferring": "Transferring",
    "completed": "Completed",
    "failed": "Failed",
    "cancelled": "Cancelled",
}


def _format_bytes(num_bytes: int) -> str:
    """Format a byte count as a concise human-readable string."""
    value = max(0, int(num_bytes))
    if value < 1024:
        return f"{value} B"
    scaled = float(value)
    for unit in ("KB", "MB", "GB", "TB"):
        scaled /= 1024.0
        if scaled < 1024.0 or unit == "TB":
            return f"{scaled:.1f} {unit}"
    return f"{value} B"


def _layout_kind(record: TransferRecord) -> str:
    if record.state not in TERMINAL_STATES:
        return "active"
    if record.state == "completed" and record.direction == "phone_to_desktop":
        return "terminal_open"
    return "terminal"


@dataclass
class _RowWidgets:
    row: Adw.ActionRow
    icon: Gtk.Image
    layout_kind: str
    progress_bar: Gtk.ProgressBar | None = None
    cancel_button: Gtk.Button | None = None
    status_label: Gtk.Label | None = None
    open_button: Gtk.Button | None = None


def _extract_local_paths(value: object) -> list[Path]:
    """Extract local filesystem `Path` objects from a dropped `Gdk.FileList`."""
    if value is None or not hasattr(value, "get_files"):
        return []
    paths: list[Path] = []
    for gio_file in value.get_files():
        if gio_file is None:
            continue
        raw_path = gio_file.get_path()
        if raw_path:
            paths.append(Path(raw_path))
    return paths


def _build_subtitle(record: TransferRecord) -> str:
    total_str = _format_bytes(record.size_bytes)
    done_str = _format_bytes(record.bytes_transferred)
    direction_txt = "Sending" if record.direction == "desktop_to_phone" else "Receiving"

    if record.state == "queued":
        return f"{direction_txt} · Queued · {total_str}"
    if record.state == "offering":
        return f"{direction_txt} · Waiting for phone… · {total_str}"
    if record.state == "transferring":
        return f"{direction_txt} · {done_str} / {total_str}"
    if record.state == "completed":
        return f"Completed · {total_str}"
    if record.state == "failed":
        if record.error:
            return f"Failed: {record.error} · {total_str}"
        return f"Failed · {total_str}"
    if record.state == "cancelled":
        if record.error:
            return f"Cancelled ({record.error}) · {total_str}"
        return f"Cancelled · {total_str}"
    return f"{_STATUS_LABELS.get(record.state, record.state.capitalize())} · {total_str}"


class FilesView(Gtk.Box):
    """Displays drag-and-drop file sending, toolbar actions, and active/finished transfers."""

    def __init__(
        self,
        *,
        on_send_files: Callable[[list[Path]], None],
        on_cancel_transfer: Callable[[str], None],
        on_clear_finished: Callable[[], None],
        on_open_downloads: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_hexpand(True)
        self.set_vexpand(True)

        self._on_send_files = on_send_files
        self._on_cancel_transfer = on_cancel_transfer
        self._on_clear_finished = on_clear_finished
        self._on_open_downloads = on_open_downloads

        self._connected = False
        self._device_label: str | None = None
        self._records: list[TransferRecord] = []

        self._row_widgets: dict[str, _RowWidgets] = {}
        self._rows: dict[str, Adw.ActionRow] = {}
        self._progress_bars: dict[str, Gtk.ProgressBar] = {}
        self._cancel_buttons: dict[str, Gtk.Button] = {}
        self._open_buttons: dict[str, Gtk.Button] = {}

        # Drag-and-drop target for local files
        self._drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        self._drop_target.connect("drop", self._on_drop)
        self.add_controller(self._drop_target)

        # Toolbar header
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.set_margin_top(10)
        toolbar.set_margin_bottom(10)
        toolbar.set_margin_start(12)
        toolbar.set_margin_end(12)

        heading = Gtk.Label(label="Files")
        heading.set_use_markup(False)
        heading.add_css_class("title-4")
        heading.set_xalign(0.0)
        heading.set_hexpand(True)
        toolbar.append(heading)

        self._send_button = Gtk.Button(label="Send Files…")
        self._send_button.add_css_class("suggested-action")
        self._send_button.set_sensitive(False)
        self._send_button.connect("clicked", self._on_send_clicked)
        toolbar.append(self._send_button)

        self._open_downloads_button = Gtk.Button(label="Open Downloads")
        self._open_downloads_button.connect("clicked", lambda _b: self._on_open_downloads())
        toolbar.append(self._open_downloads_button)

        self._clear_finished_button = Gtk.Button(label="Clear Finished")
        self._clear_finished_button.set_sensitive(False)
        self._clear_finished_button.connect("clicked", lambda _b: self._on_clear_finished())
        toolbar.append(self._clear_finished_button)

        self.append(toolbar)
        self.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Content stack: empty status page vs transfer list
        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self.append(self._stack)

        self._status_page = Adw.StatusPage()
        self._stack.add_named(self._status_page, "empty")

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp(maximum_size=720)
        clamp.set_margin_top(16)
        clamp.set_margin_bottom(16)
        clamp.set_margin_start(12)
        clamp.set_margin_end(12)

        self._list_box = Gtk.ListBox()
        self._list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._list_box.add_css_class("boxed-list")
        clamp.set_child(self._list_box)
        scrolled.set_child(clamp)

        self._stack.add_named(scrolled, "list")
        self._refresh_view()

    def _on_drop(
        self,
        _target: Gtk.DropTarget,
        value: object,
        _x: float,
        _y: float,
    ) -> bool:
        if not self._connected:
            return False
        paths = _extract_local_paths(value)
        if not paths:
            return False
        self._on_send_files(paths)
        return True

    def _on_send_clicked(self, _button: Gtk.Button) -> None:
        if not self._connected:
            return
        dialog = Gtk.FileDialog(title="Send Files to Phone")
        root = self.get_root()
        parent = root if isinstance(root, Gtk.Window) else None
        dialog.open_multiple(parent, None, self._on_files_selected)

    def _on_files_selected(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            file_list = dialog.open_multiple_finish(result)
        except GLib.Error:
            return
        if not self._connected or file_list is None:
            return
        paths: list[Path] = []
        for idx in range(file_list.get_n_items()):
            gio_file = file_list.get_item(idx)
            if gio_file is None:
                continue
            raw_path = gio_file.get_path()
            if raw_path:
                paths.append(Path(raw_path))
        if paths and self._connected:
            self._on_send_files(paths)

    def _clear_rows(self) -> None:
        child = self._list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._list_box.remove(child)
            child = nxt
        self._row_widgets.clear()
        self._rows.clear()
        self._progress_bars.clear()
        self._cancel_buttons.clear()
        self._open_buttons.clear()

    def _update_row(self, widgets: _RowWidgets, record: TransferRecord) -> None:
        widgets.row.set_title(record.filename)
        widgets.row.set_subtitle(_build_subtitle(record))

        icon_name = (
            "document-send-symbolic"
            if record.direction == "desktop_to_phone"
            else "document-save-symbolic"
        )
        widgets.icon.set_from_icon_name(icon_name)

        if widgets.layout_kind == "active":
            if widgets.progress_bar is not None:
                if record.state == "transferring" and record.size_bytes > 0:
                    fraction = min(1.0, max(0.0, record.bytes_transferred / record.size_bytes))
                else:
                    fraction = 0.0
                widgets.progress_bar.set_fraction(fraction)
            return

        if widgets.status_label is not None:
            widgets.status_label.set_text(
                _STATUS_LABELS.get(record.state, record.state.capitalize())
            )
            for css_class in ("success", "error", "dim-label"):
                widgets.status_label.remove_css_class(css_class)
            if record.state == "completed":
                widgets.status_label.add_css_class("success")
            elif record.state == "failed":
                widgets.status_label.add_css_class("error")
            else:
                widgets.status_label.add_css_class("dim-label")

    def _build_row(self, record: TransferRecord) -> Adw.ActionRow:
        row = Adw.ActionRow(use_markup=False)
        icon = Gtk.Image()
        icon.set_valign(Gtk.Align.CENTER)
        row.add_prefix(icon)

        kind = _layout_kind(record)
        widgets = _RowWidgets(row=row, icon=icon, layout_kind=kind)

        if kind == "active":
            bar = Gtk.ProgressBar()
            bar.set_valign(Gtk.Align.CENTER)
            bar.set_size_request(120, -1)
            row.add_suffix(bar)
            widgets.progress_bar = bar
            self._progress_bars[record.transfer_id] = bar

            cancel_btn = Gtk.Button(label="Cancel")
            cancel_btn.add_css_class("flat")
            cancel_btn.set_valign(Gtk.Align.CENTER)
            cancel_btn.connect(
                "clicked",
                lambda _b, tid=record.transfer_id: self._on_cancel_transfer(tid),
            )
            row.add_suffix(cancel_btn)
            widgets.cancel_button = cancel_btn
            self._cancel_buttons[record.transfer_id] = cancel_btn
        else:
            status_lbl = Gtk.Label()
            status_lbl.set_use_markup(False)
            status_lbl.add_css_class("caption")
            status_lbl.set_valign(Gtk.Align.CENTER)
            row.add_suffix(status_lbl)
            widgets.status_label = status_lbl

            if kind == "terminal_open":
                open_btn = Gtk.Button(label="Open")
                open_btn.add_css_class("flat")
                open_btn.set_valign(Gtk.Align.CENTER)
                open_btn.connect("clicked", lambda _b: self._on_open_downloads())
                row.add_suffix(open_btn)
                widgets.open_button = open_btn
                self._open_buttons[record.transfer_id] = open_btn

        self._update_row(widgets, record)
        self._row_widgets[record.transfer_id] = widgets
        self._rows[record.transfer_id] = row
        return row

    def _refresh_view(self) -> None:
        self._send_button.set_sensitive(self._connected)
        self._drop_target.set_propagation_phase(
            Gtk.PropagationPhase.BUBBLE if self._connected else Gtk.PropagationPhase.NONE
        )
        has_finished = any(record.state in TERMINAL_STATES for record in self._records)
        self._clear_finished_button.set_sensitive(has_finished)

        if not self._records:
            self._stack.set_visible_child_name("empty")
            if not self._connected:
                self._status_page.set_icon_name("network-offline-symbolic")
                self._status_page.set_title("Phone Disconnected")
                self._status_page.set_description(
                    "Connect your phone to send and receive files."
                )
            else:
                device_name = self._device_label or "your phone"
                self._status_page.set_icon_name("folder-documents-symbolic")
                self._status_page.set_title("No File Transfers")
                self._status_page.set_description(
                    f"Use Send Files or drop files here to share with {device_name}."
                )
            return

        self._stack.set_visible_child_name("list")

    def set_connection_status(self, connected: bool, device_label: str | None = None) -> None:
        """Update phone connection state and refresh toolbar sensitivity and empty state."""
        self._connected = bool(connected)
        self._device_label = device_label
        self._refresh_view()

    def set_transfers(self, records: list[TransferRecord]) -> None:
        """Update displayed transfer rows in-place when order and layout match, else rebuild."""
        new_records = list(records)
        can_update_in_place = len(new_records) == len(self._records) and all(
            new_rec.transfer_id == old_rec.transfer_id
            and (widgets := self._row_widgets.get(new_rec.transfer_id)) is not None
            and _layout_kind(new_rec) == widgets.layout_kind
            for new_rec, old_rec in zip(new_records, self._records)
        )
        if can_update_in_place:
            self._records = new_records
            for record in self._records:
                self._update_row(self._row_widgets[record.transfer_id], record)
            self._refresh_view()
            return

        self._records = new_records
        self._clear_rows()
        for record in self._records:
            self._list_box.append(self._build_row(record))
        self._refresh_view()
