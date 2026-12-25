"""Main GTK4 / Libadwaita window for PhoneLink desktop."""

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

_CLIPBOARD_PREVIEW_MAX_CHARS = 120
_CLIPBOARD_IMAGE_FORMAT_LABELS: dict[str, str] = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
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


class MainWindow(Adw.ApplicationWindow):
    """Primary PhoneLink window with status header, notification sidebar, and screen/photos/messages/calls/files/device tabs."""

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
        self._connected = False
        self._has_paired_devices = False
        self._device_label: str | None = None
        self._device_status: DeviceStatus | None = None
        self._lock_state: LockState | None = None
        self._ringer_mode = "normal"
        self._call_state = CallState.idle()
        self._bt_hfp_status = HfpAudioStatus()
        self._call_duration_timer_id: int | None = None
        self._filter_dialog: NotificationFilterDialog | None = None

        self.set_title("PhoneLink")
        self.set_default_size(980, 680)
        self.set_hide_on_close(True)
        self.connect("close-request", self._on_close_request)
        self.connect("notify::is-active", self._on_is_active_changed)
        self.connect("unrealize", lambda _w: self.stop_timers())

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        toolbar_view = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar_view)

        # Build content & view stack first so ViewSwitcher can bind to it.
        self._view_stack = Adw.ViewStack()

        header = self._build_header_bar()
        toolbar_view.add_top_bar(header)

        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self._error_banner = Adw.Banner(title="", button_label="Dismiss")
        self._error_banner.set_revealed(False)
        self._error_banner.connect("button-clicked", lambda _b: self.clear_banner_error())
        root_box.append(self._error_banner)

        root_box.append(self._build_global_call_bar())
        self._global_call_separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        self._global_call_separator.set_visible(False)
        root_box.append(self._global_call_separator)

        self._split_view = Adw.OverlaySplitView()
        self._split_view.set_vexpand(True)
        self._split_view.set_min_sidebar_width(300)
        self._split_view.set_max_sidebar_width(420)
        self._split_view.set_sidebar_width_fraction(0.36)

        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._now_playing = NowPlayingBar(on_action=on_media_action)
        sidebar_box.append(self._now_playing)
        sidebar_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        self._notification_list = NotificationList(
            on_dismiss=on_dismiss_notification,
            on_reply=on_reply_notification,
            on_clear_all=on_clear_all_notifications,
            on_open_filter=on_open_filter,
        )
        sidebar_box.append(self._notification_list)
        self._split_view.set_sidebar(sidebar_box)

        # Screen tab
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

        # Photos tab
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

        # Messages tab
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

        # Calls tab
        self._calls_view = CallsView(
            on_refresh=on_calls_refresh,
            on_load_more_call_log=on_load_more_call_log,
            on_call_action=self._on_call_action,
            on_send_dtmf=on_send_dtmf,
            on_search_contacts=on_search_calls_contacts,
        )
        calls_page = self._view_stack.add_titled(self._calls_view, "calls", "Calls")
        calls_page.set_icon_name("call-start-symbolic")

        # Files tab
        self._files_view = FilesView(
            on_send_files=self._on_send_files,
            on_cancel_transfer=self._on_cancel_transfer,
            on_clear_finished=self._on_clear_finished_transfers,
            on_open_downloads=self._on_open_downloads,
        )
        files_page = self._view_stack.add_titled(self._files_view, "files", "Files")
        files_page.set_icon_name("folder-documents-symbolic")

        # Device tab
        device_scrolled = Gtk.ScrolledWindow()
        device_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        device_prefs = self._build_device_preferences_page()
        device_scrolled.set_child(device_prefs)

        device_page = self._view_stack.add_titled(device_scrolled, "device", "Device")
        device_page.set_icon_name("smartphone-symbolic")

        self._view_stack.connect("notify::visible-child-name", self._on_visible_tab_changed)

        self._split_view.set_content(self._view_stack)
        root_box.append(self._split_view)
        toolbar_view.set_content(root_box)

        self.set_connection_status(False, None, has_paired_devices=False)
        self.set_device_status(None)
        self.set_lock_state(None)
        self.set_clipboard_state(None, auto_sync=True)

    def _build_header_bar(self) -> Adw.HeaderBar:
        header = Adw.HeaderBar()

        # Left status cluster: device badge, battery, Wi-Fi
        status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        badge_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        badge_box.add_css_class("card")
        badge_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        badge_inner.set_margin_top(4)
        badge_inner.set_margin_bottom(4)
        badge_inner.set_margin_start(8)
        badge_inner.set_margin_end(8)

        self._conn_icon = Gtk.Image.new_from_icon_name("network-offline-symbolic")
        self._conn_icon.set_pixel_size(16)
        badge_inner.append(self._conn_icon)

        self._device_badge_label = Gtk.Label(label="Not Paired")
        self._device_badge_label.add_css_class("caption-heading")
        self._device_badge_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._device_badge_label.set_max_width_chars(18)
        badge_inner.append(self._device_badge_label)

        badge_box.append(badge_inner)
        status_box.append(badge_box)

        battery_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._battery_icon = Gtk.Image.new_from_icon_name("battery-missing-symbolic")
        self._battery_icon.set_pixel_size(16)
        battery_box.append(self._battery_icon)

        self._battery_label = Gtk.Label(label="--")
        self._battery_label.add_css_class("caption")
        self._battery_label.add_css_class("numeric")
        battery_box.append(self._battery_label)
        status_box.append(battery_box)

        self._wifi_icon = Gtk.Image.new_from_icon_name("network-wireless-offline-symbolic")
        self._wifi_icon.set_pixel_size(16)
        self._wifi_icon.set_tooltip_text("Wi-Fi status unavailable")
        status_box.append(self._wifi_icon)

        header.pack_start(status_box)

        # Center view switcher
        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self._view_stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.NARROW)
        self._view_switcher = switcher
        header.set_title_widget(switcher)

        # Right quick toggles & main menu
        self._dnd_button = Gtk.ToggleButton()
        self._dnd_button.set_icon_name("notifications-disabled-symbolic")
        self._dnd_button.set_tooltip_text("Toggle Do Not Disturb")
        self._dnd_button.connect("toggled", self._on_dnd_toggled)
        header.pack_end(self._dnd_button)

        self._ringer_button = Gtk.Button()
        self._ringer_button.set_tooltip_text("Cycle Ringer Mode (Ring / Vibrate / Silent)")
        ringer_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._ringer_icon = Gtk.Image.new_from_icon_name(ringer_icon_name("normal"))
        self._ringer_icon.set_pixel_size(16)
        self._ringer_label = Gtk.Label(label=ringer_label("normal"))
        ringer_box.append(self._ringer_icon)
        ringer_box.append(self._ringer_label)
        self._ringer_button.set_child(ringer_box)
        self._ringer_button.connect("clicked", self._on_ringer_clicked)
        header.pack_end(self._ringer_button)

        self._send_clipboard_button = Gtk.Button(
            icon_name="edit-copy-symbolic",
            tooltip_text="Send Clipboard to Phone (Ctrl+Shift+V)",
        )
        self._send_clipboard_button.connect("clicked", lambda _b: self._on_send_clipboard())
        header.pack_end(self._send_clipboard_button)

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

        menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic",
            menu_model=menu,
            tooltip_text="Main Menu",
        )
        header.pack_end(menu_button)

        return header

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
        value = "on" if button.get_active() else "off"
        self._on_quick_toggle("dnd", value)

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

    def _on_visible_tab_changed(self, stack: Adw.ViewStack, _pspec: object) -> None:
        name = stack.get_visible_child_name()
        if name is not None and self._on_tab_changed is not None:
            self._on_tab_changed(name)

    @property
    def visible_tab_name(self) -> str | None:
        """Return the name of the currently visible ViewStack tab."""
        return self._view_stack.get_visible_child_name()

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
        self._view_stack.set_visible_child_name("calls")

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
        """Update header badge, quick-toggle sensitivity, and Screen/Device connection state."""
        self._connected = bool(connected)
        self._device_label = device_label
        if has_paired_devices is not None:
            self._has_paired_devices = bool(has_paired_devices)
        else:
            self._has_paired_devices = bool(connected or device_label)

        if self._connected:
            label = device_label or "Android Device"
            self._conn_icon.set_from_icon_name("phone-symbolic")
            self._device_badge_label.set_label(label)
            self._summary_conn_row.set_subtitle(f"Connected ({label})")
        elif self._has_paired_devices:
            label = device_label or "Paired Device"
            self._conn_icon.set_from_icon_name("network-offline-symbolic")
            self._device_badge_label.set_label(f"{label} (Offline)")
            self._summary_conn_row.set_subtitle(f"Disconnected ({label})")
        else:
            self._conn_icon.set_from_icon_name("network-offline-symbolic")
            self._device_badge_label.set_label("Not Paired")
            self._summary_conn_row.set_subtitle("No paired devices")

        self._dnd_button.set_sensitive(self._connected)
        self._ringer_button.set_sensitive(self._connected)
        self._send_clipboard_button.set_sensitive(self._connected)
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
        self._updating = True
        try:
            if status is None:
                self._battery_icon.set_from_icon_name("battery-missing-symbolic")
                self._battery_label.set_label("--")
                self._wifi_icon.set_from_icon_name("network-wireless-offline-symbolic")
                self._wifi_icon.set_tooltip_text("Wi-Fi status unavailable")
                self._dnd_button.set_active(False)
                self._ringer_mode = "normal"
                self._ringer_icon.set_from_icon_name(ringer_icon_name("normal"))
                self._ringer_label.set_label(ringer_label("normal"))
                self._summary_battery_row.set_subtitle("Unavailable")
                self._summary_wifi_row.set_subtitle("Unavailable")
                self._summary_sound_row.set_subtitle("Unavailable")
                return

            self._battery_icon.set_from_icon_name(
                battery_icon_name(status.battery_pct, status.charging)
            )
            if status.battery_pct >= 0:
                pct_text = f"{status.battery_pct}%"
                self._battery_label.set_label(pct_text)
                charge_suffix = " (Charging)" if status.charging else ""
                self._summary_battery_row.set_subtitle(f"{pct_text}{charge_suffix}")
            else:
                self._battery_label.set_label("--")
                self._summary_battery_row.set_subtitle("Unavailable")

            self._wifi_icon.set_from_icon_name(
                wifi_icon_name(status.wifi_connected, status.wifi_signal)
            )
            if status.wifi_connected:
                ssid = status.wifi_ssid or "Connected"
                self._wifi_icon.set_tooltip_text(f"Wi-Fi: {ssid} (signal {status.wifi_signal}/4)")
                self._summary_wifi_row.set_subtitle(f"{ssid} (signal {status.wifi_signal}/4)")
            else:
                self._wifi_icon.set_tooltip_text("Wi-Fi disconnected")
                self._summary_wifi_row.set_subtitle("Disconnected")

            self._dnd_button.set_active(bool(status.dnd_enabled))
            self._ringer_mode = status.ringer_mode
            self._ringer_icon.set_from_icon_name(ringer_icon_name(status.ringer_mode))
            self._ringer_label.set_label(ringer_label(status.ringer_mode))

            dnd_text = "DND On" if status.dnd_enabled else "DND Off"
            access_text = "" if status.dnd_access else " · No DND Access"
            self._summary_sound_row.set_subtitle(
                f"Ringer: {ringer_label(status.ringer_mode)} · {dnd_text}{access_text}"
            )
        finally:
            self._updating = False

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

    def set_notifications(
        self,
        items: list[NotificationItem],
        icon_lookup: Callable[[str], bytes | None],
        connected: bool = True,
    ) -> None:
        """Refresh the sidebar notification list while preserving reply drafts."""
        self._notification_list.set_notifications(items, icon_lookup, connected=connected)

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
        """Focus the inline reply entry for notification `key`, if visible."""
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
