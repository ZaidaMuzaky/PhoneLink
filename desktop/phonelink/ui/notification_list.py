"""GTK4 / Libadwaita sidebar notification feed with inline reply and draft preservation."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, Pango

from phonelink.state.models import NotificationItem
from phonelink.ui.helpers import format_timestamp_ms, make_app_image


class NotificationList(Gtk.Box):
    """Scrollable list of live phone notifications with dismiss and inline reply controls."""

    def __init__(
        self,
        on_dismiss: Callable[[str], None],
        on_reply: Callable[[str, str], None],
        on_clear_all: Callable[[], None],
        on_open_filter: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._on_dismiss = on_dismiss
        self._on_reply = on_reply
        self._on_clear_all = on_clear_all
        self._on_open_filter = on_open_filter

        self._reply_entries: dict[str, Gtk.Entry] = {}
        self._connected = True

        self.set_vexpand(True)
        self.set_margin_top(6)
        self.set_margin_bottom(8)
        self.set_margin_start(8)
        self.set_margin_end(8)

        # Header row
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.set_margin_start(4)
        header.set_margin_end(4)

        heading = Gtk.Label(label="Notifications")
        heading.add_css_class("title-4")
        heading.set_xalign(0.0)
        heading.set_hexpand(True)
        header.append(heading)

        self._filter_button = Gtk.Button(
            icon_name="preferences-other-symbolic",
            tooltip_text="Notification Filter",
        )
        self._filter_button.add_css_class("flat")
        self._filter_button.connect("clicked", lambda _btn: self._on_open_filter())
        header.append(self._filter_button)

        self._clear_all_button = Gtk.Button(
            label="Clear All",
            tooltip_text="Clear All Notifications",
        )
        self._clear_all_button.add_css_class("flat")
        self._clear_all_button.set_sensitive(False)
        self._clear_all_button.connect("clicked", lambda _btn: self._on_clear_all())
        header.append(self._clear_all_button)

        self.append(header)

        # Stack: empty state vs notification list
        self._stack = Gtk.Stack()
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)

        self._empty_page = Adw.StatusPage(
            icon_name="preferences-system-notifications-symbolic",
            title="No Notifications",
            description="Notifications from your phone will appear here.",
        )
        self._empty_page.add_css_class("compact")
        self._stack.add_named(self._empty_page, "empty")

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._list_box.set_margin_top(4)
        self._list_box.set_margin_bottom(8)
        scrolled.set_child(self._list_box)

        self._stack.add_named(scrolled, "list")
        self._stack.set_visible_child_name("empty")
        self.append(self._stack)

    def _clear_cards(self) -> None:
        child = self._list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._list_box.remove(child)
            child = nxt

    def _submit_reply(self, key: str, entry: Gtk.Entry) -> None:
        text = entry.get_text().strip()
        if not text or not self._connected:
            return
        self._on_reply(key, text)
        entry.set_text("")

    def _build_card(
        self,
        item: NotificationItem,
        icon_bytes: bytes | None,
        draft_text: str,
        connected: bool,
    ) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("card")

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.set_margin_top(10)
        inner.set_margin_bottom(10)
        inner.set_margin_start(12)
        inner.set_margin_end(12)
        card.append(inner)

        # Top row: app icon + app name + time + dismiss button
        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        app_img = make_app_image(
            icon_bytes,
            pixel_size=20,
            fallback_icon="preferences-system-notifications-symbolic",
        )
        app_img.set_valign(Gtk.Align.CENTER)
        top_row.append(app_img)

        app_label = Gtk.Label(label=item.app_name or item.package_name)
        app_label.add_css_class("caption-heading")
        app_label.add_css_class("dim-label")
        app_label.set_xalign(0.0)
        app_label.set_ellipsize(Pango.EllipsizeMode.END)
        app_label.set_hexpand(True)
        top_row.append(app_label)

        time_label = Gtk.Label(label=format_timestamp_ms(item.post_time))
        time_label.add_css_class("caption")
        time_label.add_css_class("dim-label")
        top_row.append(time_label)

        dismiss_btn = Gtk.Button(
            icon_name="window-close-symbolic",
            tooltip_text="Dismiss Notification",
        )
        dismiss_btn.add_css_class("flat")
        dismiss_btn.add_css_class("circular")
        dismiss_btn.set_sensitive(connected and item.clearable)
        dismiss_btn.connect("clicked", lambda _btn, k=item.key: self._on_dismiss(k))
        top_row.append(dismiss_btn)

        inner.append(top_row)

        if item.title:
            title_lbl = Gtk.Label(label=item.title)
            title_lbl.add_css_class("heading")
            title_lbl.set_xalign(0.0)
            title_lbl.set_wrap(True)
            title_lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            inner.append(title_lbl)

        if item.body:
            body_lbl = Gtk.Label(label=item.body)
            body_lbl.set_xalign(0.0)
            body_lbl.set_wrap(True)
            body_lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            body_lbl.set_lines(4)
            body_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            inner.append(body_lbl)

        if item.can_reply:
            reply_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            reply_row.set_margin_top(2)

            entry = Gtk.Entry()
            entry.set_hexpand(True)
            entry.set_placeholder_text(item.reply_label or "Reply…")
            if draft_text:
                entry.set_text(draft_text)
            entry.set_sensitive(connected)
            entry.connect("activate", lambda e, k=item.key: self._submit_reply(k, e))
            reply_row.append(entry)

            send_btn = Gtk.Button(label="Send")
            send_btn.add_css_class("suggested-action")
            send_btn.set_sensitive(connected)
            send_btn.connect(
                "clicked",
                lambda _btn, k=item.key, e=entry: self._submit_reply(k, e),
            )
            reply_row.append(send_btn)

            self._reply_entries[item.key] = entry
            inner.append(reply_row)

        return card

    def set_notifications(
        self,
        items: list[NotificationItem],
        icon_lookup: Callable[[str], bytes | None],
        connected: bool = True,
    ) -> None:
        """Replace displayed notification cards while preserving in-progress reply drafts."""
        self._connected = connected
        drafts = {key: entry.get_text() for key, entry in self._reply_entries.items()}
        self._reply_entries.clear()
        self._clear_cards()

        has_clearable = any(item.clearable for item in items)
        self._clear_all_button.set_sensitive(connected and has_clearable)

        if not items:
            self._stack.set_visible_child_name("empty")
            return

        for item in items:
            icon_bytes = icon_lookup(item.package_name)
            card = self._build_card(
                item=item,
                icon_bytes=icon_bytes,
                draft_text=drafts.get(item.key, ""),
                connected=connected,
            )
            self._list_box.append(card)

        self._stack.set_visible_child_name("list")

    def focus_reply(self, key: str) -> bool:
        """Grab keyboard focus on the inline reply entry for `key` if present."""
        entry = self._reply_entries.get(key)
        if entry is None:
            return False
        entry.grab_focus()
        return True
