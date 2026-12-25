"""GTK4 / Libadwaita CallsView widget for active call banner, call log, contacts, and dialpad/DTMF."""

from __future__ import annotations

import time
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk, Pango

from phonelink.calls.bluetooth_hfp import HfpAudioStatus
from phonelink.state.models import (
    CALL_DTMF_DIGITS,
    CALL_NUMBER_MAX_CHARS,
    CONTACTS_SEARCH_QUERY_MAX_CHARS,
    CallLogEntry,
    CallState,
    ContactEntry,
    SmsSimInfo,
)
from phonelink.ui.helpers import format_timestamp_ms
from phonelink.ui.messages_view import format_sms_sim_label

DTMF_HINT_SUPPORTED = "Keypad sends in-call DTMF via Bluetooth HFP"
DTMF_HINT_UNAVAILABLE = "In-call keypad tones require Bluetooth HFP audio"
DIALPAD_HINT_IDLE = "Enter a number to call"

_KEYPAD_ROWS: tuple[tuple[str, str, str], ...] = (
    ("1", "2", "3"),
    ("4", "5", "6"),
    ("7", "8", "9"),
    ("*", "0", "#"),
)

_CALL_LOG_TYPE_LABELS: dict[str, str] = {
    "incoming": "Incoming",
    "outgoing": "Outgoing",
    "missed": "Missed",
    "rejected": "Rejected",
    "blocked": "Blocked",
    "voicemail": "Voicemail",
    "unknown": "Unknown",
}

_CALL_LOG_TYPE_ICONS: dict[str, str] = {
    "incoming": "call-incoming-symbolic",
    "outgoing": "call-outgoing-symbolic",
    "missed": "call-missed-symbolic",
    "rejected": "call-stop-symbolic",
    "blocked": "action-unavailable-symbolic",
    "voicemail": "mail-unread-symbolic",
    "unknown": "call-start-symbolic",
}


def format_call_display_name(call: CallState) -> str:
    """Format a safe plain-text caller title with honest blank-state fallbacks."""
    name = call.display_name.strip()
    if name:
        return name
    number = call.number.strip()
    if number:
        return number
    if call.state == "active":
        return "Ongoing Call"
    if call.state == "dialing":
        return "Dialing…"
    return "Unknown Caller"


def format_call_duration(seconds: int) -> str:
    """Format a call duration in seconds as `MM:SS` or `H:MM:SS`."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_call_elapsed_label(call: CallState, now_ms: int | None = None) -> str:
    """Format call phase and live duration text for banners."""
    if call.state == "ringing":
        return "Incoming call"
    if call.state == "dialing":
        return "Calling…"
    if call.state == "active":
        parts = ["Active"]
        if call.started_at_ms > 0:
            ref_ms = int(time.time() * 1000) if now_ms is None else now_ms
            elapsed_sec = max(0, (ref_ms - call.started_at_ms) // 1000)
            parts.append(format_call_duration(elapsed_sec))
        if call.muted:
            parts.append("Muted")
        return " · ".join(parts)
    return ""


def format_call_log_type_label(call_type: str) -> str:
    """Return a human-readable label for a call log entry type."""
    return _CALL_LOG_TYPE_LABELS.get(call_type, "Unknown")


def call_log_type_icon_name(call_type: str) -> str:
    """Return a symbolic icon name for a call log entry type."""
    return _CALL_LOG_TYPE_ICONS.get(call_type, "call-start-symbolic")


def format_call_log_subtitle(entry: CallLogEntry, now_ms: int | None = None) -> str:
    """Format a plain-text subtitle summarizing call type, number, duration, and age."""
    parts = [format_call_log_type_label(entry.call_type)]
    name = entry.display_name.strip()
    number = entry.number.strip()
    if name and number and name != number:
        parts.append(number)
    if entry.duration_sec > 0:
        parts.append(format_call_duration(entry.duration_sec))
    parts.append(format_timestamp_ms(entry.timestamp_ms, now_ms=now_ms))
    return " · ".join(parts)


def format_bt_audio_detail(status: HfpAudioStatus) -> str:
    """Format Bluetooth HFP routing status with device name when connected."""
    device_name = status.device_name.strip()
    if device_name and (status.hfp_available or status.bt_connected):
        return f"{status.status_label} ({device_name})"
    return status.status_label


class CallsView(Gtk.Box):
    """Master-detail Phone Calls workspace with call banner, recent calls, contacts, and dialpad/DTMF."""

    def __init__(
        self,
        *,
        on_refresh: Callable[[], None] | None = None,
        on_load_more_call_log: Callable[[], None] | None = None,
        on_call_action: Callable[[str, str, str, int], None] | None = None,
        on_send_dtmf: Callable[[str], None] | None = None,
        on_search_contacts: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_hexpand(True)
        self.set_vexpand(True)

        self._on_refresh = on_refresh or (lambda: None)
        self._on_load_more_call_log = on_load_more_call_log or (lambda: None)
        self._on_call_action = on_call_action or (lambda _a, _n, _d, _s: None)
        self._on_send_dtmf = on_send_dtmf or (lambda _digit: None)
        self._on_search_contacts = on_search_contacts or (lambda _query: None)

        self._updating = False
        self._connected = False
        self._device_label: str | None = None
        self._call_state = CallState.idle()
        self._bt_hfp_status = HfpAudioStatus()
        self._call_log_entries: list[CallLogEntry] = []
        self._permission_granted = False
        self._has_more = False
        self._sims: list[SmsSimInfo] = []
        self._contacts: list[ContactEntry] = []
        self._contacts_permission_granted = True
        self._call_log_rows: dict[str, Adw.ActionRow] = {}
        self._call_log_buttons: dict[str, Gtk.Button] = {}
        self._keypad_buttons: dict[str, Gtk.Button] = {}
        self._duration_timer_id: int | None = None

        self.connect("unrealize", lambda _w: self.stop_timers())

        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self.append(self._stack)

        # Disconnected page
        self._disconnected_page = Adw.StatusPage()
        self._disconnected_page.set_icon_name("network-offline-symbolic")
        self._disconnected_page.set_title("Phone Disconnected")
        self._disconnected_page.set_description(
            "Connect your phone to make calls and view call history."
        )
        self._stack.add_named(self._disconnected_page, "disconnected")

        # Main calls page
        calls_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        calls_root.set_hexpand(True)
        calls_root.set_vexpand(True)

        calls_root.append(self._build_call_banner())
        self._banner_separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        self._banner_separator.set_visible(False)
        calls_root.append(self._banner_separator)

        self._paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self._paned.set_hexpand(True)
        self._paned.set_vexpand(True)
        self._paned.set_position(320)
        self._paned.set_shrink_start_child(False)
        self._paned.set_shrink_end_child(False)

        self._paned.set_start_child(self._build_recent_calls_pane())
        self._paned.set_end_child(self._build_dialpad_pane())
        calls_root.append(self._paned)

        self._stack.add_named(calls_root, "calls")
        self._refresh_ui()

    def _build_call_banner(self) -> Gtk.Box:
        self._call_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._call_banner.set_margin_top(10)
        self._call_banner.set_margin_bottom(10)
        self._call_banner.set_margin_start(12)
        self._call_banner.set_margin_end(12)
        self._call_banner.set_visible(False)

        icon = Gtk.Image.new_from_icon_name("call-start-symbolic")
        icon.set_pixel_size(20)
        icon.set_valign(Gtk.Align.CENTER)
        self._call_banner.append(icon)

        info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info_col.set_hexpand(True)

        self._banner_caller_label = Gtk.Label(label="")
        self._banner_caller_label.set_use_markup(False)
        self._banner_caller_label.add_css_class("heading")
        self._banner_caller_label.set_xalign(0.0)
        self._banner_caller_label.set_ellipsize(Pango.EllipsizeMode.END)
        info_col.append(self._banner_caller_label)

        self._banner_state_label = Gtk.Label(label="")
        self._banner_state_label.set_use_markup(False)
        self._banner_state_label.add_css_class("caption")
        self._banner_state_label.add_css_class("dim-label")
        self._banner_state_label.set_xalign(0.0)
        info_col.append(self._banner_state_label)

        self._call_banner.append(info_col)

        self._banner_bt_pill = Gtk.Label(label=self._bt_hfp_status.status_label)
        self._banner_bt_pill.set_use_markup(False)
        self._banner_bt_pill.add_css_class("caption")
        self._banner_bt_pill.add_css_class("dim-label")
        self._banner_bt_pill.set_valign(Gtk.Align.CENTER)
        self._call_banner.append(self._banner_bt_pill)

        # Ringing action buttons
        self._banner_ringing_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._banner_ringing_actions.set_valign(Gtk.Align.CENTER)

        self._banner_answer_button = Gtk.Button(label="Answer")
        self._banner_answer_button.add_css_class("suggested-action")
        self._banner_answer_button.connect(
            "clicked", lambda _b: self._on_call_action("answer", "", "", -1)
        )
        self._banner_ringing_actions.append(self._banner_answer_button)

        self._banner_decline_button = Gtk.Button(label="Decline")
        self._banner_decline_button.add_css_class("destructive-action")
        self._banner_decline_button.connect(
            "clicked", lambda _b: self._on_call_action("decline", "", "", -1)
        )
        self._banner_ringing_actions.append(self._banner_decline_button)
        self._call_banner.append(self._banner_ringing_actions)

        # Active/dialing action buttons
        self._banner_active_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._banner_active_actions.set_valign(Gtk.Align.CENTER)
        self._banner_active_actions.set_visible(False)

        self._banner_mute_button = Gtk.Button(label="Mute")
        self._banner_mute_button.connect("clicked", self._on_mute_clicked)
        self._banner_active_actions.append(self._banner_mute_button)

        self._banner_hangup_button = Gtk.Button(label="Hang Up")
        self._banner_hangup_button.add_css_class("destructive-action")
        self._banner_hangup_button.connect(
            "clicked", lambda _b: self._on_call_action("hangup", "", "", -1)
        )
        self._banner_active_actions.append(self._banner_hangup_button)
        self._call_banner.append(self._banner_active_actions)

        return self._call_banner

    def _build_recent_calls_pane(self) -> Gtk.Box:
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pane.set_size_request(260, -1)
        pane.set_margin_top(8)
        pane.set_margin_bottom(8)
        pane.set_margin_start(8)
        pane.set_margin_end(6)

        # Header row: title + BT audio pill + refresh button
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        heading = Gtk.Label(label="Recent Calls")
        heading.set_use_markup(False)
        heading.add_css_class("title-4")
        heading.set_xalign(0.0)
        heading.set_hexpand(True)
        toolbar.append(heading)

        self._bt_audio_pill = Gtk.Label(label=self._bt_hfp_status.status_label)
        self._bt_audio_pill.set_use_markup(False)
        self._bt_audio_pill.add_css_class("caption")
        self._bt_audio_pill.add_css_class("dim-label")
        self._bt_audio_pill.set_valign(Gtk.Align.CENTER)
        toolbar.append(self._bt_audio_pill)

        self._refresh_button = Gtk.Button(
            icon_name="view-refresh-symbolic",
            tooltip_text="Refresh Call Log",
        )
        self._refresh_button.add_css_class("flat")
        self._refresh_button.connect("clicked", lambda _b: self._on_refresh())
        toolbar.append(self._refresh_button)
        pane.append(toolbar)

        # Contacts / number search entry (max length on delegate, NOT SearchEntry)
        self._search_entry = Gtk.SearchEntry()
        search_delegate = self._search_entry.get_delegate()
        if search_delegate is not None and hasattr(search_delegate, "set_max_length"):
            search_delegate.set_max_length(CONTACTS_SEARCH_QUERY_MAX_CHARS)
        self._search_entry.set_placeholder_text("Search contacts or number…")
        self._search_entry.connect("search-changed", self._on_search_changed)
        self._search_entry.connect("activate", self._on_search_activated)
        pane.append(self._search_entry)

        # Contact search results panel
        self._contacts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._contacts_box.set_visible(False)

        self._contacts_permission_label = Gtk.Label(
            label="Contacts access not granted — enter a phone number on the dialpad."
        )
        self._contacts_permission_label.set_use_markup(False)
        self._contacts_permission_label.set_wrap(True)
        self._contacts_permission_label.set_xalign(0.0)
        self._contacts_permission_label.add_css_class("caption")
        self._contacts_permission_label.add_css_class("dim-label")
        self._contacts_permission_label.set_visible(False)
        self._contacts_box.append(self._contacts_permission_label)

        self._contacts_list = Gtk.ListBox()
        self._contacts_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._contacts_list.add_css_class("boxed-list")
        self._contacts_box.append(self._contacts_list)
        pane.append(self._contacts_box)

        # Inner stack for call log permission / empty / list
        self._log_stack = Gtk.Stack()
        self._log_stack.set_vexpand(True)

        self._permission_page = Adw.StatusPage()
        self._permission_page.set_icon_name("dialog-warning-symbolic")
        self._permission_page.set_title("Call Log Permission Required")
        self._permission_page.set_description(
            "On Xiaomi HyperOS 3, open App info → Restricted settings → Allow restricted settings, "
            "then grant Phone and Call Log permissions in the PhoneLink Android app."
        )
        perm_refresh = Gtk.Button(label="Refresh")
        perm_refresh.add_css_class("pill")
        perm_refresh.set_halign(Gtk.Align.CENTER)
        perm_refresh.connect("clicked", lambda _b: self._on_refresh())
        self._permission_page.set_child(perm_refresh)
        self._log_stack.add_named(self._permission_page, "permission")

        self._empty_page = Adw.StatusPage()
        self._empty_page.set_icon_name("call-start-symbolic")
        self._empty_page.set_title("No Recent Calls")
        self._empty_page.set_description(
            "Recent calls from your phone will appear here."
        )
        empty_refresh = Gtk.Button(label="Refresh")
        empty_refresh.add_css_class("pill")
        empty_refresh.set_halign(Gtk.Align.CENTER)
        empty_refresh.connect("clicked", lambda _b: self._on_refresh())
        self._empty_page.set_child(empty_refresh)
        self._log_stack.add_named(self._empty_page, "empty")

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        list_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self._call_log_list = Gtk.ListBox()
        self._call_log_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._call_log_list.add_css_class("boxed-list")
        list_container.append(self._call_log_list)

        self._load_more_button = Gtk.Button(label="Load More")
        self._load_more_button.add_css_class("pill")
        self._load_more_button.set_halign(Gtk.Align.CENTER)
        self._load_more_button.set_visible(False)
        self._load_more_button.connect("clicked", lambda _b: self._on_load_more_call_log())
        list_container.append(self._load_more_button)

        scrolled.set_child(list_container)
        self._log_stack.add_named(scrolled, "list")

        pane.append(self._log_stack)
        return pane

    def _build_dialpad_pane(self) -> Gtk.Box:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_hexpand(True)
        outer.set_vexpand(True)
        outer.set_valign(Gtk.Align.CENTER)
        outer.set_halign(Gtk.Align.CENTER)
        outer.set_margin_top(16)
        outer.set_margin_bottom(16)
        outer.set_margin_start(16)
        outer.set_margin_end(16)

        # Number entry + backspace
        entry_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        entry_row.set_size_request(240, -1)

        self._dial_entry = Gtk.Entry()
        self._dial_entry.set_max_length(CALL_NUMBER_MAX_CHARS)
        self._dial_entry.set_placeholder_text("Enter phone number")
        self._dial_entry.set_hexpand(True)
        self._dial_entry.connect("activate", lambda _e: self._submit_dial())
        self._dial_entry.connect("changed", lambda _e: self._update_call_button_sensitivity())
        entry_row.append(self._dial_entry)

        self._backspace_button = Gtk.Button(
            icon_name="edit-clear-symbolic",
            tooltip_text="Backspace",
        )
        self._backspace_button.add_css_class("flat")
        self._backspace_button.connect("clicked", lambda _b: self._on_backspace_clicked())
        entry_row.append(self._backspace_button)
        outer.append(entry_row)

        # Keypad hint
        self._keypad_hint_label = Gtk.Label(label=DIALPAD_HINT_IDLE)
        self._keypad_hint_label.set_use_markup(False)
        self._keypad_hint_label.set_wrap(True)
        self._keypad_hint_label.set_max_width_chars(30)
        self._keypad_hint_label.add_css_class("caption")
        self._keypad_hint_label.add_css_class("dim-label")
        outer.append(self._keypad_hint_label)

        # 4x3 dialpad / DTMF grid
        self._keypad_grid = Gtk.Grid()
        self._keypad_grid.set_row_spacing(8)
        self._keypad_grid.set_column_spacing(8)
        self._keypad_grid.set_row_homogeneous(True)
        self._keypad_grid.set_column_homogeneous(True)
        self._keypad_grid.set_halign(Gtk.Align.CENTER)

        for row_idx, digits in enumerate(_KEYPAD_ROWS):
            for col_idx, digit in enumerate(digits):
                if digit not in CALL_DTMF_DIGITS:
                    continue
                btn = Gtk.Button(label=digit)
                btn.set_size_request(64, 44)
                btn.add_css_class("pill")
                btn.connect("clicked", self._on_keypad_digit_clicked, digit)
                self._keypad_buttons[digit] = btn
                self._keypad_grid.attach(btn, col_idx, row_idx, 1, 1)

        outer.append(self._keypad_grid)

        # Adaptive SIM selector (hidden iff <= 1 SIM)
        self._sim_dropdown = Gtk.DropDown()
        self._sim_dropdown.set_visible(False)
        self._sim_dropdown.set_halign(Gtk.Align.CENTER)
        outer.append(self._sim_dropdown)

        # Call button
        self._call_button = Gtk.Button(label="Call")
        self._call_button.add_css_class("suggested-action")
        self._call_button.add_css_class("pill")
        self._call_button.set_size_request(140, -1)
        self._call_button.set_halign(Gtk.Align.CENTER)
        self._call_button.connect("clicked", lambda _b: self._submit_dial())
        outer.append(self._call_button)

        return outer

    def _on_mute_clicked(self, _button: Gtk.Button) -> None:
        action = "unmute" if self._call_state.muted else "mute"
        self._on_call_action(action, "", "", -1)

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        if self._updating:
            return
        query = entry.get_text().strip()
        if not query:
            self._clear_contacts_rows()
            self._contacts_permission_label.set_visible(False)
            self._contacts_box.set_visible(False)
            return
        if self._connected:
            self._on_search_contacts(query)

    def _on_search_activated(self, entry: Gtk.SearchEntry) -> None:
        query = entry.get_text().strip()
        if not query:
            return
        self._dial_entry.set_text(query[:CALL_NUMBER_MAX_CHARS])
        self._dial_entry.grab_focus()

    def _on_backspace_clicked(self) -> None:
        current = self._dial_entry.get_text()
        if current:
            self._dial_entry.set_text(current[:-1])

    def _on_keypad_digit_clicked(self, _button: Gtk.Button, digit: str) -> None:
        if digit not in CALL_DTMF_DIGITS:
            return
        if self._call_state.state == "active":
            if self._bt_hfp_status.dtmf_supported:
                self._on_send_dtmf(digit)
            return
        current = self._dial_entry.get_text()
        if len(current) < CALL_NUMBER_MAX_CHARS:
            self._dial_entry.set_text(current + digit)

    def _submit_dial(self) -> None:
        if not self._connected:
            return
        number = self._dial_entry.get_text().strip()
        if not number:
            return
        self._on_call_action("dial", number, "", self._selected_sub_id())

    def _dial_number(self, number: str) -> None:
        cleaned = number.strip()
        if not cleaned or not self._connected:
            return
        self._dial_entry.set_text(cleaned[:CALL_NUMBER_MAX_CHARS])
        self._on_call_action("dial", cleaned[:CALL_NUMBER_MAX_CHARS], "", self._selected_sub_id())

    def _selected_sub_id(self) -> int:
        if not self._sims:
            return -1
        if len(self._sims) == 1:
            return self._sims[0].sub_id
        idx = self._sim_dropdown.get_selected()
        if 0 <= idx < len(self._sims):
            return self._sims[idx].sub_id
        return self._sims[0].sub_id

    def _clear_contacts_rows(self) -> None:
        child = self._contacts_list.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._contacts_list.remove(child)
            child = nxt

    def _clear_call_log_rows(self) -> None:
        child = self._call_log_list.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._call_log_list.remove(child)
            child = nxt
        self._call_log_rows.clear()
        self._call_log_buttons.clear()

    def _update_bt_pills(self) -> None:
        label = self._bt_hfp_status.status_label
        self._bt_audio_pill.set_label(label)
        self._banner_bt_pill.set_label(label)

        for pill in (self._bt_audio_pill, self._banner_bt_pill):
            pill.remove_css_class("success")
            pill.remove_css_class("accent")
            pill.remove_css_class("dim-label")
            if self._bt_hfp_status.sco_active:
                pill.add_css_class("success")
            elif self._bt_hfp_status.hfp_available or self._bt_hfp_status.bt_connected:
                pill.add_css_class("accent")
            else:
                pill.add_css_class("dim-label")

    def _update_keypad_mode(self) -> None:
        if self._call_state.state == "active":
            if self._bt_hfp_status.dtmf_supported:
                self._keypad_hint_label.set_label(DTMF_HINT_SUPPORTED)
                for btn in self._keypad_buttons.values():
                    btn.set_sensitive(self._connected)
            else:
                self._keypad_hint_label.set_label(DTMF_HINT_UNAVAILABLE)
                for btn in self._keypad_buttons.values():
                    btn.set_sensitive(False)
        else:
            self._keypad_hint_label.set_label(DIALPAD_HINT_IDLE)
            for btn in self._keypad_buttons.values():
                btn.set_sensitive(True)

    def _update_call_button_sensitivity(self) -> None:
        has_number = bool(self._dial_entry.get_text().strip())
        self._call_button.set_sensitive(self._connected and has_number)
        self._backspace_button.set_sensitive(has_number)

    def _update_call_banner(self) -> None:
        active_or_ringing = self._call_state.state != "idle"
        self._call_banner.set_visible(active_or_ringing)
        self._banner_separator.set_visible(active_or_ringing)
        if not active_or_ringing:
            return

        self._banner_caller_label.set_label(format_call_display_name(self._call_state))
        self._banner_state_label.set_label(format_call_elapsed_label(self._call_state))

        is_ringing = self._call_state.state == "ringing"
        self._banner_ringing_actions.set_visible(is_ringing)
        self._banner_active_actions.set_visible(not is_ringing)
        self._banner_mute_button.set_label("Unmute" if self._call_state.muted else "Mute")

    def _sync_duration_timer(self) -> None:
        should_run = (
            self._connected
            and self._call_state.state == "active"
            and self._call_state.started_at_ms > 0
        )
        if should_run:
            if self._duration_timer_id is None:
                self._duration_timer_id = GLib.timeout_add_seconds(1, self._on_duration_tick)
        else:
            self.stop_timers()

    def _on_duration_tick(self) -> bool:
        if (
            not self._connected
            or self._call_state.state != "active"
            or self._call_state.started_at_ms <= 0
        ):
            self._duration_timer_id = None
            return False
        self._banner_state_label.set_label(format_call_elapsed_label(self._call_state))
        return True

    def _refresh_ui(self) -> None:
        self._refresh_button.set_sensitive(self._connected)
        self._search_entry.set_sensitive(self._connected)
        self._update_bt_pills()
        self._update_call_banner()
        self._update_keypad_mode()
        self._update_call_button_sensitivity()
        for entry in self._call_log_entries:
            btn = self._call_log_buttons.get(entry.entry_id)
            if btn is not None:
                btn.set_sensitive(self._connected and bool(entry.number.strip()))

        if not self._connected:
            self._load_more_button.set_visible(False)
            self._stack.set_visible_child_name("disconnected")
            self._sync_duration_timer()
            return

        self._stack.set_visible_child_name("calls")
        if not self._permission_granted:
            self._load_more_button.set_visible(False)
            self._log_stack.set_visible_child_name("permission")
        elif not self._call_log_entries:
            self._load_more_button.set_visible(False)
            self._log_stack.set_visible_child_name("empty")
        else:
            self._load_more_button.set_visible(self._has_more)
            self._log_stack.set_visible_child_name("list")

        self._sync_duration_timer()

    def set_connection_status(self, connected: bool, device_label: str | None = None) -> None:
        """Update connection state and reset transient contact search UI when disconnected."""
        self._connected = bool(connected)
        self._device_label = device_label
        if not self._connected:
            self._clear_contacts_rows()
            self._contacts_permission_label.set_visible(False)
            self._contacts_box.set_visible(False)
        self._refresh_ui()

    def set_call_state(self, call_state: CallState) -> None:
        """Apply live phone call state, updating banner, DTMF keypad gating, and timer."""
        self._call_state = call_state
        self._update_call_banner()
        self._update_keypad_mode()
        self._sync_duration_timer()

    def set_bt_hfp_status(self, status: HfpAudioStatus) -> None:
        """Apply current Bluetooth HFP audio routing and DTMF capability snapshot."""
        self._bt_hfp_status = status
        self._update_bt_pills()
        self._update_keypad_mode()

    def set_call_log(
        self,
        entries: list[CallLogEntry],
        *,
        permission_granted: bool,
        has_more: bool,
    ) -> None:
        """Populate recent call log rows, permission guidance, and Load More button."""
        self._permission_granted = bool(permission_granted)
        self._has_more = bool(has_more)
        self._call_log_entries = list(entries)

        self._clear_call_log_rows()
        for entry in self._call_log_entries:
            row = Adw.ActionRow(use_markup=False)
            row.set_title(entry.display_name.strip() or entry.number.strip() or "Unknown")
            row.set_subtitle(format_call_log_subtitle(entry))

            icon = Gtk.Image.new_from_icon_name(call_log_type_icon_name(entry.call_type))
            icon.set_pixel_size(16)
            row.add_prefix(icon)

            call_btn = Gtk.Button(
                icon_name="call-start-symbolic",
                tooltip_text="Call back",
            )
            call_btn.add_css_class("flat")
            call_btn.set_valign(Gtk.Align.CENTER)
            call_btn.set_sensitive(self._connected and bool(entry.number.strip()))
            call_btn.connect(
                "clicked",
                lambda _b, num=entry.number: self._dial_number(num),
            )
            row.add_suffix(call_btn)
            if entry.number.strip():
                row.set_activatable_widget(call_btn)

            self._call_log_rows[entry.entry_id] = row
            self._call_log_buttons[entry.entry_id] = call_btn
            self._call_log_list.append(row)

        self._refresh_ui()

    def set_sims(self, sims: list[SmsSimInfo]) -> None:
        """Update available SIM subscriptions; dropdown stays hidden when `len(sims) <= 1`."""
        prev_sub_id = self._selected_sub_id() if self._sims else -1
        self._sims = list(sims)
        if len(self._sims) <= 1:
            self._sim_dropdown.set_visible(False)
            self._sim_dropdown.set_model(Gtk.StringList.new([]))
            return

        labels = [format_sms_sim_label(sim) for sim in self._sims]
        self._sim_dropdown.set_model(Gtk.StringList.new(labels))
        selected_idx = 0
        matched_prev = False
        if prev_sub_id >= 0:
            for idx, sim in enumerate(self._sims):
                if sim.sub_id == prev_sub_id:
                    selected_idx = idx
                    matched_prev = True
                    break
        if not matched_prev:
            for idx, sim in enumerate(self._sims):
                if sim.is_default:
                    selected_idx = idx
                    break
        self._sim_dropdown.set_selected(selected_idx)
        self._sim_dropdown.set_visible(True)

    def set_contacts(
        self,
        contacts: list[ContactEntry],
        *,
        permission_granted: bool,
    ) -> None:
        """Display plain-text contact search results with Call buttons or a permission hint."""
        self._contacts = list(contacts)
        self._contacts_permission_granted = bool(permission_granted)
        self._clear_contacts_rows()

        show_area = self._connected and bool(self._search_entry.get_text().strip())
        if not show_area:
            self._contacts_permission_label.set_visible(False)
            self._contacts_box.set_visible(False)
            return

        if not self._contacts_permission_granted:
            self._contacts_permission_label.set_visible(True)
            self._contacts_box.set_visible(True)
            return

        self._contacts_permission_label.set_visible(False)
        for contact in self._contacts:
            row = Adw.ActionRow(use_markup=False)
            row.set_title(contact.display_name or contact.phone_number)
            subtitle_parts = [p for p in (contact.phone_number, contact.phone_label) if p]
            row.set_subtitle(" · ".join(subtitle_parts))

            call_btn = Gtk.Button(label="Call")
            call_btn.add_css_class("flat")
            call_btn.set_valign(Gtk.Align.CENTER)
            call_btn.set_sensitive(self._connected and bool(contact.phone_number.strip()))
            call_btn.connect(
                "clicked",
                lambda _b, c=contact: self._dial_number(c.phone_number),
            )
            row.add_suffix(call_btn)
            row.set_activatable_widget(call_btn)
            self._contacts_list.append(row)

        self._contacts_box.set_visible(bool(self._contacts))

    def stop_timers(self) -> None:
        """Cancel any active GLib call duration timer."""
        if self._duration_timer_id is not None:
            GLib.source_remove(self._duration_timer_id)
            self._duration_timer_id = None
