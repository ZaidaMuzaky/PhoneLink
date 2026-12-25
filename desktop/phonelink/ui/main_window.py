"""Main GTK4 / Libadwaita window for PhoneLink desktop with minimizable unified sidebar."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from phonelink.calls.bluetooth_hfp import HfpAudioStatus
from phonelink.state.models import (
    CallLogEntry,
    CallState,
    ContactEntry,
    DeviceStatus,
    LockState,
    MediaMetadata,
    NotificationFilterState,
    NotificationItem,
    PhotoItem,
    ScreenConfig,
    SmsMessage,
    SmsSimInfo,
    SmsThread,
)
from phonelink.state.store import ClipboardState
from phonelink.transfer.manager import TransferRecord
from phonelink.ui.calls_view import (
    CallsView,
    format_bt_audio_detail,
    format_call_display_name,
    format_call_elapsed_label,
)
from phonelink.ui.files_view import FilesView
from phonelink.ui.filter_dialog import NotificationFilterDialog
from phonelink.ui.helpers import (
    battery_icon_name,
    next_ringer_mode,
    ringer_icon_name,
    ringer_label,
    wifi_icon_name,
)
from phonelink.ui.messages_view import MessagesView
from phonelink.ui.notification_list import NotificationList
from phonelink.ui.now_playing import NowPlayingBar
from phonelink.ui.photos_view import PhotoLightboxDialog, PhotosView
from phonelink.ui.screen_view import ScreenView
from phonelink.ui.theme import create_logo_widget, install_theme

_CLIPBOARD_PREVIEW_MAX_CHARS = 120
_CLIPBOARD_IMAGE_FORMAT_LABELS: dict[str, str] = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
}

_NAV_PRIMARY_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("notifications", "Notifications", "notifications-symbolic"),
    ("screen", "Screen", "phone-symbolic"),
    ("photos", "Photos", "folder-pictures-symbolic"),
    ("messages", "Messages", "mail-unread-symbolic"),
    ("calls", "Calls", "call-start-symbolic"),
    ("files", "Files", "folder-documents-symbolic"),
)
_NAV_BOTTOM_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("device", "Device & Settings", "emblem-system-symbolic"),
)
_NAV_PAGE_TITLES: dict[str, str] = {
    name: title for name, title, _icon in (*_NAV_PRIMARY_ITEMS, *_NAV_BOTTOM_ITEMS)
}


def _format_clipboard_preview(state: ClipboardState) -> str:
    """Format a safe plain-text preview string for the Device tab clipboard row."""
    if state.content_type == "text":
        collapsed = " ".join(state.text.split())
        if not collapsed:
            preview = "(empty text)"
        elif len(collapsed) > _CLIPBOARD_PREVIEW_MAX_CHARS:
            preview = collapsed[: _CLIPBOARD_PREVIEW_MAX_CHARS - 1] + "…"
        else:
            preview = collapsed
    elif state.content_type == "image":
        fmt = _CLIPBOARD_IMAGE_FORMAT_LABELS.get(state.mime_type, "Image")
        raw_len = len(state.image_bytes) if state.image_bytes else 0
        kb = 0 if raw_len == 0 else max(1, (raw_len + 1023) // 1024)
        preview = f"Image ({fmt}, {kb} KB)"
    else:
        preview = "Unsupported item"
    if not state.applied_to_local:
        preview = f"{preview} (pending copy)"
    return preview


def _format_notification_badge(count: int) -> str:
    """Format an integer notification count as a compact badge label."""
    if count > 99:
        return "99+"
    return str(max(0, count))


class MainWindow(Adw.ApplicationWindow):
    """Primary PhoneLink window with minimizable unified sidebar (`0` top tabs) and 7 views."""

    def __init__(
        self,
        *,
        application: Adw.Application,
        on_quick_toggle: Callable[[str, str], None],
        on_media_action: Callable[[str, str], None],
        on_dismiss_notification: Callable[[str], None],
        on_reply_notification: Callable[[str, str], None],
        on_clear_all_notifications: Callable[[], None],
        on_open_filter: Callable[[], None],
        on_open_pairing: Callable[[], None],
        on_screen_start: Callable[[], None] | None = None,
        on_screen_stop: Callable[[], None] | None = None,
        on_input_event: Callable[[dict], None] | None = None,
        on_window_hidden: Callable[[], None] | None = None,
        on_send_files: Callable[[list[Path]], None] | None = None,
        on_cancel_transfer: Callable[[str], None] | None = None,
        on_clear_finished_transfers: Callable[[], None] | None = None,
        on_open_downloads: Callable[[], None] | None = None,
        on_send_clipboard: Callable[[], None] | None = None,
        on_copy_latest_clipboard: Callable[[], None] | None = None,
        on_toggle_auto_clipboard_sync: Callable[[bool], None] | None = None,
        on_window_focused: Callable[[], None] | None = None,
        on_tab_changed: Callable[[str], None] | None = None,
        on_photos_refresh: Callable[[], None] | None = None,
        on_photos_load_more: Callable[[], None] | None = None,
        on_request_photo_thumbnails: Callable[[list[str]], None] | None = None,
        on_prefetch_photo: Callable[[str], None] | None = None,
        on_open_photo: Callable[[PhotoItem], None] | None = None,
        on_copy_photo: Callable[[PhotoItem], None] | None = None,
        on_save_photo: Callable[[PhotoItem], None] | None = None,
        on_drag_unready_photo: Callable[[PhotoItem], None] | None = None,
        cached_photo_path_lookup: Callable[[str], Path | None] | None = None,
        on_sms_refresh: Callable[[], None] | None = None,
        on_sms_load_more_threads: Callable[[], None] | None = None,
        on_sms_select_thread: Callable[[str], None] | None = None,
        on_sms_load_more_messages: Callable[[str], None] | None = None,
        on_send_sms: Callable[[str, str, int], None] | None = None,
        on_search_contacts: Callable[[str], None] | None = None,
        on_calls_refresh: Callable[[], None] | None = None,
        on_load_more_call_log: Callable[[], None] | None = None,
        on_call_action: Callable[[str, str, str, int], None] | None = None,
        on_send_dtmf: Callable[[str], None] | None = None,
        on_search_calls_contacts: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(application=application)
        install_theme()

        self._on_quick_toggle = on_quick_toggle
        self._on_open_pairing = on_open_pairing
        self._on_screen_start = on_screen_start or (lambda: None)
        self._on_screen_stop = on_screen_stop or (lambda: None)
        self._on_input_event = on_input_event or (lambda _msg: None)
        self._on_window_hidden = on_window_hidden
        self._on_send_files = on_send_files or (lambda _paths: None)
        self._on_cancel_transfer = on_cancel_transfer or (lambda _tid: None)
        self._on_clear_finished_transfers = on_clear_finished_transfers or (lambda: None)
        self._on_open_downloads = on_open_downloads or (lambda: None)
        self._on_send_clipboard = on_send_clipboard or (lambda: None)
        self._on_copy_latest_clipboard = on_copy_latest_clipboard or (lambda: None)
        self._on_toggle_auto_clipboard_sync = on_toggle_auto_clipboard_sync or (lambda _enabled: None)
        self._on_window_focused = on_window_focused
        self._on_tab_changed = on_tab_changed
        self._on_call_action = on_call_action or (lambda _a, _n, _d, _s: None)

        self._updating = False
        self._sidebar_minimized = False
        self._connected = False
        self._has_paired_devices = False
        self._device_label: str | None = None
        self._device_status: DeviceStatus | None = None
        self._lock_state: LockState | None = None
        self._dnd_enabled = False
        self._ringer_mode = "normal"
        self._call_state = CallState.idle()
        self._bt_hfp_status = HfpAudioStatus()
        self._call_duration_timer_id: int | None = None
        self._filter_dialog: NotificationFilterDialog | None = None

        self._nav_rows: dict[str, Gtk.ListBoxRow] = {}
        self._row_id_to_name: dict[int, str] = {}
        self._rail_nav_buttons: dict[str, Gtk.Button] = {}

        self.set_title("PhoneLink")
        self.set_default_size(1040, 700)
        self.set_hide_on_close(True)
        self.connect("close-request", self._on_close_request)
        self.connect("notify::is-active", self._on_is_active_changed)
        self.connect("unrealize", lambda _w: self.stop_timers())

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        root_split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        root_split.set_hexpand(True)
        root_split.set_vexpand(True)
        self._toast_overlay.set_child(root_split)

        self._main_menu = self._build_main_menu()

        # Left minimizable sidebar stack: "expanded" (255px) <-> "rail" (64px)
        self._sidebar_stack = Gtk.Stack()
        self._sidebar_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self._sidebar_stack.set_hhomogeneous(False)
        self._sidebar_stack.set_vexpand(True)
        self._sidebar_stack.set_hexpand(False)

        expanded_sidebar = self._build_expanded_sidebar()
        rail_sidebar = self._build_rail_sidebar()
        self._sidebar_stack.add_named(expanded_sidebar, "expanded")
        self._sidebar_stack.add_named(rail_sidebar, "rail")
        self._sidebar_stack.set_visible_child_name("expanded")
        root_split.append(self._sidebar_stack)

        # Right main pane with clean header bar (0 top tabs)
        toolbar_view = Adw.ToolbarView()
        toolbar_view.set_hexpand(True)
        toolbar_view.set_vexpand(True)
        toolbar_view.add_css_class("phonelink-content")

        header = self._build_header_bar()
        toolbar_view.add_top_bar(header)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content_box.set_hexpand(True)
        content_box.set_vexpand(True)

        self._error_banner = Adw.Banner(title="", button_label="Dismiss")
        self._error_banner.set_revealed(False)
        self._error_banner.connect("button-clicked", lambda _b: self.clear_banner_error())
        content_box.append(self._error_banner)

        content_box.append(self._build_global_call_bar())
        self._global_call_separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        self._global_call_separator.set_visible(False)
        content_box.append(self._global_call_separator)

        self._view_stack = Adw.ViewStack()
        self._view_stack.set_hexpand(True)
        self._view_stack.set_vexpand(True)

        # 1. Notifications page (NowPlayingBar above NotificationList in Adw.Clamp)
        notif_scrolled = Gtk.ScrolledWindow()
        notif_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        notif_scrolled.set_hexpand(True)
        notif_scrolled.set_vexpand(True)

        notif_clamp = Adw.Clamp(maximum_size=760)
        notif_clamp.set_hexpand(True)
        notif_clamp.set_vexpand(True)
        notif_clamp.set_margin_top(8)
        notif_clamp.set_margin_bottom(12)
        notif_clamp.set_margin_start(12)
        notif_clamp.set_margin_end(12)

        notif_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        notif_box.set_hexpand(True)
        notif_box.set_vexpand(True)
        self._now_playing = NowPlayingBar(on_action=on_media_action)
        self._now_playing_bar = self._now_playing
        notif_box.append(self._now_playing)
        self._notification_list = NotificationList(
            on_dismiss=on_dismiss_notification,
            on_reply=on_reply_notification,
            on_clear_all=on_clear_all_notifications,
            on_open_filter=on_open_filter,
        )
        self._notification_list.set_vexpand(True)
        notif_box.append(self._notification_list)
        notif_clamp.set_child(notif_box)
        notif_scrolled.set_child(notif_clamp)

        notif_page = self._view_stack.add_titled(notif_scrolled, "notifications", "Notifications")
        notif_page.set_icon_name("notifications-symbolic")

        # 2. Screen tab
        self._screen_view = ScreenView(
            on_open_pairing=self._on_open_pairing,
            on_start_mirroring=self._on_screen_start,
            on_stop_mirroring=self._on_screen_stop,
            on_input_event=self._on_input_event,
        )
        self._screen_status_page = self._screen_view._status_page
        self._screen_pair_button = self._screen_view._action_button

        screen_page = self._view_stack.add_titled(self._screen_view, "screen", "Screen")
        screen_page.set_icon_name("phone-symbolic")

        # 3. Photos tab
        self._photos_view = PhotosView(
            on_refresh=on_photos_refresh,
            on_load_more=on_photos_load_more,
            on_request_thumbnails=on_request_photo_thumbnails,
            on_prefetch_photo=on_prefetch_photo,
            on_open_photo=on_open_photo,
            on_copy_photo=on_copy_photo,
            on_save_photo=on_save_photo,
            on_drag_unready=on_drag_unready_photo,
            cached_path_lookup=cached_photo_path_lookup,
        )
        photos_page = self._view_stack.add_titled(self._photos_view, "photos", "Photos")
        photos_page.set_icon_name("folder-pictures-symbolic")

        # 4. Messages tab
        self._messages_view = MessagesView(
            on_refresh=on_sms_refresh,
            on_load_more_threads=on_sms_load_more_threads,
            on_select_thread=on_sms_select_thread,
            on_load_more_messages=on_sms_load_more_messages,
            on_send_sms=on_send_sms,
            on_search_contacts=on_search_contacts,
        )
        messages_page = self._view_stack.add_titled(self._messages_view, "messages", "Messages")
        messages_page.set_icon_name("mail-unread-symbolic")

        # 5. Calls tab
        self._calls_view = CallsView(
            on_refresh=on_calls_refresh,
            on_load_more_call_log=on_load_more_call_log,
            on_call_action=self._on_call_action,
            on_send_dtmf=on_send_dtmf,
            on_search_contacts=on_search_calls_contacts,
        )
        calls_page = self._view_stack.add_titled(self._calls_view, "calls", "Calls")
        calls_page.set_icon_name("call-start-symbolic")

        # 6. Files tab
        self._files_view = FilesView(
            on_send_files=self._on_send_files,
            on_cancel_transfer=self._on_cancel_transfer,
            on_clear_finished=self._on_clear_finished_transfers,
            on_open_downloads=self._on_open_downloads,
        )
        files_page = self._view_stack.add_titled(self._files_view, "files", "Files")
        files_page.set_icon_name("folder-documents-symbolic")

        # 7. Device & Settings tab
        device_scrolled = Gtk.ScrolledWindow()
        device_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        device_prefs = self._build_device_preferences_page()
        device_scrolled.set_child(device_prefs)

        device_page = self._view_stack.add_titled(device_scrolled, "device", "Device & Settings")
        device_page.set_icon_name("emblem-system-symbolic")

        self._view_stack.connect("notify::visible-child-name", self._on_visible_tab_changed)

        content_box.append(self._view_stack)
        toolbar_view.set_content(content_box)
        root_split.append(toolbar_view)

        self._view_stack.set_visible_child_name("notifications")
        self._sync_nav_selection("notifications")
        self.set_connection_status(False, None, has_paired_devices=False)
        self.set_device_status(None)
        self.set_lock_state(None)
        self.set_clipboard_state(None, auto_sync=True)

    def _build_main_menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        nav_section = Gio.Menu()
        nav_section.append("Notification Filter…", "app.notification-filter")
        nav_section.append("Pair New Device…", "app.pair")
        menu.append_section(None, nav_section)

        prefs_section = Gio.Menu()
        prefs_section.append("Start Automatically on Login", "app.autostart")
        menu.append_section(None, prefs_section)

        quit_section = Gio.Menu()
        quit_section.append("Quit PhoneLink", "app.quit")
        menu.append_section(None, quit_section)
        return menu

    def _build_header_bar(self) -> Adw.HeaderBar:
        header = Adw.HeaderBar()

        self._page_title_label = Gtk.Label(label="Notifications")
        self._page_title_label.set_use_markup(False)
        self._page_title_label.add_css_class("heading")
        self._page_title_label.set_ellipsize(Pango.EllipsizeMode.END)
        header.pack_start(self._page_title_label)

        # Pack menu button FIRST via pack_end so GTK4 right-to-left stacking places
        # it cleanly next to the window controls. Visible only when sidebar is minimized.
        self._header_menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic",
            menu_model=self._main_menu,
            tooltip_text="Main Menu",
        )
        self._header_menu_button.set_visible(False)
        header.pack_end(self._header_menu_button)

        return header

    def _build_nav_row(self, name: str, title: str, icon_name: str, *, with_badge: bool = False) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.add_css_class("phonelink-nav-row")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.set_margin_start(6)
        box.set_margin_end(6)

        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(16)
        box.append(icon)

        label = Gtk.Label(label=title)
        label.set_use_markup(False)
        label.set_xalign(0.0)
        label.set_hexpand(True)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(label)

        if with_badge:
            self._notif_count_badge = Gtk.Label(label="0")
            self._notif_count_badge.set_use_markup(False)
            self._notif_count_badge.add_css_class("phonelink-badge")
            self._notif_count_badge.add_css_class("numeric")
            self._notif_count_badge.set_valign(Gtk.Align.CENTER)
            self._notif_count_badge.set_visible(False)
            box.append(self._notif_count_badge)

        row.set_child(box)
        self._nav_rows[name] = row
        self._row_id_to_name[id(row)] = name
        return row

    def _build_expanded_sidebar(self) -> Gtk.Box:
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar.set_size_request(255, -1)
        sidebar.set_hexpand(False)
        sidebar.set_vexpand(True)
        sidebar.add_css_class("phonelink-sidebar")

        # Header row (48px): logo + title + menu + collapse button
        header_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header_row.set_size_request(-1, 48)
        header_row.set_margin_start(12)
        header_row.set_margin_end(8)
        header_row.set_margin_top(4)

        header_row.append(create_logo_widget(22))

        brand_label = Gtk.Label(label="PhoneLink")
        brand_label.set_use_markup(False)
        brand_label.add_css_class("heading")
        brand_label.set_xalign(0.0)
        brand_label.set_hexpand(True)
        header_row.append(brand_label)

        self._sidebar_menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic",
            menu_model=self._main_menu,
            tooltip_text="Main Menu",
        )
        self._sidebar_menu_button.add_css_class("flat")
        header_row.append(self._sidebar_menu_button)

        self._collapse_sidebar_button = Gtk.Button(
            icon_name="go-previous-symbolic",
            tooltip_text="Minimize sidebar",
        )
        self._collapse_sidebar_button.add_css_class("flat")
        self._collapse_sidebar_button.connect(
            "clicked", lambda _b: self.set_sidebar_minimized(True)
        )
        header_row.append(self._collapse_sidebar_button)
        sidebar.append(header_row)

        # Compact Device Card
        device_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        device_card.add_css_class("phonelink-device-card")
        device_card.set_margin_start(10)
        device_card.set_margin_end(10)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self._conn_icon = Gtk.Image.new_from_icon_name("network-offline-symbolic")
        self._conn_icon.set_pixel_size(16)
        status_row.append(self._conn_icon)

        self._device_badge_label = Gtk.Label(label="Not Paired")
        self._device_badge_label.set_use_markup(False)
        self._device_badge_label.add_css_class("caption-heading")
        self._device_badge_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._device_badge_label.set_xalign(0.0)
        self._device_badge_label.set_hexpand(True)
        status_row.append(self._device_badge_label)

        self._wifi_icon = Gtk.Image.new_from_icon_name("network-wireless-offline-symbolic")
        self._wifi_icon.set_pixel_size(15)
        self._wifi_icon.set_tooltip_text("Wi-Fi status unavailable")
        status_row.append(self._wifi_icon)

        self._battery_icon = Gtk.Image.new_from_icon_name("battery-missing-symbolic")
        self._battery_icon.set_pixel_size(15)
        status_row.append(self._battery_icon)

        self._battery_label = Gtk.Label(label="--")
        self._battery_label.set_use_markup(False)
        self._battery_label.add_css_class("caption")
        self._battery_label.add_css_class("numeric")
        status_row.append(self._battery_label)

        device_card.append(status_row)
        device_card.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        controls_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        controls_row.add_css_class("phonelink-quick-controls")

        self._dnd_button = Gtk.ToggleButton()
        self._dnd_button.set_icon_name("notifications-disabled-symbolic")
        self._dnd_button.set_tooltip_text("Toggle Do Not Disturb")
        self._dnd_button.connect("toggled", self._on_dnd_toggled)
        controls_row.append(self._dnd_button)

        self._ringer_button = Gtk.Button()
        self._ringer_button.set_hexpand(True)
        self._ringer_button.set_tooltip_text("Cycle Ringer Mode (Ring / Vibrate / Silent)")
        ringer_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        ringer_box.set_halign(Gtk.Align.CENTER)
        self._ringer_icon = Gtk.Image.new_from_icon_name(ringer_icon_name("normal"))
        self._ringer_icon.set_pixel_size(16)
        self._ringer_label = Gtk.Label(label=ringer_label("normal"))
        self._ringer_label.set_use_markup(False)
        ringer_box.append(self._ringer_icon)
        ringer_box.append(self._ringer_label)
        self._ringer_button.set_child(ringer_box)
        self._ringer_button.connect("clicked", self._on_ringer_clicked)
        controls_row.append(self._ringer_button)

        self._send_clipboard_button = Gtk.Button(
            icon_name="edit-copy-symbolic",
            tooltip_text="Send Clipboard to Phone (Ctrl+Shift+V)",
        )
        self._send_clipboard_button.connect("clicked", lambda _b: self._on_send_clipboard())
        controls_row.append(self._send_clipboard_button)

        device_card.append(controls_row)
        sidebar.append(device_card)

        # Primary navigation list
        nav_scrolled = Gtk.ScrolledWindow()
        nav_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        nav_scrolled.set_vexpand(True)

        self._nav_listbox = Gtk.ListBox()
        self._nav_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._nav_listbox.add_css_class("navigation-sidebar")
        self._nav_listbox.set_margin_start(6)
        self._nav_listbox.set_margin_end(6)
        self._nav_listbox.set_margin_top(4)
        self._nav_listbox.connect("row-selected", self._on_nav_row_selected)

        for name, title, icon_name in _NAV_PRIMARY_ITEMS:
            row = self._build_nav_row(
                name,
                title,
                icon_name,
                with_badge=(name == "notifications"),
            )
            self._nav_listbox.append(row)

        nav_scrolled.set_child(self._nav_listbox)
        sidebar.append(nav_scrolled)

        # Bottom separator + Device & Settings row
        sidebar.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        self._nav_bottom_listbox = Gtk.ListBox()
        self._nav_bottom_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._nav_bottom_listbox.add_css_class("navigation-sidebar")
        self._nav_bottom_listbox.set_margin_start(6)
        self._nav_bottom_listbox.set_margin_end(6)
        self._nav_bottom_listbox.set_margin_top(2)
        self._nav_bottom_listbox.set_margin_bottom(8)
        self._nav_bottom_listbox.connect("row-selected", self._on_nav_row_selected)

        for name, title, icon_name in _NAV_BOTTOM_ITEMS:
            self._nav_bottom_listbox.append(self._build_nav_row(name, title, icon_name))

        sidebar.append(self._nav_bottom_listbox)
        return sidebar

    def _build_rail_sidebar(self) -> Gtk.Box:
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rail.set_size_request(64, -1)
        rail.set_hexpand(False)
        rail.set_vexpand(True)
        rail.add_css_class("phonelink-rail")

        logo_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        logo_box.set_size_request(-1, 48)
        logo_box.set_halign(Gtk.Align.CENTER)
        logo_box.set_valign(Gtk.Align.CENTER)
        logo_box.append(create_logo_widget(26))
        rail.append(logo_box)

        self._expand_sidebar_button = Gtk.Button(
            icon_name="go-next-symbolic",
            tooltip_text="Expand sidebar",
        )
        self._expand_sidebar_button.add_css_class("flat")
        self._expand_sidebar_button.add_css_class("phonelink-rail-btn")
        self._expand_sidebar_button.set_size_request(44, 44)
        self._expand_sidebar_button.set_halign(Gtk.Align.CENTER)
        self._expand_sidebar_button.connect(
            "clicked", lambda _b: self.set_sidebar_minimized(False)
        )
        rail.append(self._expand_sidebar_button)

        # Compact status + battery pill opening Quick Controls popover
        self._rail_quick_popover = self._build_rail_quick_popover()
        self._rail_status_button = Gtk.MenuButton(tooltip_text="Device status & quick controls")
        self._rail_status_button.add_css_class("flat")
        self._rail_status_button.add_css_class("phonelink-rail-btn")
        self._rail_status_button.set_size_request(44, 44)
        self._rail_status_button.set_halign(Gtk.Align.CENTER)
        self._rail_status_button.set_popover(self._rail_quick_popover)

        status_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        status_inner.set_halign(Gtk.Align.CENTER)
        status_inner.set_valign(Gtk.Align.CENTER)

        self._rail_conn_icon = Gtk.Image.new_from_icon_name("network-offline-symbolic")
        self._rail_conn_icon.set_pixel_size(14)
        status_inner.append(self._rail_conn_icon)

        self._rail_battery_label = Gtk.Label(label="--")
        self._rail_battery_label.set_use_markup(False)
        self._rail_battery_label.add_css_class("caption")
        self._rail_battery_label.add_css_class("numeric")
        status_inner.append(self._rail_battery_label)

        self._rail_status_button.set_child(status_inner)
        rail.append(self._rail_status_button)

        rail.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Primary 44x44 rail icon buttons
        nav_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        nav_col.set_halign(Gtk.Align.CENTER)
        nav_col.set_vexpand(True)
        nav_col.set_margin_top(2)

        for name, title, icon_name in _NAV_PRIMARY_ITEMS:
            btn = Gtk.Button(icon_name=icon_name, tooltip_text=title)
            btn.add_css_class("phonelink-rail-btn")
            btn.add_css_class("flat")
            btn.set_size_request(44, 44)
            btn.set_halign(Gtk.Align.CENTER)
            btn.connect("clicked", lambda _b, target=name: self.set_visible_tab(target))
            self._rail_nav_buttons[name] = btn

            if name == "notifications":
                overlay = Gtk.Overlay()
                overlay.set_child(btn)
                self._rail_notif_badge = Gtk.Label(label="0")
                self._rail_notif_badge.set_use_markup(False)
                self._rail_notif_badge.add_css_class("phonelink-badge")
                self._rail_notif_badge.add_css_class("numeric")
                self._rail_notif_badge.set_halign(Gtk.Align.END)
                self._rail_notif_badge.set_valign(Gtk.Align.START)
                self._rail_notif_badge.set_can_target(False)
                self._rail_notif_badge.set_visible(False)
                overlay.add_overlay(self._rail_notif_badge)
                nav_col.append(overlay)
            else:
                nav_col.append(btn)

        rail.append(nav_col)

        rail.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Bottom Device & Settings rail icon button
        for name, title, icon_name in _NAV_BOTTOM_ITEMS:
            btn = Gtk.Button(icon_name=icon_name, tooltip_text=title)
            btn.add_css_class("phonelink-rail-btn")
            btn.add_css_class("flat")
            btn.set_size_request(44, 44)
            btn.set_halign(Gtk.Align.CENTER)
            btn.set_margin_bottom(8)
            btn.connect("clicked", lambda _b, target=name: self.set_visible_tab(target))
            self._rail_nav_buttons[name] = btn
            rail.append(btn)

        return rail

    def _build_rail_quick_popover(self) -> Gtk.Popover:
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_size_request(210, -1)

        self._rail_device_label = Gtk.Label(label="Not Paired")
        self._rail_device_label.set_use_markup(False)
        self._rail_device_label.add_css_class("heading")
        self._rail_device_label.set_xalign(0.0)
        self._rail_device_label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(self._rail_device_label)

        self._rail_status_summary_label = Gtk.Label(label="Unavailable")
        self._rail_status_summary_label.set_use_markup(False)
        self._rail_status_summary_label.add_css_class("caption")
        self._rail_status_summary_label.add_css_class("dim-label")
        self._rail_status_summary_label.set_xalign(0.0)
        self._rail_status_summary_label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(self._rail_status_summary_label)

        box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        controls.add_css_class("phonelink-quick-controls")

        self._rail_dnd_button = Gtk.ToggleButton()
        self._rail_dnd_button.set_tooltip_text("Toggle Do Not Disturb")
        dnd_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        dnd_icon = Gtk.Image.new_from_icon_name("notifications-disabled-symbolic")
        dnd_icon.set_pixel_size(16)
        dnd_lbl = Gtk.Label(label="Do Not Disturb")
        dnd_lbl.set_use_markup(False)
        dnd_row.append(dnd_icon)
        dnd_row.append(dnd_lbl)
        self._rail_dnd_button.set_child(dnd_row)
        self._rail_dnd_button.connect("toggled", self._on_dnd_toggled)
        controls.append(self._rail_dnd_button)

        self._rail_ringer_button = Gtk.Button()
        self._rail_ringer_button.set_tooltip_text("Cycle Ringer Mode (Ring / Vibrate / Silent)")
        ringer_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._rail_ringer_icon = Gtk.Image.new_from_icon_name(ringer_icon_name("normal"))
        self._rail_ringer_icon.set_pixel_size(16)
        self._rail_ringer_label = Gtk.Label(label=ringer_label("normal"))
        self._rail_ringer_label.set_use_markup(False)
        ringer_row.append(self._rail_ringer_icon)
        ringer_row.append(self._rail_ringer_label)
        self._rail_ringer_button.set_child(ringer_row)
        self._rail_ringer_button.connect("clicked", self._on_ringer_clicked)
        controls.append(self._rail_ringer_button)

        self._rail_send_clipboard_button = Gtk.Button(
            tooltip_text="Send Clipboard to Phone (Ctrl+Shift+V)",
        )
        clip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        clip_icon = Gtk.Image.new_from_icon_name("edit-copy-symbolic")
        clip_icon.set_pixel_size(16)
        clip_lbl = Gtk.Label(label="Send Clipboard")
        clip_lbl.set_use_markup(False)
        clip_row.append(clip_icon)
        clip_row.append(clip_lbl)
        self._rail_send_clipboard_button.set_child(clip_row)
        self._rail_send_clipboard_button.connect("clicked", lambda _b: self._on_send_clipboard())
        controls.append(self._rail_send_clipboard_button)

        box.append(controls)
        popover.set_child(box)
        return popover

    def _build_device_preferences_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()

        summary_group = Adw.PreferencesGroup(title="Phone Summary")
        self._summary_conn_row = Adw.ActionRow(title="Connection", subtitle="Disconnected", use_markup=False)
        summary_group.add(self._summary_conn_row)

        self._summary_battery_row = Adw.ActionRow(title="Battery", subtitle="Unavailable", use_markup=False)
        summary_group.add(self._summary_battery_row)

        self._summary_wifi_row = Adw.ActionRow(title="Wi-Fi", subtitle="Unavailable", use_markup=False)
        summary_group.add(self._summary_wifi_row)

        self._summary_lock_row = Adw.ActionRow(title="Screen & Lock", subtitle="Unknown", use_markup=False)
        summary_group.add(self._summary_lock_row)

        self._summary_sound_row = Adw.ActionRow(title="Sound & Do Not Disturb", subtitle="Unknown", use_markup=False)
        summary_group.add(self._summary_sound_row)

        self._summary_bt_audio_row = Adw.ActionRow(
            title="Bluetooth Call Audio",
            subtitle="Audio on phone",
            use_markup=False,
        )
        summary_group.add(self._summary_bt_audio_row)
        page.add(summary_group)

        clipboard_group = Adw.PreferencesGroup(title="Clipboard")
        self._auto_clipboard_row = Adw.SwitchRow(
            title="Auto-Sync When Focused",
            subtitle="Sync clipboard automatically when PhoneLink is active",
            use_markup=False,
        )
        self._auto_clipboard_row.set_active(True)
        self._auto_clipboard_row.connect("notify::active", self._on_auto_clipboard_toggled)
        clipboard_group.add(self._auto_clipboard_row)

        self._clipboard_preview_row = Adw.ActionRow(
            title="Latest from Phone",
            subtitle="No clipboard item received yet",
            use_markup=False,
        )
        self._copy_latest_clipboard_button = Gtk.Button(label="Copy Latest from Phone")
        self._copy_latest_clipboard_button.set_valign(Gtk.Align.CENTER)
        self._copy_latest_clipboard_button.set_sensitive(False)
        self._copy_latest_clipboard_button.connect(
            "clicked",
            lambda _b: self._on_copy_latest_clipboard(),
        )
        self._clipboard_preview_row.add_suffix(self._copy_latest_clipboard_button)
        self._clipboard_preview_row.set_activatable_widget(self._copy_latest_clipboard_button)
        clipboard_group.add(self._clipboard_preview_row)
        page.add(clipboard_group)

        actions_group = Adw.PreferencesGroup(title="Pairing and Devices")
        manage_row = Adw.ActionRow(
            title="Pair or Manage Devices",
            subtitle="Open QR code and manual 6-digit pairing window",
            use_markup=False,
        )
        manage_btn = Gtk.Button(label="Open Pairing")
        manage_btn.set_valign(Gtk.Align.CENTER)
        manage_btn.connect("clicked", lambda _b: self._on_open_pairing())
        manage_row.add_suffix(manage_btn)
        manage_row.set_activatable_widget(manage_btn)
        actions_group.add(manage_row)
        page.add(actions_group)

        return page

    def _on_dnd_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._updating:
            return
        active = bool(button.get_active())
        self._dnd_enabled = active
        other = self._rail_dnd_button if button is self._dnd_button else self._dnd_button
        prev_updating = self._updating
        self._updating = True
        try:
            other.set_active(active)
        finally:
            self._updating = prev_updating
        self._on_quick_toggle("dnd", "on" if active else "off")

    def _on_ringer_clicked(self, _button: Gtk.Button) -> None:
        if self._updating:
            return
        next_mode = next_ringer_mode(self._ringer_mode)
        self._on_quick_toggle("ringer", next_mode)

    def _on_close_request(self, _window: Adw.ApplicationWindow) -> bool:
        if self._on_window_hidden is not None:
            self._on_window_hidden()
        return False

    def _on_is_active_changed(self, _window: Adw.ApplicationWindow, _pspec: object) -> None:
        if self.is_active() and self._on_window_focused is not None:
            self._on_window_focused()

    def _on_auto_clipboard_toggled(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._updating:
            return
        self._on_toggle_auto_clipboard_sync(bool(row.get_active()))

    def _on_nav_row_selected(
        self,
        _list_box: Gtk.ListBox,
        row: Gtk.ListBoxRow | None,
    ) -> None:
        if self._updating or row is None:
            return
        name = self._row_id_to_name.get(id(row))
        if name is not None:
            self.set_visible_tab(name)

    def _on_visible_tab_changed(self, stack: Adw.ViewStack, _pspec: object) -> None:
        name = stack.get_visible_child_name()
        if name is not None:
            self._sync_nav_selection(name)
            if self._on_tab_changed is not None:
                self._on_tab_changed(name)

    def _sync_nav_selection(self, name: str) -> None:
        title = _NAV_PAGE_TITLES.get(name)
        if title is not None:
            self._page_title_label.set_label(title)

        prev_updating = self._updating
        self._updating = True
        try:
            row = self._nav_rows.get(name)
            if name == "device" and row is not None:
                self._nav_listbox.unselect_all()
                self._nav_bottom_listbox.select_row(row)
            elif row is not None:
                self._nav_bottom_listbox.unselect_all()
                self._nav_listbox.select_row(row)

            for btn_name, btn in self._rail_nav_buttons.items():
                if btn_name == name:
                    btn.remove_css_class("flat")
                    btn.add_css_class("suggested-action")
                else:
                    btn.remove_css_class("suggested-action")
                    btn.add_css_class("flat")
        finally:
            self._updating = prev_updating

    def _refresh_quick_controls(self) -> None:
        self._dnd_button.set_sensitive(self._connected)
        self._ringer_button.set_sensitive(self._connected)
        self._send_clipboard_button.set_sensitive(self._connected)
        self._rail_dnd_button.set_sensitive(self._connected)
        self._rail_ringer_button.set_sensitive(self._connected)
        self._rail_send_clipboard_button.set_sensitive(self._connected)

        prev_updating = self._updating
        self._updating = True
        try:
            self._dnd_button.set_active(self._dnd_enabled)
            self._rail_dnd_button.set_active(self._dnd_enabled)

            icon = ringer_icon_name(self._ringer_mode)
            lbl = ringer_label(self._ringer_mode)
            self._ringer_icon.set_from_icon_name(icon)
            self._ringer_label.set_label(lbl)
            self._rail_ringer_icon.set_from_icon_name(icon)
            self._rail_ringer_label.set_label(lbl)
        finally:
            self._updating = prev_updating

    @property
    def sidebar_minimized(self) -> bool:
        """Return whether the left sidebar is minimized to the always-open 64px icon rail."""
        return self._sidebar_minimized

    def set_sidebar_minimized(self, minimized: bool) -> None:
        """Switch between the 255px expanded sidebar and the always-open 64px icon rail."""
        self._sidebar_minimized = bool(minimized)
        self._sidebar_stack.set_visible_child_name(
            "rail" if self._sidebar_minimized else "expanded"
        )
        self._header_menu_button.set_visible(self._sidebar_minimized)

    def toggle_sidebar(self) -> None:
        """Toggle between expanded sidebar and minimized 64px icon rail."""
        self.set_sidebar_minimized(not self._sidebar_minimized)

    @property
    def visible_tab_name(self) -> str | None:
        """Return the name of the currently visible ViewStack tab."""
        return self._view_stack.get_visible_child_name()

    def set_visible_tab(self, name: str) -> None:
        """Switch to `name` in `_view_stack` and sync sidebar selection and header title."""
        if name not in _NAV_PAGE_TITLES:
            return
        self._view_stack.set_visible_child_name(name)
        self._sync_nav_selection(name)

    def focus_notifications_tab(self) -> None:
        """Switch the main ViewStack to the Notifications tab."""
        self.set_visible_tab("notifications")

    def _refresh_screen_status_page(self) -> None:
        self._screen_view.set_connection_status(
            self._connected,
            self._device_label,
            self._has_paired_devices,
        )
        self._screen_view.set_lock_state(self._lock_state)

    def set_screen_config(self, config: ScreenConfig) -> None:
        """Update the Screen tab mirroring state and remote control capabilities."""
        self._screen_view.set_screen_config(config)

    def set_screen_paintable(self, paintable: object) -> None:
        """Set the active `Gdk.Paintable` video frame source on the Screen tab."""
        self._screen_view.set_paintable(paintable)

    def set_photos(
        self,
        photos: list[PhotoItem],
        *,
        permission_granted: bool,
        partial_access: bool,
        has_more: bool,
        thumb_lookup: Callable[[str], bytes | None] | None = None,
    ) -> None:
        """Update the Photos tab gallery grid, access banner, and Load More button."""
        self._photos_view.set_photos(
            photos,
            permission_granted=permission_granted,
            partial_access=partial_access,
            has_more=has_more,
            thumb_lookup=thumb_lookup,
        )

    def update_photo_thumbnail(self, photo_id: str, data: bytes | None) -> None:
        """Update a single photo tile thumbnail in place on the Photos tab."""
        self._photos_view.update_thumbnail(photo_id, data)

    def open_photo_lightbox(
        self,
        photo: PhotoItem,
        local_path: Path | None = None,
        thumb_bytes: bytes | None = None,
        *,
        on_cancel: Callable[[PhotoItem], None] | None = None,
    ) -> PhotoLightboxDialog:
        """Open the photo lightbox dialog for `photo`."""
        return self._photos_view.open_lightbox(
            photo,
            local_path=local_path,
            thumb_bytes=thumb_bytes,
            on_cancel=on_cancel,
        )

    def on_photo_download_ready(
        self,
        photo_id: str,
        local_path: Path,
        thumb_bytes: bytes | None = None,
    ) -> None:
        """Deliver a completed full-resolution photo download to an open lightbox."""
        self._photos_view.on_photo_download_ready(photo_id, local_path, thumb_bytes=thumb_bytes)

    def on_photo_download_failed(self, photo_id: str, error: str) -> None:
        """Report a failed full-resolution photo download to an open lightbox."""
        self._photos_view.on_photo_download_failed(photo_id, error)

    @property
    def active_sms_thread_id(self) -> str | None:
        """Return the currently selected SMS thread ID on the Messages tab."""
        return self._messages_view.active_thread_id

    def set_sms_threads(
        self,
        threads: list[SmsThread],
        *,
        sims: list[SmsSimInfo],
        permission_granted: bool,
        has_more: bool,
    ) -> None:
        """Update the Messages tab thread list, SIM selector, and permission state."""
        self._messages_view.set_threads(
            threads,
            sims=sims,
            permission_granted=permission_granted,
            has_more=has_more,
        )

    def set_sms_messages(
        self,
        thread_id: str,
        messages: list[SmsMessage],
        *,
        has_more: bool,
    ) -> None:
        """Update displayed messages for `thread_id` on the Messages tab."""
        self._messages_view.set_messages(thread_id, messages, has_more=has_more)

    def set_contacts(
        self,
        contacts: list[ContactEntry],
        *,
        permission_granted: bool,
    ) -> None:
        """Update contact search results on the Messages tab."""
        self._messages_view.set_contacts(contacts, permission_granted=permission_granted)

    def select_and_focus_sms_thread(self, thread_id: str) -> None:
        """Select `thread_id` on the Messages tab and focus the composer if editable."""
        self._messages_view.select_and_focus_thread(thread_id)

    def migrate_active_sms_thread(self, old_thread_id: str, new_thread_id: str) -> bool:
        """Re-key the active synthetic SMS thread to its resolved thread ID."""
        return self._messages_view.migrate_active_thread(old_thread_id, new_thread_id)

    def _build_global_call_bar(self) -> Gtk.Box:
        self._global_call_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._global_call_bar.set_margin_top(6)
        self._global_call_bar.set_margin_bottom(6)
        self._global_call_bar.set_margin_start(12)
        self._global_call_bar.set_margin_end(12)
        self._global_call_bar.set_visible(False)

        icon = Gtk.Image.new_from_icon_name("call-start-symbolic")
        icon.set_pixel_size(16)
        icon.set_valign(Gtk.Align.CENTER)
        self._global_call_bar.append(icon)

        self._global_call_caller_label = Gtk.Label(label="")
        self._global_call_caller_label.set_use_markup(False)
        self._global_call_caller_label.add_css_class("heading")
        self._global_call_caller_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._global_call_bar.append(self._global_call_caller_label)

        self._global_call_state_label = Gtk.Label(label="")
        self._global_call_state_label.set_use_markup(False)
        self._global_call_state_label.add_css_class("caption")
        self._global_call_state_label.add_css_class("dim-label")
        self._global_call_state_label.set_hexpand(True)
        self._global_call_state_label.set_xalign(0.0)
        self._global_call_bar.append(self._global_call_state_label)

        self._global_call_bt_pill = Gtk.Label(label=self._bt_hfp_status.status_label)
        self._global_call_bt_pill.set_use_markup(False)
        self._global_call_bt_pill.add_css_class("caption")
        self._global_call_bt_pill.add_css_class("dim-label")
        self._global_call_bt_pill.set_valign(Gtk.Align.CENTER)
        self._global_call_bar.append(self._global_call_bt_pill)

        self._global_call_ringing_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._global_call_ringing_box.set_valign(Gtk.Align.CENTER)

        self._global_call_answer_button = Gtk.Button(label="Answer")
        self._global_call_answer_button.add_css_class("suggested-action")
        self._global_call_answer_button.connect(
            "clicked", lambda _b: self._on_call_action("answer", "", "", -1)
        )
        self._global_call_ringing_box.append(self._global_call_answer_button)

        self._global_call_decline_button = Gtk.Button(label="Decline")
        self._global_call_decline_button.add_css_class("destructive-action")
        self._global_call_decline_button.connect(
            "clicked", lambda _b: self._on_call_action("decline", "", "", -1)
        )
        self._global_call_ringing_box.append(self._global_call_decline_button)
        self._global_call_bar.append(self._global_call_ringing_box)

        self._global_call_active_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._global_call_active_box.set_valign(Gtk.Align.CENTER)
        self._global_call_active_box.set_visible(False)

        self._global_call_mute_button = Gtk.Button(label="Mute")
        self._global_call_mute_button.connect("clicked", self._on_global_call_mute_clicked)
        self._global_call_active_box.append(self._global_call_mute_button)

        self._global_call_hangup_button = Gtk.Button(label="Hang Up")
        self._global_call_hangup_button.add_css_class("destructive-action")
        self._global_call_hangup_button.connect(
            "clicked", lambda _b: self._on_call_action("hangup", "", "", -1)
        )
        self._global_call_active_box.append(self._global_call_hangup_button)
        self._global_call_bar.append(self._global_call_active_box)

        self._global_call_open_button = Gtk.Button(label="Open Calls")
        self._global_call_open_button.set_valign(Gtk.Align.CENTER)
        self._global_call_open_button.connect("clicked", lambda _b: self.focus_calls_tab())
        self._global_call_bar.append(self._global_call_open_button)

        return self._global_call_bar

    def _on_global_call_mute_clicked(self, _button: Gtk.Button) -> None:
        action = "unmute" if self._call_state.muted else "mute"
        self._on_call_action(action, "", "", -1)

    def _update_global_call_bar(self) -> None:
        visible = self._connected and self._call_state.state != "idle"
        self._global_call_bar.set_visible(visible)
        self._global_call_separator.set_visible(visible)
        if not visible:
            return

        self._global_call_caller_label.set_label(format_call_display_name(self._call_state))
        self._global_call_state_label.set_label(format_call_elapsed_label(self._call_state))
        self._global_call_bt_pill.set_label(self._bt_hfp_status.status_label)

        is_ringing = self._call_state.state == "ringing"
        self._global_call_ringing_box.set_visible(is_ringing)
        self._global_call_active_box.set_visible(not is_ringing)
        self._global_call_mute_button.set_label("Unmute" if self._call_state.muted else "Mute")

    def _sync_global_call_timer(self) -> None:
        should_run = (
            self._connected
            and self._call_state.state == "active"
            and self._call_state.started_at_ms > 0
        )
        if should_run:
            if self._call_duration_timer_id is None:
                self._call_duration_timer_id = GLib.timeout_add_seconds(
                    1, self._on_global_call_duration_tick
                )
        else:
            self._stop_global_call_timer()

    def _on_global_call_duration_tick(self) -> bool:
        if (
            not self._connected
            or self._call_state.state != "active"
            or self._call_state.started_at_ms <= 0
        ):
            self._call_duration_timer_id = None
            return False
        self._global_call_state_label.set_label(format_call_elapsed_label(self._call_state))
        return True

    def _stop_global_call_timer(self) -> None:
        if self._call_duration_timer_id is not None:
            GLib.source_remove(self._call_duration_timer_id)
            self._call_duration_timer_id = None

    def set_call_state(self, call_state: CallState) -> None:
        """Update the global call bar and Calls tab with live call state."""
        self._call_state = call_state
        self._update_global_call_bar()
        self._sync_global_call_timer()
        self._calls_view.set_call_state(call_state)

    def set_bt_hfp_status(self, status: HfpAudioStatus) -> None:
        """Update Bluetooth HFP audio routing across global bar, Calls tab, and Device tab."""
        self._bt_hfp_status = status
        self._global_call_bt_pill.set_label(status.status_label)
        self._summary_bt_audio_row.set_subtitle(format_bt_audio_detail(status))
        self._calls_view.set_bt_hfp_status(status)

    def set_call_log(
        self,
        entries: list[CallLogEntry],
        *,
        permission_granted: bool,
        has_more: bool,
    ) -> None:
        """Update recent call log entries on the Calls tab."""
        self._calls_view.set_call_log(
            entries,
            permission_granted=permission_granted,
            has_more=has_more,
        )

    def set_calls_sims(self, sims: list[SmsSimInfo]) -> None:
        """Update adaptive SIM dropdown entries on the Calls tab."""
        self._calls_view.set_sims(sims)

    def set_calls_contacts(
        self,
        contacts: list[ContactEntry],
        *,
        permission_granted: bool,
    ) -> None:
        """Update contact search results on the Calls tab."""
        self._calls_view.set_contacts(contacts, permission_granted=permission_granted)

    def focus_calls_tab(self) -> None:
        """Switch the main ViewStack to the Calls tab."""
        self.set_visible_tab("calls")

    def stop_timers(self) -> None:
        """Stop all active GLib timers owned by the window and its child views."""
        self._stop_global_call_timer()
        self._calls_view.stop_timers()

    def set_transfers(self, records: list[TransferRecord]) -> None:
        """Update the Files tab transfer list."""
        self._files_view.set_transfers(records)

    def set_clipboard_state(self, state: ClipboardState | None, *, auto_sync: bool) -> None:
        """Update the Device tab clipboard preview and auto-sync switch without echoing."""
        prev_updating = self._updating
        self._updating = True
        try:
            self._auto_clipboard_row.set_active(bool(auto_sync))
            if state is None:
                self._clipboard_preview_row.set_subtitle("No clipboard item received yet")
                self._copy_latest_clipboard_button.set_sensitive(False)
                return
            self._clipboard_preview_row.set_subtitle(_format_clipboard_preview(state))
            self._copy_latest_clipboard_button.set_sensitive(True)
        finally:
            self._updating = prev_updating

    def set_connection_status(
        self,
        connected: bool,
        device_label: str | None = None,
        *,
        has_paired_devices: bool | None = None,
    ) -> None:
        """Update sidebar/rail device badge, quick-toggle sensitivity, and view states."""
        self._connected = bool(connected)
        self._device_label = device_label
        if has_paired_devices is not None:
            self._has_paired_devices = bool(has_paired_devices)
        else:
            self._has_paired_devices = bool(connected or device_label)

        if self._connected:
            label = device_label or "Android Device"
            self._conn_icon.set_from_icon_name("phone-symbolic")
            self._conn_icon.add_css_class("phonelink-status-online")
            self._rail_conn_icon.set_from_icon_name("phone-symbolic")
            self._rail_conn_icon.add_css_class("phonelink-status-online")
            self._device_badge_label.set_label(label)
            self._rail_device_label.set_label(label)
            self._summary_conn_row.set_subtitle(f"Connected ({label})")
            self._rail_status_button.set_tooltip_text(f"{label} — Quick Controls")
        elif self._has_paired_devices:
            label = device_label or "Paired Device"
            self._conn_icon.set_from_icon_name("network-offline-symbolic")
            self._conn_icon.remove_css_class("phonelink-status-online")
            self._rail_conn_icon.set_from_icon_name("network-offline-symbolic")
            self._rail_conn_icon.remove_css_class("phonelink-status-online")
            self._device_badge_label.set_label(f"{label} (Offline)")
            self._rail_device_label.set_label(f"{label} (Offline)")
            self._summary_conn_row.set_subtitle(f"Disconnected ({label})")
            self._rail_status_button.set_tooltip_text(f"{label} (Offline)")
        else:
            self._conn_icon.set_from_icon_name("network-offline-symbolic")
            self._conn_icon.remove_css_class("phonelink-status-online")
            self._rail_conn_icon.set_from_icon_name("network-offline-symbolic")
            self._rail_conn_icon.remove_css_class("phonelink-status-online")
            self._device_badge_label.set_label("Not Paired")
            self._rail_device_label.set_label("Not Paired")
            self._summary_conn_row.set_subtitle("No paired devices")
            self._rail_status_button.set_tooltip_text("Not Paired")

        self._refresh_quick_controls()
        self._photos_view.set_connection_status(self._connected, self._device_label)
        self._messages_view.set_connection_status(self._connected, self._device_label)
        self._calls_view.set_connection_status(self._connected, self._device_label)
        self._files_view.set_connection_status(self._connected, self._device_label)
        self._update_global_call_bar()
        self._sync_global_call_timer()
        self._refresh_screen_status_page()

    def set_device_status(self, status: DeviceStatus | None) -> None:
        """Apply phone battery, Wi-Fi, DND, and ringer state without echoing signals."""
        self._device_status = status
        if status is None:
            self._battery_icon.set_from_icon_name("battery-missing-symbolic")
            self._battery_label.set_label("--")
            self._rail_battery_label.set_label("--")
            self._wifi_icon.set_from_icon_name("network-wireless-offline-symbolic")
            self._wifi_icon.set_tooltip_text("Wi-Fi status unavailable")
            self._rail_status_summary_label.set_label("Unavailable")
            self._dnd_enabled = False
            self._ringer_mode = "normal"
            self._summary_battery_row.set_subtitle("Unavailable")
            self._summary_wifi_row.set_subtitle("Unavailable")
            self._summary_sound_row.set_subtitle("Unavailable")
            self._refresh_quick_controls()
            return

        self._battery_icon.set_from_icon_name(
            battery_icon_name(status.battery_pct, status.charging)
        )
        if status.battery_pct >= 0:
            pct_text = f"{status.battery_pct}%"
            self._battery_label.set_label(pct_text)
            self._rail_battery_label.set_label(pct_text)
            charge_suffix = " (Charging)" if status.charging else ""
            self._summary_battery_row.set_subtitle(f"{pct_text}{charge_suffix}")
            batt_short = f"{pct_text}{charge_suffix}"
        else:
            self._battery_label.set_label("--")
            self._rail_battery_label.set_label("--")
            self._summary_battery_row.set_subtitle("Unavailable")
            batt_short = "Battery unavailable"

        self._wifi_icon.set_from_icon_name(
            wifi_icon_name(status.wifi_connected, status.wifi_signal)
        )
        if status.wifi_connected:
            ssid = status.wifi_ssid or "Connected"
            self._wifi_icon.set_tooltip_text(f"Wi-Fi: {ssid} (signal {status.wifi_signal}/4)")
            self._summary_wifi_row.set_subtitle(f"{ssid} (signal {status.wifi_signal}/4)")
            wifi_short = ssid
        else:
            self._wifi_icon.set_tooltip_text("Wi-Fi disconnected")
            self._summary_wifi_row.set_subtitle("Disconnected")
            wifi_short = "Wi-Fi off"

        self._rail_status_summary_label.set_label(f"{batt_short} · {wifi_short}")
        self._dnd_enabled = bool(status.dnd_enabled)
        self._ringer_mode = status.ringer_mode

        dnd_text = "DND On" if status.dnd_enabled else "DND Off"
        access_text = "" if status.dnd_access else " · No DND Access"
        self._summary_sound_row.set_subtitle(
            f"Ringer: {ringer_label(status.ringer_mode)} · {dnd_text}{access_text}"
        )
        self._refresh_quick_controls()

    def set_lock_state(self, lock_state: LockState | None) -> None:
        """Update phone lock/screen state on the Screen and Device tabs."""
        self._lock_state = lock_state
        if lock_state is None:
            self._summary_lock_row.set_subtitle("Unknown")
        else:
            lock_txt = "Locked" if lock_state.locked else "Unlocked"
            screen_txt = "Screen On" if lock_state.screen_on else "Screen Off"
            self._summary_lock_row.set_subtitle(f"{lock_txt} · {screen_txt}")
        self._refresh_screen_status_page()

    def set_media_metadata(self, media: MediaMetadata) -> None:
        """Update the collapsible Now Playing bar."""
        self._now_playing.update_media(media)

    def _update_notification_badges(self, count: int) -> None:
        label = _format_notification_badge(count)
        visible = count > 0
        self._notif_count_badge.set_label(label)
        self._notif_count_badge.set_visible(visible)
        self._rail_notif_badge.set_label(label)
        self._rail_notif_badge.set_visible(visible)

    def set_notifications(
        self,
        items: list[NotificationItem],
        icon_lookup: Callable[[str], bytes | None],
        connected: bool = True,
    ) -> None:
        """Refresh the Notifications page feed and live sidebar/rail count badges."""
        self._notification_list.set_notifications(items, icon_lookup, connected=connected)
        self._update_notification_badges(len(items) if connected else 0)

    def show_banner_error(self, message: str) -> None:
        """Reveal the dismissible inline error banner."""
        self._error_banner.set_title(message)
        self._error_banner.set_revealed(True)

    def clear_banner_error(self) -> None:
        """Hide and clear the inline error banner."""
        self._error_banner.set_revealed(False)
        self._error_banner.set_title("")

    def show_toast(self, message: str) -> None:
        """Display a transient Libadwaita toast with Pango markup disabled."""
        toast = Adw.Toast.new(message)
        if hasattr(toast, "set_use_markup"):
            toast.set_use_markup(False)
        self._toast_overlay.add_toast(toast)

    def focus_notification_reply(self, key: str) -> bool:
        """Switch to the Notifications page and focus the inline reply entry for `key`."""
        self.focus_notifications_tab()
        return self._notification_list.focus_reply(key)

    def present_filter_dialog(
        self,
        filter_state: NotificationFilterState,
        icon_lookup: Callable[[str], bytes | None],
        on_update: Callable[[bool, dict[str, bool]], None],
    ) -> NotificationFilterDialog:
        """Present the notification filter dialog or refresh it if already open."""
        if self._filter_dialog is None:
            dialog = NotificationFilterDialog(
                filter_state=filter_state,
                icon_lookup=icon_lookup,
                on_update=on_update,
            )

            def _on_closed(_dlg: Adw.Dialog) -> None:
                if self._filter_dialog is dialog:
                    self._filter_dialog = None

            dialog.connect("closed", _on_closed)
            self._filter_dialog = dialog
            dialog.present(self)
            return dialog

        self._filter_dialog.update_filter_state(filter_state, icon_lookup)
        return self._filter_dialog

    def update_filter_dialog_if_open(
        self,
        filter_state: NotificationFilterState,
        icon_lookup: Callable[[str], bytes | None],
    ) -> None:
        """Update the open NotificationFilterDialog without emitting `on_update`."""
        if self._filter_dialog is not None:
            self._filter_dialog.update_filter_state(filter_state, icon_lookup)
