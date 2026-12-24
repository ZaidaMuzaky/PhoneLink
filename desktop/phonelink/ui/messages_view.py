"""GTK4 / Libadwaita MessagesView widget for SMS/MMS threads, contacts search, and composing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, Pango

from phonelink.state.models import (
    CONTACTS_SEARCH_QUERY_MAX_CHARS,
    MMS_PLACEHOLDER_TEXT,
    SMS_SEND_BODY_MAX_CHARS,
    ContactEntry,
    SmsMessage,
    SmsSimInfo,
    SmsThread,
)
from phonelink.ui.helpers import format_timestamp_ms

GROUP_MMS_READONLY_TEXT = "Group MMS is read-only — reply on phone"


def _normalize_sms_address(address: str) -> str:
    """Normalize an SMS address for synthetic `new:<address>` thread keys."""
    stripped = address.strip()
    if not stripped:
        return ""
    cleaned = "".join(ch for ch in stripped if ch not in " \t-().")
    return cleaned or stripped


def format_sms_sim_label(sim: SmsSimInfo) -> str:
    """Format a human-readable SIM label for the composer dropdown."""
    name = sim.display_name.strip()
    if name:
        return name
    if sim.slot_index >= 0:
        return f"SIM {sim.slot_index + 1}"
    return "Default SIM"


def format_sms_status_label(msg: SmsMessage) -> str:
    """Format outgoing SMS delivery/error status text, or empty string for incoming."""
    if msg.direction != "outgoing":
        return ""
    if msg.status == "sending":
        return "Sending…"
    if msg.status == "sent":
        return "Sent"
    if msg.status == "delivered":
        return "Delivered"
    if msg.status == "failed":
        return f"Failed: {msg.error}" if msg.error else "Failed"
    return msg.status.capitalize()


def sms_thread_display_snippet(thread: SmsThread) -> str:
    """Return plain-text thread snippet with MMS placeholder fallback."""
    if thread.snippet:
        return thread.snippet
    if thread.is_mms:
        return MMS_PLACEHOLDER_TEXT
    return ""


def sms_message_display_body(msg: SmsMessage) -> str:
    """Return plain-text message body with MMS placeholder fallback."""
    if msg.body:
        return msg.body
    if msg.is_mms:
        return MMS_PLACEHOLDER_TEXT
    return ""


@dataclass
class _ThreadRowWidgets:
    row: Gtk.ListBoxRow
    thread: SmsThread
    unread_dot: Gtk.Label
    name_label: Gtk.Label
    time_label: Gtk.Label
    mms_badge: Gtk.Label
    group_badge: Gtk.Label
    snippet_label: Gtk.Label


@dataclass
class _MessageBubbleWidgets:
    message: SmsMessage
    container: Gtk.Box
    body_label: Gtk.Label
    mms_badge: Gtk.Label
    meta_label: Gtk.Label


class MessagesView(Gtk.Box):
    """Master-detail SMS/MMS browser and composer with contact search and adaptive SIM selector."""

    def __init__(
        self,
        *,
        on_refresh: Callable[[], None] | None = None,
        on_load_more_threads: Callable[[], None] | None = None,
        on_select_thread: Callable[[str], None] | None = None,
        on_load_more_messages: Callable[[str], None] | None = None,
        on_send_sms: Callable[[str, str, int], None] | None = None,
        on_search_contacts: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_hexpand(True)
        self.set_vexpand(True)

        self._on_refresh = on_refresh or (lambda: None)
        self._on_load_more_threads = on_load_more_threads or (lambda: None)
        self._on_select_thread = on_select_thread or (lambda _tid: None)
        self._on_load_more_messages = on_load_more_messages or (lambda _tid: None)
        self._on_send_sms = on_send_sms or (lambda _addr, _body, _sub: None)
        self._on_search_contacts = on_search_contacts or (lambda _q: None)

        self._updating = False
        self._connected = False
        self._device_label: str | None = None
        self._permission_granted = False
        self._threads_has_more = False
        self._messages_has_more = False
        self._composing_new = False

        self._sims: list[SmsSimInfo] = []
        self._threads: list[SmsThread] = []
        self._threads_by_id: dict[str, SmsThread] = {}
        self._thread_row_widgets: dict[str, _ThreadRowWidgets] = {}
        self._row_to_thread_id: dict[int, str] = {}
        self._message_bubbles: list[_MessageBubbleWidgets] = []
        self._contacts: list[ContactEntry] = []
        self._contacts_permission_granted = True

        self._active_thread_id: str | None = None
        self._active_address: str = ""
        self._active_display_name: str = ""
        self._active_is_group: bool = False
        self._drafts: dict[str, str] = {}

        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self.append(self._stack)

        # Disconnected state
        self._disconnected_page = Adw.StatusPage()
        self._disconnected_page.set_icon_name("network-offline-symbolic")
        self._disconnected_page.set_title("Phone Disconnected")
        self._disconnected_page.set_description(
            "Connect your phone to view and send text messages."
        )
        self._stack.add_named(self._disconnected_page, "disconnected")

        # Permission state (explicitly mentions HyperOS 3 Restricted Settings + Send SMS)
        self._permission_page = Adw.StatusPage()
        self._permission_page.set_icon_name("dialog-warning-symbolic")
        self._permission_page.set_title("SMS Permission Required")
        self._permission_page.set_description(
            "On Xiaomi HyperOS 3, open App info → Restricted settings → Allow restricted settings, "
            "then grant SMS and Send SMS permissions in the PhoneLink Android app."
        )
        perm_refresh = Gtk.Button(label="Refresh")
        perm_refresh.add_css_class("pill")
        perm_refresh.set_halign(Gtk.Align.CENTER)
        perm_refresh.connect("clicked", lambda _b: self._on_refresh())
        self._permission_page.set_child(perm_refresh)
        self._stack.add_named(self._permission_page, "permission")

        # Empty state
        self._empty_page = Adw.StatusPage()
        self._empty_page.set_icon_name("mail-unread-symbolic")
        self._empty_page.set_title("No Messages")
        self._empty_page.set_description(
            "Start a new conversation or refresh to load SMS threads."
        )
        empty_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        empty_actions.set_halign(Gtk.Align.CENTER)
        empty_new_btn = Gtk.Button(label="New Message")
        empty_new_btn.add_css_class("suggested-action")
        empty_new_btn.add_css_class("pill")
        empty_new_btn.connect("clicked", lambda _b: self._begin_new_message_compose())
        empty_actions.append(empty_new_btn)

        empty_refresh_btn = Gtk.Button(label="Refresh")
        empty_refresh_btn.add_css_class("pill")
        empty_refresh_btn.connect("clicked", lambda _b: self._on_refresh())
        empty_actions.append(empty_refresh_btn)

        self._empty_page.set_child(empty_actions)
        self._stack.add_named(self._empty_page, "empty")

        # Master-detail messages workspace
        self._paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self._paned.set_hexpand(True)
        self._paned.set_vexpand(True)
        self._paned.set_position(280)
        self._paned.set_shrink_start_child(False)
        self._paned.set_shrink_end_child(False)

        self._paned.set_start_child(self._build_threads_pane())
        self._paned.set_end_child(self._build_conversation_pane())
        self._stack.add_named(self._paned, "messages")

        self._refresh_state()

    @property
    def active_thread_id(self) -> str | None:
        """Return the currently selected thread ID (or synthetic `new:<addr>` ID)."""
        return self._active_thread_id

    def _build_threads_pane(self) -> Gtk.Box:
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pane.set_size_request(240, -1)
        pane.set_margin_top(8)
        pane.set_margin_bottom(8)
        pane.set_margin_start(8)
        pane.set_margin_end(6)

        # Toolbar
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        heading = Gtk.Label(label="Messages")
        heading.set_use_markup(False)
        heading.add_css_class("title-4")
        heading.set_xalign(0.0)
        heading.set_hexpand(True)
        toolbar.append(heading)

        self._new_message_button = Gtk.Button(
            label="New Message",
            tooltip_text="Start a new SMS conversation",
        )
        self._new_message_button.add_css_class("flat")
        self._new_message_button.connect("clicked", lambda _b: self._begin_new_message_compose())
        toolbar.append(self._new_message_button)

        self._refresh_button = Gtk.Button(
            icon_name="view-refresh-symbolic",
            tooltip_text="Refresh Messages",
        )
        self._refresh_button.add_css_class("flat")
        self._refresh_button.connect("clicked", lambda _b: self._on_refresh())
        toolbar.append(self._refresh_button)
        pane.append(toolbar)

        # Contact search entry
        self._search_entry = Gtk.SearchEntry()
        search_delegate = self._search_entry.get_delegate()
        if search_delegate is not None and hasattr(search_delegate, "set_max_length"):
            search_delegate.set_max_length(CONTACTS_SEARCH_QUERY_MAX_CHARS)
        self._search_entry.set_placeholder_text("Search contacts or enter number…")
        self._search_entry.connect("search-changed", self._on_search_changed)
        self._search_entry.connect("activate", self._on_search_activated)
        pane.append(self._search_entry)

        # Contact search results panel
        self._contacts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._contacts_box.set_visible(False)

        self._contacts_permission_label = Gtk.Label(
            label="Contacts access not granted — enter a phone number directly."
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

        # Thread list
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        list_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self._threads_list = Gtk.ListBox()
        self._threads_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._threads_list.add_css_class("navigation-sidebar")
        self._threads_list.connect("row-selected", self._on_thread_row_selected)
        list_container.append(self._threads_list)

        self._load_more_threads_button = Gtk.Button(label="Load More")
        self._load_more_threads_button.add_css_class("pill")
        self._load_more_threads_button.set_halign(Gtk.Align.CENTER)
        self._load_more_threads_button.set_visible(False)
        self._load_more_threads_button.connect(
            "clicked", lambda _b: self._on_load_more_threads()
        )
        list_container.append(self._load_more_threads_button)

        scrolled.set_child(list_container)
        pane.append(scrolled)

        return pane

    def _build_conversation_pane(self) -> Gtk.Box:
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        pane.set_hexpand(True)
        pane.set_vexpand(True)

        # Header
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        header.set_margin_top(10)
        header.set_margin_bottom(8)
        header.set_margin_start(12)
        header.set_margin_end(12)

        self._header_title_label = Gtk.Label(label="Select a conversation")
        self._header_title_label.set_use_markup(False)
        self._header_title_label.add_css_class("title-4")
        self._header_title_label.set_xalign(0.0)
        self._header_title_label.set_ellipsize(Pango.EllipsizeMode.END)
        header.append(self._header_title_label)

        self._header_subtitle_label = Gtk.Label(label="")
        self._header_subtitle_label.set_use_markup(False)
        self._header_subtitle_label.add_css_class("caption")
        self._header_subtitle_label.add_css_class("dim-label")
        self._header_subtitle_label.set_xalign(0.0)
        self._header_subtitle_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._header_subtitle_label.set_visible(False)
        header.append(self._header_subtitle_label)

        pane.append(header)
        pane.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Messages scroll area
        self._messages_scrolled = Gtk.ScrolledWindow()
        self._messages_scrolled.set_hexpand(True)
        self._messages_scrolled.set_vexpand(True)
        self._messages_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        messages_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        messages_inner.set_margin_top(10)
        messages_inner.set_margin_bottom(10)
        messages_inner.set_margin_start(12)
        messages_inner.set_margin_end(12)

        self._load_more_messages_button = Gtk.Button(label="Load More")
        self._load_more_messages_button.add_css_class("pill")
        self._load_more_messages_button.set_halign(Gtk.Align.CENTER)
        self._load_more_messages_button.set_visible(False)
        self._load_more_messages_button.connect(
            "clicked", self._on_load_more_messages_clicked
        )
        messages_inner.append(self._load_more_messages_button)

        self._messages_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._messages_box.set_vexpand(True)
        messages_inner.append(self._messages_box)

        self._messages_scrolled.set_child(messages_inner)
        pane.append(self._messages_scrolled)

        pane.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Group MMS read-only lock banner label
        self._group_readonly_label = Gtk.Label(label=GROUP_MMS_READONLY_TEXT)
        self._group_readonly_label.set_use_markup(False)
        self._group_readonly_label.set_xalign(0.0)
        self._group_readonly_label.set_wrap(True)
        self._group_readonly_label.set_margin_top(6)
        self._group_readonly_label.set_margin_start(12)
        self._group_readonly_label.set_margin_end(12)
        self._group_readonly_label.add_css_class("caption")
        self._group_readonly_label.add_css_class("dim-label")
        self._group_readonly_label.set_visible(False)
        pane.append(self._group_readonly_label)

        # Composer bar
        composer_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        composer_box.set_margin_top(8)
        composer_box.set_margin_bottom(10)
        composer_box.set_margin_start(12)
        composer_box.set_margin_end(12)

        self._sim_dropdown = Gtk.DropDown()
        self._sim_dropdown.set_visible(False)
        self._sim_dropdown.set_valign(Gtk.Align.CENTER)
        composer_box.append(self._sim_dropdown)

        self._composer_entry = Gtk.Entry()
        self._composer_entry.set_max_length(SMS_SEND_BODY_MAX_CHARS)
        self._composer_entry.set_hexpand(True)
        self._composer_entry.set_placeholder_text("Type a message…")
        self._composer_entry.connect("activate", lambda _e: self._submit_send())
        composer_box.append(self._composer_entry)

        self._send_button = Gtk.Button(label="Send")
        self._send_button.add_css_class("suggested-action")
        self._send_button.connect("clicked", lambda _b: self._submit_send())
        composer_box.append(self._send_button)

        pane.append(composer_box)
        return pane

    def _begin_new_message_compose(self) -> None:
        self._composing_new = True
        self._refresh_state()
        self._search_entry.grab_focus()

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
        self.start_new_message(query)

    def _clear_contacts_rows(self) -> None:
        child = self._contacts_list.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._contacts_list.remove(child)
            child = nxt

    def _clear_thread_rows(self) -> None:
        child = self._threads_list.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._threads_list.remove(child)
            child = nxt
        self._thread_row_widgets.clear()
        self._row_to_thread_id.clear()

    def _clear_message_bubbles(self) -> None:
        child = self._messages_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._messages_box.remove(child)
            child = nxt
        self._message_bubbles.clear()

    def _build_thread_row(self, thread: SmsThread) -> _ThreadRowWidgets:
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        outer.set_margin_top(6)
        outer.set_margin_bottom(6)
        outer.set_margin_start(6)
        outer.set_margin_end(6)

        unread_dot = Gtk.Label(label="●")
        unread_dot.set_use_markup(False)
        unread_dot.add_css_class("accent")
        unread_dot.set_valign(Gtk.Align.CENTER)
        unread_dot.set_visible(bool(thread.unread_hint))
        outer.append(unread_dot)

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_col.set_hexpand(True)

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        name_label = Gtk.Label(label=thread.display_name or thread.address or thread.thread_id)
        name_label.set_use_markup(False)
        name_label.add_css_class("heading")
        name_label.set_xalign(0.0)
        name_label.set_hexpand(True)
        name_label.set_ellipsize(Pango.EllipsizeMode.END)
        top_row.append(name_label)

        mms_badge = Gtk.Label(label="MMS")
        mms_badge.set_use_markup(False)
        mms_badge.add_css_class("caption")
        mms_badge.add_css_class("dim-label")
        mms_badge.set_visible(bool(thread.is_mms))
        top_row.append(mms_badge)

        group_badge = Gtk.Label(label="Group")
        group_badge.set_use_markup(False)
        group_badge.add_css_class("caption")
        group_badge.add_css_class("dim-label")
        group_badge.set_visible(bool(thread.is_group))
        top_row.append(group_badge)

        time_label = Gtk.Label(label=format_timestamp_ms(thread.timestamp_ms))
        time_label.set_use_markup(False)
        time_label.add_css_class("caption")
        time_label.add_css_class("dim-label")
        top_row.append(time_label)
        text_col.append(top_row)

        snippet_label = Gtk.Label(label=sms_thread_display_snippet(thread))
        snippet_label.set_use_markup(False)
        snippet_label.add_css_class("caption")
        snippet_label.add_css_class("dim-label")
        snippet_label.set_xalign(0.0)
        snippet_label.set_ellipsize(Pango.EllipsizeMode.END)
        snippet_label.set_single_line_mode(True)
        text_col.append(snippet_label)

        outer.append(text_col)

        row = Gtk.ListBoxRow()
        row.set_child(outer)

        return _ThreadRowWidgets(
            row=row,
            thread=thread,
            unread_dot=unread_dot,
            name_label=name_label,
            time_label=time_label,
            mms_badge=mms_badge,
            group_badge=group_badge,
            snippet_label=snippet_label,
        )

    def _build_message_bubble(self, msg: SmsMessage) -> _MessageBubbleWidgets:
        is_outgoing = msg.direction == "outgoing"
        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        container.add_css_class("card")
        container.set_halign(Gtk.Align.END if is_outgoing else Gtk.Align.START)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        inner.set_margin_top(8)
        inner.set_margin_bottom(8)
        inner.set_margin_start(12)
        inner.set_margin_end(12)
        container.append(inner)

        mms_badge = Gtk.Label(label="MMS")
        mms_badge.set_use_markup(False)
        mms_badge.set_xalign(0.0)
        mms_badge.add_css_class("caption")
        mms_badge.add_css_class("dim-label")
        mms_badge.set_visible(bool(msg.is_mms))
        inner.append(mms_badge)

        body_label = Gtk.Label(label=sms_message_display_body(msg))
        body_label.set_use_markup(False)
        body_label.set_xalign(0.0)
        body_label.set_wrap(True)
        body_label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        body_label.set_selectable(True)
        if msg.is_mms:
            body_label.add_css_class("dim-label")
        inner.append(body_label)

        time_txt = format_timestamp_ms(msg.timestamp_ms)
        status_txt = format_sms_status_label(msg)
        meta_txt = f"{time_txt} · {status_txt}" if status_txt else time_txt

        meta_label = Gtk.Label(label=meta_txt)
        meta_label.set_use_markup(False)
        meta_label.set_xalign(1.0 if is_outgoing else 0.0)
        meta_label.add_css_class("caption")
        if msg.status == "failed":
            meta_label.add_css_class("error")
        else:
            meta_label.add_css_class("dim-label")
        inner.append(meta_label)

        return _MessageBubbleWidgets(
            message=msg,
            container=container,
            body_label=body_label,
            mms_badge=mms_badge,
            meta_label=meta_label,
        )

    def _selected_sub_id(self) -> int:
        if not self._sims:
            return -1
        if len(self._sims) == 1:
            return self._sims[0].sub_id
        idx = self._sim_dropdown.get_selected()
        if 0 <= idx < len(self._sims):
            return self._sims[idx].sub_id
        return self._sims[0].sub_id

    def _select_sim_by_sub_id(self, sub_id: int) -> None:
        if len(self._sims) <= 1 or sub_id < 0:
            return
        for idx, sim in enumerate(self._sims):
            if sim.sub_id == sub_id:
                self._sim_dropdown.set_selected(idx)
                return

    def _rebuild_sim_dropdown(self, sims: list[SmsSimInfo]) -> None:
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

    def _save_current_draft(self) -> None:
        if self._active_thread_id is not None:
            self._drafts[self._active_thread_id] = self._composer_entry.get_text()

    def _restore_draft(self, thread_id: str | None) -> None:
        prev_updating = self._updating
        self._updating = True
        try:
            self._composer_entry.set_text(self._drafts.get(thread_id, "") if thread_id else "")
        finally:
            self._updating = prev_updating

    def _update_header_and_composer(self) -> None:
        has_target = bool(self._active_address)
        if has_target:
            title = self._active_display_name or self._active_address
            self._header_title_label.set_label(title)
            if self._active_display_name and self._active_address and self._active_display_name != self._active_address:
                self._header_subtitle_label.set_label(self._active_address)
                self._header_subtitle_label.set_visible(True)
            else:
                self._header_subtitle_label.set_label("")
                self._header_subtitle_label.set_visible(False)
        elif self._active_thread_id is not None:
            self._header_title_label.set_label(self._active_thread_id)
            self._header_subtitle_label.set_label("")
            self._header_subtitle_label.set_visible(False)
        else:
            self._header_title_label.set_label("Select a conversation")
            self._header_subtitle_label.set_label("")
            self._header_subtitle_label.set_visible(False)

        if self._active_is_group:
            self._group_readonly_label.set_label(GROUP_MMS_READONLY_TEXT)
            self._group_readonly_label.set_visible(True)
            self._composer_entry.set_sensitive(False)
            self._send_button.set_sensitive(False)
        else:
            self._group_readonly_label.set_visible(False)
            can_send = self._connected and has_target
            self._composer_entry.set_sensitive(can_send)
            self._send_button.set_sensitive(can_send)

    def _refresh_state(self) -> None:
        self._refresh_button.set_sensitive(self._connected)
        self._new_message_button.set_sensitive(self._connected)
        self._search_entry.set_sensitive(self._connected)
        if not self._connected:
            self._load_more_threads_button.set_visible(False)
            self._load_more_messages_button.set_visible(False)
            self._stack.set_visible_child_name("disconnected")
            self._update_header_and_composer()
            return

        if not self._permission_granted:
            self._load_more_threads_button.set_visible(False)
            self._load_more_messages_button.set_visible(False)
            self._stack.set_visible_child_name("permission")
            self._update_header_and_composer()
            return

        if not self._threads and not self._composing_new and self._active_thread_id is None:
            self._load_more_threads_button.set_visible(False)
            self._load_more_messages_button.set_visible(False)
            self._stack.set_visible_child_name("empty")
            self._update_header_and_composer()
            return

        self._load_more_threads_button.set_visible(self._threads_has_more)
        self._load_more_messages_button.set_visible(self._messages_has_more)
        self._stack.set_visible_child_name("messages")
        self._update_header_and_composer()

    def _on_thread_row_selected(
        self,
        _list_box: Gtk.ListBox,
        row: Gtk.ListBoxRow | None,
    ) -> None:
        if self._updating or row is None:
            return
        thread_id = self._row_to_thread_id.get(id(row))
        if not thread_id:
            return
        self._apply_thread_selection(thread_id, emit_callback=True, focus_composer=False)

    def _apply_thread_selection(
        self,
        thread_id: str,
        *,
        emit_callback: bool,
        focus_composer: bool,
    ) -> None:
        if self._active_thread_id != thread_id:
            self._save_current_draft()
            self._active_thread_id = thread_id
            self._messages_has_more = False
            self._clear_message_bubbles()
            self._restore_draft(thread_id)

        self._composing_new = False
        thread = self._threads_by_id.get(thread_id)
        if thread is not None:
            self._active_address = thread.address
            self._active_display_name = thread.display_name
            self._active_is_group = bool(thread.is_group)
            if not thread.is_group:
                self._select_sim_by_sub_id(thread.sub_id)
            rw = self._thread_row_widgets.get(thread_id)
            if rw is not None:
                prev_updating = self._updating
                self._updating = True
                try:
                    self._threads_list.select_row(rw.row)
                finally:
                    self._updating = prev_updating
        else:
            self._active_address = ""
            self._active_display_name = ""
            self._active_is_group = False

        self._refresh_state()
        if emit_callback:
            self._on_select_thread(thread_id)
        if focus_composer and self._composer_entry.get_sensitive():
            self._composer_entry.grab_focus()

    def _on_load_more_messages_clicked(self, _button: Gtk.Button) -> None:
        if self._active_thread_id is not None:
            self._on_load_more_messages(self._active_thread_id)

    def _submit_send(self) -> None:
        if not self._connected or self._active_is_group or not self._active_address:
            return
        body = self._composer_entry.get_text().strip()
        if not body:
            return
        sub_id = self._selected_sub_id()
        self._on_send_sms(self._active_address, body, sub_id)
        prev_updating = self._updating
        self._updating = True
        try:
            self._composer_entry.set_text("")
        finally:
            self._updating = prev_updating
        if self._active_thread_id is not None:
            self._drafts.pop(self._active_thread_id, None)

    def _reset_active_conversation_and_contacts(self) -> None:
        self._active_thread_id = None
        self._active_address = ""
        self._active_display_name = ""
        self._active_is_group = False
        self._composing_new = False
        self._messages_has_more = False
        self._clear_message_bubbles()
        self._clear_contacts_rows()
        self._contacts_permission_label.set_visible(False)
        self._contacts_box.set_visible(False)

    def set_connection_status(self, connected: bool, device_label: str | None = None) -> None:
        """Update phone connection state and switch to disconnected page when offline."""
        self._connected = bool(connected)
        self._device_label = device_label
        if not self._connected:
            self._reset_active_conversation_and_contacts()
        self._refresh_state()

    def set_threads(
        self,
        threads: list[SmsThread],
        *,
        sims: list[SmsSimInfo],
        permission_granted: bool,
        has_more: bool,
    ) -> None:
        """Populate SMS/MMS threads, adaptive SIM dropdown, permission state, and Load More."""
        self._permission_granted = bool(permission_granted)
        self._threads_has_more = bool(has_more)
        self._rebuild_sim_dropdown(sims)
        if not self._permission_granted:
            self._reset_active_conversation_and_contacts()

        self._threads = list(threads)
        self._threads_by_id = {t.thread_id: t for t in self._threads}
        if self._threads:
            self._composing_new = False

        prev_updating = self._updating
        self._updating = True
        try:
            self._clear_thread_rows()
            selected_row: Gtk.ListBoxRow | None = None
            for thread in self._threads:
                rw = self._build_thread_row(thread)
                self._thread_row_widgets[thread.thread_id] = rw
                self._row_to_thread_id[id(rw.row)] = thread.thread_id
                self._threads_list.append(rw.row)
                if thread.thread_id == self._active_thread_id:
                    selected_row = rw.row
            if selected_row is not None:
                self._threads_list.select_row(selected_row)
        finally:
            self._updating = prev_updating

        if self._active_thread_id is not None and self._active_thread_id in self._threads_by_id:
            active_thread = self._threads_by_id[self._active_thread_id]
            self._active_address = active_thread.address
            self._active_display_name = active_thread.display_name
            self._active_is_group = bool(active_thread.is_group)

        self._refresh_state()

    def set_messages(
        self,
        thread_id: str,
        messages: list[SmsMessage],
        *,
        has_more: bool,
    ) -> None:
        """Display conversation message bubbles for `thread_id` if it is currently active."""
        if self._active_thread_id is not None and thread_id != self._active_thread_id:
            return
        if self._active_thread_id is None:
            self._active_thread_id = thread_id

        self._messages_has_more = bool(has_more)
        self._clear_message_bubbles()
        for msg in messages:
            bubble = self._build_message_bubble(msg)
            self._message_bubbles.append(bubble)
            self._messages_box.append(bubble.container)
        self._refresh_state()

    def set_contacts(
        self,
        contacts: list[ContactEntry],
        *,
        permission_granted: bool,
    ) -> None:
        """Display contact search results or a plain-text permission hint."""
        self._contacts = list(contacts)
        self._contacts_permission_granted = bool(permission_granted)
        self._clear_contacts_rows()

        show_contacts_area = self._connected and bool(self._search_entry.get_text().strip())
        if not show_contacts_area:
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
            pick_btn = Gtk.Button(label="Message")
            pick_btn.add_css_class("flat")
            pick_btn.set_valign(Gtk.Align.CENTER)
            pick_btn.connect(
                "clicked",
                lambda _b, c=contact: self.start_new_message(c.phone_number, c.display_name),
            )
            row.add_suffix(pick_btn)
            row.set_activatable_widget(pick_btn)
            self._contacts_list.append(row)

        self._contacts_box.set_visible(bool(self._contacts))

    def select_and_focus_thread(self, thread_id: str) -> None:
        """Select `thread_id`, emit `on_select_thread`, and focus the composer if editable."""
        self._apply_thread_selection(thread_id, emit_callback=True, focus_composer=True)

    def migrate_active_thread(self, old_thread_id: str, new_thread_id: str) -> bool:
        """Re-key the active synthetic thread to its resolved ID, preserving drafts and header state."""
        if (
            not old_thread_id
            or not new_thread_id
            or old_thread_id == new_thread_id
            or self._active_thread_id != old_thread_id
        ):
            return False

        self._active_thread_id = new_thread_id
        old_draft = self._drafts.pop(old_thread_id, None)
        if old_draft is not None and new_thread_id not in self._drafts:
            self._drafts[new_thread_id] = old_draft

        self._composing_new = False
        thread = self._threads_by_id.get(new_thread_id)
        if thread is not None:
            self._active_address = thread.address
            self._active_display_name = thread.display_name
            self._active_is_group = bool(thread.is_group)
            rw = self._thread_row_widgets.get(new_thread_id)
            if rw is not None:
                prev_updating = self._updating
                self._updating = True
                try:
                    self._threads_list.select_row(rw.row)
                finally:
                    self._updating = prev_updating
        return True

    def start_new_message(self, address: str, display_name: str = "") -> None:
        """Open the composer targeting `address` (reusing an existing 1:1 thread if present)."""
        target = address.strip()
        if not target:
            return

        self._save_current_draft()
        norm = _normalize_sms_address(target)
        for thread in self._threads:
            if not thread.is_group and _normalize_sms_address(thread.address) == norm:
                self._clear_contacts_rows()
                self._contacts_box.set_visible(False)
                prev_updating = self._updating
                self._updating = True
                try:
                    self._search_entry.set_text("")
                finally:
                    self._updating = prev_updating
                self.select_and_focus_thread(thread.thread_id)
                return

        self._composing_new = True
        self._active_thread_id = f"new:{norm}"
        self._active_address = target
        self._active_display_name = display_name.strip()
        self._active_is_group = False
        self._messages_has_more = False
        self._clear_message_bubbles()
        self._restore_draft(self._active_thread_id)

        self._clear_contacts_rows()
        self._contacts_box.set_visible(False)
        prev_updating = self._updating
        self._updating = True
        try:
            self._threads_list.unselect_all()
            self._search_entry.set_text("")
        finally:
            self._updating = prev_updating

        self._refresh_state()
        if self._composer_entry.get_sensitive():
            self._composer_entry.grab_focus()
