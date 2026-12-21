"""GTK4 / Libadwaita ScreenView widget for live screen mirroring and remote input."""

from __future__ import annotations

from collections.abc import Callable
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gtk

from phonelink.state.models import (
    LockState,
    ScreenConfig,
    build_input_nav_action,
)
from phonelink.ui.screen_input import (
    SCROLL_THROTTLE_MS,
    classify_pointer_gesture,
    translate_key_event,
    translate_scroll_event,
)


class ScreenView(Gtk.Box):
    """Displays status prompts or the live mirrored phone screen with remote control."""

    def __init__(
        self,
        *,
        on_open_pairing: Callable[[], None],
        on_start_mirroring: Callable[[], None],
        on_stop_mirroring: Callable[[], None],
        on_input_event: Callable[[dict], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_hexpand(True)
        self.set_vexpand(True)

        self._on_open_pairing = on_open_pairing
        self._on_start_mirroring = on_start_mirroring
        self._on_stop_mirroring = on_stop_mirroring
        self._on_input_event = on_input_event

        self._connected = False
        self._device_label: str | None = None
        self._has_paired_devices = False
        self._lock_state: LockState | None = None
        self._config: ScreenConfig = ScreenConfig.idle()
        self._action_mode: str | None = None

        self._drag_start_px: tuple[float, float] = (0.0, 0.0)
        self._drag_start_mono = 0.0
        self._last_pointer_px: tuple[float, float] | None = None
        self._last_scroll_mono = 0.0

        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self.append(self._stack)

        # Status page
        self._status_page = Adw.StatusPage()
        self._action_button = Gtk.Button(label="Pair Device")
        self._action_button.add_css_class("pill")
        self._action_button.add_css_class("suggested-action")
        self._action_button.set_halign(Gtk.Align.CENTER)
        self._action_button.connect("clicked", self._on_action_clicked)
        self._status_page.set_child(self._action_button)
        self._stack.add_named(self._status_page, "status")

        # Stream page
        stream_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        stream_box.set_hexpand(True)
        stream_box.set_vexpand(True)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.set_margin_top(6)
        top_bar.set_margin_bottom(6)
        top_bar.set_margin_start(12)
        top_bar.set_margin_end(12)

        self._resolution_label = Gtk.Label(label="")
        self._resolution_label.add_css_class("caption")
        self._resolution_label.add_css_class("dim-label")
        self._resolution_label.add_css_class("numeric")
        self._resolution_label.set_halign(Gtk.Align.START)
        self._resolution_label.set_hexpand(True)
        top_bar.append(self._resolution_label)

        self._stop_button = Gtk.Button(label="Stop")
        self._stop_button.add_css_class("destructive-action")
        self._stop_button.connect("clicked", lambda _b: self._on_stop_mirroring())
        top_bar.append(self._stop_button)
        stream_box.append(top_bar)

        self._accessibility_banner = Adw.Banner(
            title="Enable Accessibility Service on phone for remote control"
        )
        self._accessibility_banner.set_revealed(False)
        stream_box.append(self._accessibility_banner)

        self._picture = Gtk.Picture()
        self._picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._picture.set_can_shrink(True)
        self._picture.set_focusable(True)
        self._picture.set_hexpand(True)
        self._picture.set_vexpand(True)

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-end", self._on_drag_end)
        self._picture.add_controller(drag)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_pointer_motion)
        self._picture.add_controller(motion)

        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._on_scroll)
        self._picture.add_controller(scroll)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self._picture.add_controller(key_ctrl)

        stream_box.append(self._picture)

        nav_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        nav_bar.set_halign(Gtk.Align.CENTER)
        nav_bar.set_margin_top(6)
        nav_bar.set_margin_bottom(8)

        self._nav_back_btn = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back")
        self._nav_back_btn.add_css_class("flat")
        self._nav_back_btn.connect("clicked", lambda _b: self._emit_nav("back"))
        nav_bar.append(self._nav_back_btn)

        self._nav_home_btn = Gtk.Button(icon_name="go-home-symbolic", tooltip_text="Home")
        self._nav_home_btn.add_css_class("flat")
        self._nav_home_btn.connect("clicked", lambda _b: self._emit_nav("home"))
        nav_bar.append(self._nav_home_btn)

        self._nav_recents_btn = Gtk.Button(
            icon_name="view-app-grid-symbolic",
            tooltip_text="Recents",
        )
        self._nav_recents_btn.add_css_class("flat")
        self._nav_recents_btn.connect("clicked", lambda _b: self._emit_nav("recents"))
        nav_bar.append(self._nav_recents_btn)

        stream_box.append(nav_bar)
        self._stack.add_named(stream_box, "stream")

        self._refresh_view()

    def _on_action_clicked(self, _button: Gtk.Button) -> None:
        if self._action_mode == "pair":
            self._on_open_pairing()
        elif self._action_mode == "start":
            self._on_start_mirroring()
        elif self._action_mode == "stop":
            self._on_stop_mirroring()

    def _emit_nav(self, action: str) -> None:
        if not self._config.accessibility_enabled:
            return
        self._on_input_event(build_input_nav_action(action))

    def _on_drag_begin(self, _gesture: Gtk.GestureDrag, start_x: float, start_y: float) -> None:
        self._drag_start_px = (start_x, start_y)
        self._drag_start_mono = time.monotonic()
        self._picture.grab_focus()

    def _on_drag_end(self, _gesture: Gtk.GestureDrag, offset_x: float, offset_y: float) -> None:
        if not self._config.accessibility_enabled:
            return
        start_x, start_y = self._drag_start_px
        duration_ms = int((time.monotonic() - self._drag_start_mono) * 1000)
        msg = classify_pointer_gesture(
            start_x,
            start_y,
            start_x + offset_x,
            start_y + offset_y,
            duration_ms,
            float(self._picture.get_width()),
            float(self._picture.get_height()),
            self._config.width,
            self._config.height,
        )
        if msg is not None:
            self._on_input_event(msg)

    def _on_pointer_motion(
        self,
        _controller: Gtk.EventControllerMotion,
        x: float,
        y: float,
    ) -> None:
        self._last_pointer_px = (x, y)

    def _on_scroll(
        self,
        _controller: Gtk.EventControllerScroll,
        dx: float,
        dy: float,
    ) -> bool:
        if not self._config.accessibility_enabled:
            return False
        now = time.monotonic()
        if (now - self._last_scroll_mono) * 1000.0 < SCROLL_THROTTLE_MS:
            return True
        widget_w = float(self._picture.get_width())
        widget_h = float(self._picture.get_height())
        px, py = self._last_pointer_px if self._last_pointer_px is not None else (
            widget_w / 2.0,
            widget_h / 2.0,
        )
        msg = translate_scroll_event(
            px,
            py,
            dx,
            dy,
            widget_w,
            widget_h,
            self._config.width,
            self._config.height,
        )
        if msg is None:
            return False
        self._last_scroll_mono = now
        self._on_input_event(msg)
        return True

    def _on_key_pressed(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        if not self._config.accessibility_enabled:
            return False
        has_mod = bool(
            state
            & (
                Gdk.ModifierType.CONTROL_MASK
                | Gdk.ModifierType.ALT_MASK
                | Gdk.ModifierType.SUPER_MASK
            )
        )
        keyval_name = Gdk.keyval_name(keyval) or ""
        codepoint = Gdk.keyval_to_unicode(keyval)
        unicode_char = chr(codepoint) if codepoint > 0 else ""
        msg = translate_key_event(keyval_name, unicode_char, has_mod)
        if msg is None:
            return False
        self._on_input_event(msg)
        return True

    def _refresh_view(self) -> None:
        device_name = self._device_label or "Phone"
        if not self._connected:
            self._stack.set_visible_child_name("status")
            if not self._has_paired_devices:
                self._status_page.set_icon_name("phone-symbolic")
                self._status_page.set_title("No Phone Paired")
                self._status_page.set_description(
                    "Pair your Android phone to sync notifications, status, media, and screen."
                )
                self._action_button.set_label("Pair Device")
                self._action_button.set_visible(True)
                self._action_mode = "pair"
            else:
                self._status_page.set_icon_name("network-offline-symbolic")
                self._status_page.set_title("Phone Disconnected")
                self._status_page.set_description(
                    f"Waiting for {device_name} to reconnect over Wi-Fi."
                )
                self._action_button.set_visible(False)
                self._action_mode = None
            return

        if self._lock_state is not None and self._lock_state.locked:
            self._stack.set_visible_child_name("status")
            self._status_page.set_icon_name("system-lock-screen-symbolic")
            self._status_page.set_title(f"Unlock {device_name} to view screen")
            self._status_page.set_description(
                "Unlock your phone to start screen mirroring."
            )
            self._action_button.set_visible(False)
            self._action_mode = None
            return

        if self._config.state == "streaming" and self._config.active:
            self._stack.set_visible_child_name("stream")
            if self._config.width > 0 and self._config.height > 0:
                self._resolution_label.set_label(f"{self._config.width}×{self._config.height}")
            else:
                self._resolution_label.set_label("")
            can_control = self._config.accessibility_enabled
            self._accessibility_banner.set_revealed(not can_control)
            self._nav_back_btn.set_sensitive(can_control)
            self._nav_home_btn.set_sensitive(can_control)
            self._nav_recents_btn.set_sensitive(can_control)
            return

        self._stack.set_visible_child_name("status")
        if self._config.state == "awaiting_permission":
            self._status_page.set_icon_name("video-display-symbolic")
            self._status_page.set_title("Waiting for phone permission")
            self._status_page.set_description(
                'Tap the PhoneLink notification on your phone and select "Start now".'
            )
            self._action_button.set_label("Cancel")
            self._action_button.set_visible(True)
            self._action_mode = "stop"
        elif self._config.state == "error":
            self._status_page.set_icon_name("dialog-error-symbolic")
            self._status_page.set_title("Screen Mirroring Error")
            self._status_page.set_description(
                self._config.reason or "An error occurred while starting screen mirroring."
            )
            self._action_button.set_label("Retry")
            self._action_button.set_visible(True)
            self._action_mode = "start"
        else:
            self._status_page.set_icon_name("video-display-symbolic")
            self._status_page.set_title(f"{device_name} Ready")
            self._status_page.set_description(
                "Phone is unlocked and ready for screen mirroring."
            )
            self._action_button.set_label("Start Screen Mirroring")
            self._action_button.set_visible(True)
            self._action_mode = "start"

    def set_connection_status(
        self,
        connected: bool,
        device_label: str | None,
        has_paired_devices: bool,
    ) -> None:
        """Update connection state and refresh status/stream view."""
        self._connected = bool(connected)
        self._device_label = device_label
        self._has_paired_devices = bool(has_paired_devices)
        self._refresh_view()

    def set_lock_state(self, lock_state: LockState | None) -> None:
        """Update phone lock state and refresh status/stream view."""
        self._lock_state = lock_state
        self._refresh_view()

    def set_screen_config(self, config: ScreenConfig) -> None:
        """Update active stream configuration and accessibility control state."""
        self._config = config
        self._refresh_view()

    def set_paintable(self, paintable: Gdk.Paintable | None) -> None:
        """Set the active `Gdk.Paintable` video frame source on the `Gtk.Picture`."""
        self._picture.set_paintable(paintable)
