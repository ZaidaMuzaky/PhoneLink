"""Tests for Desktop Plan 2 UI helpers and GTK4 / Libadwaita widgets."""

from __future__ import annotations

import base64
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk
import pytest

from phonelink.state.models import (
    AppFilterEntry,
    DeviceStatus,
    LockState,
    MediaMetadata,
    NotificationFilterState,
    NotificationItem,
)

# Valid 1x1 transparent PNG (67 bytes).
VALID_1X1_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def _gtk_available() -> bool:
    return bool(Gtk.init_check() and Gdk.Display.get_default() is not None)


def _drain_events(limit: int = 50) -> None:
    ctx = GLib.MainContext.default()
    count = 0
    while ctx.pending() and count < limit:
        ctx.iteration(False)
        count += 1


# ---------------------------------------------------------------------------
# Pure helper tests (always run, no display required)
# ---------------------------------------------------------------------------


def test_battery_icon_name():
    from phonelink.ui.helpers import battery_icon_name

    assert battery_icon_name(-1, False) == "battery-missing-symbolic"
    assert battery_icon_name(0, False) == "battery-level-0-symbolic"
    assert battery_icon_name(55, False) == "battery-level-50-symbolic"
    assert battery_icon_name(100, False) == "battery-level-100-symbolic"
    assert battery_icon_name(42, True) == "battery-level-40-charging-symbolic"
    assert battery_icon_name(100, True) == "battery-level-100-charged-symbolic"


def test_wifi_icon_name():
    from phonelink.ui.helpers import wifi_icon_name

    assert wifi_icon_name(False, 4) == "network-wireless-offline-symbolic"
    assert wifi_icon_name(True, 0) == "network-wireless-signal-none-symbolic"
    assert wifi_icon_name(True, 1) == "network-wireless-signal-weak-symbolic"
    assert wifi_icon_name(True, 2) == "network-wireless-signal-ok-symbolic"
    assert wifi_icon_name(True, 3) == "network-wireless-signal-good-symbolic"
    assert wifi_icon_name(True, 4) == "network-wireless-signal-excellent-symbolic"


def test_ringer_helpers():
    from phonelink.ui.helpers import next_ringer_mode, ringer_icon_name, ringer_label

    assert ringer_label("normal") == "Ring"
    assert ringer_label("vibrate") == "Vibrate"
    assert ringer_label("silent") == "Silent"
    assert ringer_label("unknown") == "Ring"

    assert next_ringer_mode("normal") == "vibrate"
    assert next_ringer_mode("vibrate") == "silent"
    assert next_ringer_mode("silent") == "normal"
    assert next_ringer_mode("weird") == "normal"

    assert len({ringer_icon_name("normal"), ringer_icon_name("vibrate"), ringer_icon_name("silent")}) == 3


def test_format_timestamp_ms():
    from phonelink.ui.helpers import format_timestamp_ms

    now_ms = 1_733_068_800_000
    assert format_timestamp_ms(now_ms - 5_000, now_ms=now_ms) == "Just now"
    assert format_timestamp_ms(now_ms + 5_000, now_ms=now_ms) == "Just now"
    assert format_timestamp_ms(now_ms - 5 * 60_000, now_ms=now_ms) == "5m ago"
    assert format_timestamp_ms(now_ms - 3 * 3_600_000, now_ms=now_ms) == "3h ago"
    assert format_timestamp_ms(now_ms - 2 * 86_400_000, now_ms=now_ms) == "2d ago"
    # Default now_ms works without raising
    assert isinstance(format_timestamp_ms(int(time.time() * 1000)), str)


def test_png_bytes_to_texture_validates_magic_size_and_corrupt_bytes():
    from phonelink.ui.helpers import png_bytes_to_texture

    assert png_bytes_to_texture(None) is None
    assert png_bytes_to_texture(b"") is None
    assert png_bytes_to_texture(b"not a png at all") is None
    # Valid PNG magic but corrupt body
    assert png_bytes_to_texture(b"\x89PNG\r\n\x1a\nbad-ihdr") is None
    # Exceeds 32_768 byte cap
    oversized = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 32_769)
    assert png_bytes_to_texture(oversized) is None

    tex = png_bytes_to_texture(VALID_1X1_PNG)
    assert tex is not None
    assert tex.get_width() == 1
    assert tex.get_height() == 1


# ---------------------------------------------------------------------------
# GTK4 / Libadwaita widget tests
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_make_app_image_uses_texture_or_fallback():
    from phonelink.ui.helpers import make_app_image

    img_valid = make_app_image(VALID_1X1_PNG, pixel_size=24)
    assert isinstance(img_valid, Gtk.Image)
    assert img_valid.get_pixel_size() == 24
    assert img_valid.get_paintable() is not None

    img_fallback = make_app_image(b"bad", pixel_size=32, fallback_icon="phone-symbolic")
    assert isinstance(img_fallback, Gtk.Image)
    assert img_fallback.get_pixel_size() == 32
    assert img_fallback.get_icon_name() == "phone-symbolic"


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_now_playing_bar_reveal_controls_and_actions():
    from phonelink.ui.now_playing import NowPlayingBar

    actions: list[tuple[str, str]] = []
    bar = NowPlayingBar(on_action=lambda act, pkg: actions.append((act, pkg)))
    assert bar.get_reveal_child() is False

    playing = MediaMetadata(
        active=True,
        package_name="com.spotify.music",
        app_name="Spotify",
        title="夜に駆ける",
        artist="YOASOBI",
        album="THE BOOK",
        playback_state="playing",
        can_play_pause=True,
        can_next=True,
        can_previous=False,
    )
    bar.update_media(playing)
    assert bar.get_reveal_child() is True
    assert "夜に駆ける" in bar.title_label.get_label()
    assert "YOASOBI" in bar.subtitle_label.get_label()
    assert "Spotify" in bar.subtitle_label.get_label()
    assert bar.play_pause_button.get_icon_name() == "media-playback-pause-symbolic"
    assert bar.play_pause_button.get_sensitive() is True
    assert bar.next_button.get_sensitive() is True
    assert bar.prev_button.get_sensitive() is False

    bar.play_pause_button.emit("clicked")
    bar.next_button.emit("clicked")
    assert actions == [
        ("play_pause", "com.spotify.music"),
        ("next", "com.spotify.music"),
    ]

    paused = MediaMetadata(
        active=True,
        package_name="com.spotify.music",
        app_name="Spotify",
        title="Song",
        artist="Artist",
        album="",
        playback_state="paused",
        can_play_pause=True,
        can_next=False,
        can_previous=True,
    )
    bar.update_media(paused)
    assert bar.play_pause_button.get_icon_name() == "media-playback-start-symbolic"
    assert bar.prev_button.get_sensitive() is True
    assert bar.next_button.get_sensitive() is False

    bar.update_media(MediaMetadata.inactive())
    assert bar.get_reveal_child() is False


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_notification_list_preserves_drafts_focuses_and_submits_reply():
    from phonelink.ui.notification_list import NotificationList

    dismissed: list[str] = []
    replies: list[tuple[str, str]] = []
    cleared: list[bool] = []
    filter_opened: list[bool] = []

    nlist = NotificationList(
        on_dismiss=dismissed.append,
        on_reply=lambda k, t: replies.append((k, t)),
        on_clear_all=lambda: cleared.append(True),
        on_open_filter=lambda: filter_opened.append(True),
    )

    item1 = NotificationItem(
        key="k1",
        package_name="com.whatsapp",
        app_name="WhatsApp",
        title="Alice",
        body="Dinner at 7?",
        post_time=int(time.time() * 1000) - 60_000,
        clearable=True,
        ongoing=False,
        can_reply=True,
        reply_label="Reply",
    )
    item2 = NotificationItem(
        key="k2",
        package_name="com.android.email",
        app_name="Mail",
        title="Subject",
        body="Hello",
        post_time=int(time.time() * 1000),
        clearable=True,
        ongoing=False,
        can_reply=False,
        reply_label="",
    )

    nlist.set_notifications([item1, item2], lambda _pkg: VALID_1X1_PNG, connected=True)
    assert nlist.focus_reply("k1") is True
    assert nlist.focus_reply("k2") is False
    assert nlist.focus_reply("missing") is False

    # Type an in-progress draft and refresh list: draft for k1 must survive.
    nlist._reply_entries["k1"].set_text("On my way")
    nlist.set_notifications([item1], lambda _pkg: VALID_1X1_PNG, connected=True)
    assert nlist._reply_entries["k1"].get_text() == "On my way"

    # Submit reply via activate signal -> trims, emits callback, clears entry.
    nlist._reply_entries["k1"].set_text("  See you soon! 🍜  ")
    nlist._reply_entries["k1"].emit("activate")
    assert replies == [("k1", "See you soon! 🍜")]
    assert nlist._reply_entries["k1"].get_text() == ""

    # Blank reply is ignored.
    nlist._reply_entries["k1"].set_text("   ")
    nlist._reply_entries["k1"].emit("activate")
    assert len(replies) == 1

    # Header buttons trigger callbacks.
    nlist._filter_button.emit("clicked")
    nlist._clear_all_button.emit("clicked")
    assert filter_opened == [True]
    assert cleared == [True]

    # Disconnected state disables reply entry and clear-all button.
    nlist.set_notifications([item1], lambda _pkg: None, connected=False)
    assert nlist._reply_entries["k1"].get_sensitive() is False
    assert nlist._clear_all_button.get_sensitive() is False


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_filter_dialog_updating_guard_search_and_overrides():
    from phonelink.ui.filter_dialog import NotificationFilterDialog

    updates: list[tuple[bool, dict[str, bool]]] = []
    initial = NotificationFilterState(
        default_allow=True,
        apps=(
            AppFilterEntry("com.whatsapp", "WhatsApp", True, ""),
            AppFilterEntry("com.instagram.android", "Instagram", False, ""),
        ),
        overrides={"com.instagram.android": False},
    )

    dlg = NotificationFilterDialog(
        filter_state=initial,
        icon_lookup=lambda _pkg: VALID_1X1_PNG,
        on_update=lambda default_allow, overrides: updates.append((default_allow, overrides)),
    )
    assert updates == []

    # Programmatic update_filter_state must NEVER fire on_update.
    updated_state = NotificationFilterState(
        default_allow=False,
        apps=(
            AppFilterEntry("com.whatsapp", "WhatsApp", True, ""),
            AppFilterEntry("com.instagram.android", "Instagram", False, ""),
            AppFilterEntry("org.signal.messenger", "Signal", False, ""),
        ),
        overrides={"com.whatsapp": True},
    )
    dlg.update_filter_state(updated_state, lambda _pkg: None)
    _drain_events()
    assert updates == []

    # Search filtering hides non-matching apps.
    dlg._search_entry.set_text("signal")
    _drain_events()
    assert dlg._app_rows["org.signal.messenger"].get_visible() is True
    assert dlg._app_rows["com.whatsapp"].get_visible() is False
    assert dlg._app_rows["com.instagram.android"].get_visible() is False

    dlg._search_entry.set_text("")
    _drain_events()
    assert dlg._app_rows["com.whatsapp"].get_visible() is True

    # User toggle emits minimal sorted overrides where allowed != default_allow.
    dlg._app_rows["com.instagram.android"].set_active(True)
    _drain_events()
    assert len(updates) == 1
    default_allow, overrides = updates[0]
    assert default_allow is False
    assert overrides == {
        "com.instagram.android": True,
        "com.whatsapp": True,
    }


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_controls_echo_guard_and_state_views():
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUi")
    toggles: list[tuple[str, str]] = []
    media_actions: list[tuple[str, str]] = []
    dismisses: list[str] = []
    replies: list[tuple[str, str]] = []
    cleared: list[bool] = []
    filters: list[bool] = []
    pairings: list[bool] = []

    win = MainWindow(
        application=app,
        on_quick_toggle=lambda t, v: toggles.append((t, v)),
        on_media_action=lambda a, p: media_actions.append((a, p)),
        on_dismiss_notification=dismisses.append,
        on_reply_notification=lambda k, t: replies.append((k, t)),
        on_clear_all_notifications=lambda: cleared.append(True),
        on_open_filter=lambda: filters.append(True),
        on_open_pairing=lambda: pairings.append(True),
    )

    assert win.get_hide_on_close() is True
    assert win.get_title() == "PhoneLink"

    # Programmatic device_status update must NEVER emit on_quick_toggle.
    win.set_connection_status(True, "Xiaomi 12")
    win.set_device_status(
        DeviceStatus(
            battery_pct=85,
            charging=True,
            wifi_connected=True,
            wifi_ssid="Home · 5GHz",
            wifi_signal=3,
            dnd_enabled=True,
            ringer_mode="normal",
            dnd_access=True,
        )
    )
    _drain_events()
    assert toggles == []
    assert win._dnd_button.get_active() is True

    # User clicking DND toggle DOES emit on_quick_toggle.
    win._dnd_button.set_active(False)
    _drain_events()
    assert toggles == [("dnd", "off")]

    # User clicking Ringer button cycles normal -> vibrate.
    win._ringer_button.emit("clicked")
    _drain_events()
    assert toggles == [("dnd", "off"), ("ringer", "vibrate")]

    # Lock state updates Screen status page.
    win.set_lock_state(LockState(locked=True, screen_on=False))
    assert win._screen_status_page.get_title() == "Unlock Xiaomi 12 to view screen"

    win.set_lock_state(LockState(locked=False, screen_on=True))
    assert "Xiaomi 12" in win._screen_status_page.get_title()
    assert "Unlock" not in win._screen_status_page.get_title()

    # Error banner show & dismiss.
    win.show_banner_error("Grant Do Not Disturb access on your phone.")
    assert win._error_banner.get_revealed() is True
    win.clear_banner_error()
    assert win._error_banner.get_revealed() is False

    # Toast, media, notifications, reply focus, and filter dialog update.
    win.show_toast("Reply sent")
    win.set_media_metadata(
        MediaMetadata(
            active=True,
            package_name="com.spotify.music",
            app_name="Spotify",
            title="Track",
            artist="Artist",
            album="",
            playback_state="playing",
            can_play_pause=True,
            can_next=True,
            can_previous=True,
        )
    )
    assert win._now_playing.get_reveal_child() is True

    win.set_notifications(
        [
            NotificationItem(
                key="notif-1",
                package_name="com.whatsapp",
                app_name="WhatsApp",
                title="Alice",
                body="Ping",
                post_time=int(time.time() * 1000),
                clearable=True,
                ongoing=False,
                can_reply=True,
                reply_label="Reply",
            )
        ],
        lambda _pkg: VALID_1X1_PNG,
        connected=True,
    )
    assert win.focus_notification_reply("notif-1") is True
    assert win.focus_notification_reply("missing") is False

    filter_updates: list[tuple[bool, dict[str, bool]]] = []
    fstate = NotificationFilterState(
        default_allow=True,
        apps=(AppFilterEntry("com.whatsapp", "WhatsApp", True, ""),),
        overrides={},
    )
    dlg = win.present_filter_dialog(
        fstate,
        lambda _pkg: VALID_1X1_PNG,
        lambda d, o: filter_updates.append((d, o)),
    )
    assert dlg is win._filter_dialog
    win.update_filter_dialog_if_open(
        NotificationFilterState(
            default_allow=False,
            apps=(AppFilterEntry("com.whatsapp", "WhatsApp", True, ""),),
            overrides={"com.whatsapp": True},
        ),
        lambda _pkg: None,
    )
    _drain_events()
    assert filter_updates == []

    # Disconnected with paired devices vs unpaired updates screen tab.
    win.set_connection_status(False, "Xiaomi 12", has_paired_devices=True)
    assert win._screen_status_page.get_title() == "Phone Disconnected"

    win.set_connection_status(False, None, has_paired_devices=False)
    assert "No Phone Paired" in win._screen_status_page.get_title()

    # Ampersands and angle brackets in SSIDs, row titles, and app names must disable markup.
    win.set_connection_status(True, "A & B <Phone>")
    win.set_device_status(
        DeviceStatus(
            battery_pct=90,
            charging=False,
            wifi_connected=True,
            wifi_ssid="Home & Office <5G>",
            wifi_signal=4,
            dnd_enabled=False,
            ringer_mode="normal",
            dnd_access=True,
        )
    )
    assert win._summary_lock_row.get_use_markup() is False
    assert win._summary_sound_row.get_use_markup() is False
    assert win._summary_wifi_row.get_use_markup() is False
    assert "Home & Office <5G>" in win._summary_wifi_row.get_subtitle()

    dlg_special = win.present_filter_dialog(
        NotificationFilterState(
            default_allow=True,
            apps=(AppFilterEntry("com.example.docs", "Docs & Sheets <Work>", True, ""),),
            overrides={},
        ),
        lambda _pkg: None,
        lambda _d, _o: None,
    )
    row_special = dlg_special._app_rows["com.example.docs"]
    assert row_special.get_use_markup() is False
    assert row_special.get_title() == "Docs & Sheets <Work>"

    win.destroy()


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_screen_view_states_callbacks_and_accessibility_gate():
    from phonelink.state.models import ScreenConfig
    from phonelink.ui.screen_view import ScreenView

    opened_pairing: list[bool] = []
    started: list[bool] = []
    stopped: list[bool] = []
    inputs: list[dict] = []

    view = ScreenView(
        on_open_pairing=lambda: opened_pairing.append(True),
        on_start_mirroring=lambda: started.append(True),
        on_stop_mirroring=lambda: stopped.append(True),
        on_input_event=inputs.append,
    )

    # Unpaired -> Pair Device button
    view.set_connection_status(False, None, has_paired_devices=False)
    assert view._stack.get_visible_child_name() == "status"
    assert view._status_page.get_title() == "No Phone Paired"
    assert view._action_button.get_visible() is True
    assert view._action_button.get_label() == "Pair Device"
    view._action_button.emit("clicked")
    assert opened_pairing == [True]

    # Disconnected with paired devices -> action hidden
    view.set_connection_status(False, "Xiaomi 12", has_paired_devices=True)
    assert view._stack.get_visible_child_name() == "status"
    assert view._status_page.get_title() == "Phone Disconnected"
    assert view._action_button.get_visible() is False

    # Connected & locked -> Unlock prompt, action hidden
    view.set_connection_status(True, "Xiaomi 12", has_paired_devices=True)
    view.set_lock_state(LockState(locked=True, screen_on=False))
    assert view._status_page.get_title() == "Unlock Xiaomi 12 to view screen"
    assert view._action_button.get_visible() is False

    # Connected & unlocked & idle -> Start Screen Mirroring
    view.set_lock_state(LockState(locked=False, screen_on=True))
    view.set_screen_config(ScreenConfig.idle())
    assert view._stack.get_visible_child_name() == "status"
    assert view._status_page.get_title() == "Xiaomi 12 Ready"
    assert view._action_button.get_visible() is True
    assert view._action_button.get_label() == "Start Screen Mirroring"
    view._action_button.emit("clicked")
    assert started == [True]

    # Awaiting permission -> Cancel calls stop
    view.set_screen_config(
        ScreenConfig(
            active=False,
            width=0,
            height=0,
            rotation=0,
            accessibility_enabled=False,
            state="awaiting_permission",
            reason="",
        )
    )
    assert view._stack.get_visible_child_name() == "status"
    assert view._status_page.get_title() == "Waiting for phone permission"
    assert view._action_button.get_label() == "Cancel"
    view._action_button.emit("clicked")
    assert stopped == [True]

    # Error -> Retry calls start
    view.set_screen_config(
        ScreenConfig(
            active=False,
            width=0,
            height=0,
            rotation=0,
            accessibility_enabled=True,
            state="error",
            reason="encoder_error",
        )
    )
    assert view._stack.get_visible_child_name() == "status"
    assert view._status_page.get_title() == "Screen Mirroring Error"
    assert "encoder_error" in view._status_page.get_description()
    assert view._action_button.get_label() == "Retry"
    view._action_button.emit("clicked")
    assert started == [True, True]

    # Streaming without accessibility -> view-only banner revealed, nav disabled
    view.set_screen_config(
        ScreenConfig(
            active=True,
            width=720,
            height=1600,
            rotation=0,
            accessibility_enabled=False,
            state="streaming",
            reason="",
        )
    )
    assert view._stack.get_visible_child_name() == "stream"
    assert view._resolution_label.get_label() == "720×1600"
    assert view._accessibility_banner.get_revealed() is True
    assert view._nav_back_btn.get_sensitive() is False
    assert view._nav_home_btn.get_sensitive() is False
    assert view._nav_recents_btn.get_sensitive() is False

    # Streaming with accessibility -> banner hidden, nav enabled and emits nav_action
    view.set_screen_config(
        ScreenConfig(
            active=True,
            width=720,
            height=1600,
            rotation=0,
            accessibility_enabled=True,
            state="streaming",
            reason="",
        )
    )
    assert view._accessibility_banner.get_revealed() is False
    assert view._nav_back_btn.get_sensitive() is True
    view._nav_back_btn.emit("clicked")
    view._nav_home_btn.emit("clicked")
    view._nav_recents_btn.emit("clicked")
    assert [m["payload"] for m in inputs] == [
        {"kind": "nav_action", "action": "back"},
        {"kind": "nav_action", "action": "home"},
        {"kind": "nav_action", "action": "recents"},
    ]

    # Stop button emits stop callback
    view._stop_button.emit("clicked")
    assert stopped == [True, True]

    # Paintable setter accepts Gdk.Texture or None
    from phonelink.ui.helpers import png_bytes_to_texture

    tex = png_bytes_to_texture(VALID_1X1_PNG)
    view.set_paintable(tex)
    assert view._picture.get_paintable() is tex
    view.set_paintable(None)
    assert view._picture.get_paintable() is None


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_screen_tab_plan3_callbacks():
    from phonelink.state.models import ScreenConfig
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUiPlan3")
    starts: list[bool] = []
    stops: list[bool] = []
    inputs: list[dict] = []
    hidden: list[bool] = []

    win = MainWindow(
        application=app,
        on_quick_toggle=lambda _t, _v: None,
        on_media_action=lambda _a, _p: None,
        on_dismiss_notification=lambda _k: None,
        on_reply_notification=lambda _k, _t: None,
        on_clear_all_notifications=lambda: None,
        on_open_filter=lambda: None,
        on_open_pairing=lambda: None,
        on_screen_start=lambda: starts.append(True),
        on_screen_stop=lambda: stops.append(True),
        on_input_event=inputs.append,
        on_window_hidden=lambda: hidden.append(True),
    )

    win.set_connection_status(True, "Xiaomi 12")
    win.set_lock_state(LockState(locked=False, screen_on=True))
    win.set_screen_config(
        ScreenConfig(
            active=True,
            width=720,
            height=1600,
            rotation=0,
            accessibility_enabled=True,
            state="streaming",
            reason="",
        )
    )
    assert win._screen_view._stack.get_visible_child_name() == "stream"
    win._screen_view._nav_home_btn.emit("clicked")
    assert [m["payload"] for m in inputs] == [{"kind": "nav_action", "action": "home"}]

    win.set_screen_paintable(None)
    assert win._screen_view._picture.get_paintable() is None

    # _on_close_request returns False so GTK's default hide-on-close handler hides the window
    assert win._on_close_request(win) is False
    assert hidden == [True]

    win.present()
    win.emit("close-request")
    _drain_events()
    assert hidden == [True, True]
    assert not win.get_visible()

    win.destroy()


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_files_view_states_callbacks_and_markup_safety():
    from pathlib import Path

    from phonelink.transfer.manager import TransferRecord
    from phonelink.ui.files_view import FilesView

    sent: list[list[Path]] = []
    cancelled: list[str] = []
    cleared: list[bool] = []
    opened: list[bool] = []

    view = FilesView(
        on_send_files=sent.append,
        on_cancel_transfer=cancelled.append,
        on_clear_finished=lambda: cleared.append(True),
        on_open_downloads=lambda: opened.append(True),
    )

    # Disconnected empty state disables Send Files and Clear Finished.
    view.set_connection_status(False, None)
    view.set_transfers([])
    assert view._stack.get_visible_child_name() == "empty"
    assert view._status_page.get_title() == "Phone Disconnected"
    assert view._send_button.get_sensitive() is False
    assert view._clear_finished_button.get_sensitive() is False

    # Connected empty state enables Send Files.
    view.set_connection_status(True, "Xiaomi 12")
    assert view._stack.get_visible_child_name() == "empty"
    assert view._status_page.get_title() == "No File Transfers"
    assert view._send_button.get_sensitive() is True

    # Open Downloads button always works.
    view._open_downloads_button.emit("clicked")
    assert opened == [True]

    # Active progress row + completed row + failed row with markup-sensitive chars.
    active = TransferRecord(
        transfer_id="tx-act",
        direction="desktop_to_phone",
        purpose="file",
        filename="R&D <Draft>.pdf",
        mime_type="application/pdf",
        size_bytes=2048,
        bytes_transferred=1024,
        state="transferring",
    )
    completed = TransferRecord(
        transfer_id="tx-done",
        direction="phone_to_desktop",
        purpose="file",
        filename="photo & notes <1>.jpg",
        mime_type="image/jpeg",
        size_bytes=4096,
        bytes_transferred=4096,
        state="completed",
        saved_path="/home/user/Downloads/photo & notes <1>.jpg",
    )
    failed = TransferRecord(
        transfer_id="tx-fail",
        direction="phone_to_desktop",
        purpose="file",
        filename="bad<file>.bin",
        mime_type="application/octet-stream",
        size_bytes=512,
        bytes_transferred=128,
        state="failed",
        error="disk <full> & error",
    )
    view.set_transfers([active, completed, failed])
    assert view._stack.get_visible_child_name() == "list"
    assert view._clear_finished_button.get_sensitive() is True

    # Markup must be disabled on every Adw.ActionRow so & and < render safely.
    for tid in ("tx-act", "tx-done", "tx-fail"):
        assert view._rows[tid].get_use_markup() is False
    assert view._rows["tx-act"].get_title() == "R&D <Draft>.pdf"
    assert view._rows["tx-done"].get_title() == "photo & notes <1>.jpg"
    assert view._rows["tx-fail"].get_title() == "bad<file>.bin"
    assert "disk <full> & error" in view._rows["tx-fail"].get_subtitle()
    assert "Completed" in view._rows["tx-done"].get_subtitle()

    # Active progress bar reflects 50% and Cancel invokes callback with transfer_id.
    cancel_btn_before = view._cancel_buttons["tx-act"]
    row_before = view._rows["tx-act"]
    assert view._progress_bars["tx-act"].get_fraction() == pytest.approx(0.5)

    # Progress tick updates in-place, preserving Cancel button & row object identity.
    active_tick = TransferRecord(
        transfer_id="tx-act",
        direction="desktop_to_phone",
        purpose="file",
        filename="R&D <Draft>.pdf",
        mime_type="application/pdf",
        size_bytes=2048,
        bytes_transferred=1536,
        state="transferring",
    )
    view.set_transfers([active_tick, completed, failed])
    assert view._rows["tx-act"] is row_before
    assert view._cancel_buttons["tx-act"] is cancel_btn_before
    assert view._progress_bars["tx-act"].get_fraction() == pytest.approx(0.75)

    view._cancel_buttons["tx-act"].emit("clicked")
    assert cancelled == ["tx-act"]

    # Completed received row Open button triggers on_open_downloads.
    view._open_buttons["tx-done"].emit("clicked")
    assert opened == [True, True]

    # Completed outgoing row omits Open button.
    sent_done = TransferRecord(
        transfer_id="tx-sent",
        direction="desktop_to_phone",
        purpose="file",
        filename="outgoing.txt",
        mime_type="text/plain",
        size_bytes=128,
        bytes_transferred=128,
        state="completed",
    )
    view.set_transfers([sent_done])
    assert "tx-sent" not in view._open_buttons

    # Clear Finished button triggers on_clear_finished.
    view._clear_finished_button.emit("clicked")
    assert cleared == [True]

    # DropTarget accepts Gdk.FileList with COPY action.
    assert view._drop_target is not None
    assert view._drop_target.get_actions() == Gdk.DragAction.COPY


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_files_tab_and_callbacks():
    from pathlib import Path

    from phonelink.transfer.manager import TransferRecord
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUiFiles")
    sent: list[list[Path]] = []
    cancelled: list[str] = []
    cleared: list[bool] = []
    opened: list[bool] = []

    win = MainWindow(
        application=app,
        on_quick_toggle=lambda _t, _v: None,
        on_media_action=lambda _a, _p: None,
        on_dismiss_notification=lambda _k: None,
        on_reply_notification=lambda _k, _t: None,
        on_clear_all_notifications=lambda: None,
        on_open_filter=lambda: None,
        on_open_pairing=lambda: None,
        on_send_files=sent.append,
        on_cancel_transfer=cancelled.append,
        on_clear_finished_transfers=lambda: cleared.append(True),
        on_open_downloads=lambda: opened.append(True),
    )

    pages = win._view_stack.get_pages()
    page_names = [pages.get_item(i).get_name() for i in range(pages.get_n_items())]
    assert page_names == ["notifications", "screen", "photos", "messages", "calls", "files", "device"]
    assert not hasattr(win, "_view_switcher")

    files_page = win._view_stack.get_page(win._files_view)
    assert files_page.get_name() == "files"
    assert files_page.get_title() == "Files"
    assert files_page.get_icon_name() == "folder-documents-symbolic"

    win.set_connection_status(True, "Xiaomi 12")
    assert win._files_view._send_button.get_sensitive() is True

    rec = TransferRecord(
        transfer_id="tx-mw",
        direction="desktop_to_phone",
        purpose="file",
        filename="notes.txt",
        mime_type="text/plain",
        size_bytes=100,
        bytes_transferred=25,
        state="transferring",
    )
    win.set_transfers([rec])
    assert win._files_view._stack.get_visible_child_name() == "list"
    win._files_view._cancel_buttons["tx-mw"].emit("clicked")
    assert cancelled == ["tx-mw"]

    win._files_view._open_downloads_button.emit("clicked")
    assert opened == [True]

    win.set_connection_status(False, "Xiaomi 12", has_paired_devices=True)
    assert win._files_view._send_button.get_sensitive() is False

    win.destroy()


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_clipboard_ui_markup_safety_echo_guard_and_focus():
    from phonelink.state.store import ClipboardState
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUiClipboard")
    sent_clips: list[bool] = []
    copied_latest: list[bool] = []
    auto_toggles: list[bool] = []
    focused: list[bool] = []

    win = MainWindow(
        application=app,
        on_quick_toggle=lambda _t, _v: None,
        on_media_action=lambda _a, _p: None,
        on_dismiss_notification=lambda _k: None,
        on_reply_notification=lambda _k, _t: None,
        on_clear_all_notifications=lambda: None,
        on_open_filter=lambda: None,
        on_open_pairing=lambda: None,
        on_send_clipboard=lambda: sent_clips.append(True),
        on_copy_latest_clipboard=lambda: copied_latest.append(True),
        on_toggle_auto_clipboard_sync=auto_toggles.append,
        on_window_focused=lambda: focused.append(True),
    )

    # Header bar Send Clipboard button metadata and initial disconnected sensitivity.
    assert win._send_clipboard_button.get_icon_name() == "edit-copy-symbolic"
    assert win._send_clipboard_button.get_tooltip_text() == "Send Clipboard to Phone (Ctrl+Shift+V)"
    assert win._send_clipboard_button.get_sensitive() is False

    # Connected enables Send Clipboard button and click fires callback.
    win.set_connection_status(True, "Xiaomi 12")
    assert win._send_clipboard_button.get_sensitive() is True
    win._send_clipboard_button.emit("clicked")
    assert sent_clips == [True]

    # Disconnecting disables Send Clipboard button again.
    win.set_connection_status(False, "Xiaomi 12", has_paired_devices=True)
    assert win._send_clipboard_button.get_sensitive() is False

    # Device tab Clipboard group widgets disable Pango markup.
    assert win._auto_clipboard_row.get_title() == "Auto-Sync When Focused"
    assert win._auto_clipboard_row.get_use_markup() is False
    assert win._clipboard_preview_row.get_title() == "Latest from Phone"
    assert win._clipboard_preview_row.get_use_markup() is False
    assert win._copy_latest_clipboard_button.get_label() == "Copy Latest from Phone"
    assert win._copy_latest_clipboard_button.get_sensitive() is False
    assert win._clipboard_preview_row.get_subtitle() == "No clipboard item received yet"

    # Programmatic set_clipboard_state must NEVER echo on_toggle_auto_clipboard_sync.
    win.set_clipboard_state(None, auto_sync=False)
    _drain_events()
    assert auto_toggles == []
    assert win._auto_clipboard_row.get_active() is False
    assert win._copy_latest_clipboard_button.get_sensitive() is False

    # Text preview with markup chars (&, <), newlines, and >120 chars truncates safely.
    long_text = "R&D <note>\nline2 " + ("x" * 140)
    win.set_clipboard_state(
        ClipboardState(
            content_type="text",
            text=long_text,
            mime_type="text/plain",
            image_bytes=None,
            content_hash="a" * 64,
            source="android",
            applied_to_local=True,
        ),
        auto_sync=True,
    )
    _drain_events()
    assert auto_toggles == []
    assert win._auto_clipboard_row.get_active() is True
    subtitle = win._clipboard_preview_row.get_subtitle()
    assert "\n" not in subtitle
    assert "R&D <note> line2 " in subtitle
    assert subtitle.endswith("…")
    assert len(subtitle) <= 120
    assert win._copy_latest_clipboard_button.get_sensitive() is True

    # Pending text clip appends (pending copy).
    win.set_clipboard_state(
        ClipboardState(
            content_type="text",
            text="A & B <clip>",
            mime_type="text/plain",
            image_bytes=None,
            content_hash="b" * 64,
            source="android",
            applied_to_local=False,
        ),
        auto_sync=True,
    )
    assert win._clipboard_preview_row.get_subtitle() == "A & B <clip> (pending copy)"

    # Image previews format PNG / JPEG / WEBP and KB size cleanly.
    win.set_clipboard_state(
        ClipboardState(
            content_type="image",
            text="",
            mime_type="image/png",
            image_bytes=b"\x89PNG\r\n\x1a\n" + b"\x00" * 2048,
            content_hash="c" * 64,
            source="android",
            applied_to_local=True,
        ),
        auto_sync=True,
    )
    assert win._clipboard_preview_row.get_subtitle() == "Image (PNG, 3 KB)"

    win.set_clipboard_state(
        ClipboardState(
            content_type="image",
            text="",
            mime_type="image/jpeg",
            image_bytes=b"\xff\xd8\xff" + b"\x00" * 100,
            content_hash="d" * 64,
            source="android",
            applied_to_local=False,
        ),
        auto_sync=True,
    )
    assert win._clipboard_preview_row.get_subtitle() == "Image (JPEG, 1 KB) (pending copy)"

    win.set_clipboard_state(
        ClipboardState(
            content_type="image",
            text="",
            mime_type="image/webp",
            image_bytes=b"",
            content_hash="e" * 64,
            source="android",
            applied_to_local=True,
        ),
        auto_sync=True,
    )
    assert win._clipboard_preview_row.get_subtitle() == "Image (WEBP, 0 KB)"

    # Copy Latest from Phone button triggers callback.
    win._copy_latest_clipboard_button.emit("clicked")
    assert copied_latest == [True]

    # User toggling Auto-Sync When Focused DOES emit callback.
    win._auto_clipboard_row.set_active(False)
    _drain_events()
    assert auto_toggles == [False]

    # Focus callback fires when window becomes active, not when inactive.
    win.present()
    _drain_events()
    focused.clear()
    win._on_is_active_changed(win, None)
    assert focused == ([True] if win.is_active() else [])

    win.destroy()


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_photos_view_states_markup_safety_thumbnail_update_and_drag(tmp_path):
    from phonelink.state.models import PhotoItem
    from phonelink.ui.photos_view import (
        PhotosView,
        format_photo_metadata,
        validate_thumbnail_bytes,
    )

    assert validate_thumbnail_bytes(VALID_1X1_PNG) is True
    assert validate_thumbnail_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16) is True
    assert validate_thumbnail_bytes(b"not-an-image") is False
    assert validate_thumbnail_bytes(b"") is False
    assert validate_thumbnail_bytes(b"\xff\xd8\xff" + b"\x00" * 49_152) is False
    assert validate_thumbnail_bytes(None) is False

    photo_a = PhotoItem(
        photo_id="p-1",
        filename="R&D <photo>.jpg",
        mime_type="image/jpeg",
        size_bytes=2048,
        width=1920,
        height=1080,
        date_taken_ms=1_733_068_000_000,
    )
    photo_b = PhotoItem(
        photo_id="p-2",
        filename="IMG_0002.png",
        mime_type="image/png",
        size_bytes=4096,
        width=800,
        height=600,
        date_taken_ms=1_733_067_000_000,
    )
    assert "R&D <photo>.jpg" in format_photo_metadata(photo_a)
    assert "1920×1080" in format_photo_metadata(photo_a)
    assert "2.0 KB" in format_photo_metadata(photo_a)

    refreshed: list[bool] = []
    loaded_more: list[bool] = []
    requested_thumbs: list[list[str]] = []
    prefetched: list[str] = []
    opened: list[PhotoItem] = []
    drag_unready: list[PhotoItem] = []
    cached_paths: dict[str, object] = {}

    view = PhotosView(
        on_refresh=lambda: refreshed.append(True),
        on_load_more=lambda: loaded_more.append(True),
        on_request_thumbnails=requested_thumbs.append,
        on_prefetch_photo=prefetched.append,
        on_open_photo=opened.append,
        on_drag_unready=drag_unready.append,
        cached_path_lookup=lambda pid: cached_paths.get(pid),
    )

    # Disconnected state initially.
    assert view._stack.get_visible_child_name() == "disconnected"

    # Connected without permission shows permission page.
    view.set_connection_status(True, "Xiaomi 12")
    view.set_photos([], permission_granted=False, partial_access=False, has_more=False)
    assert view._stack.get_visible_child_name() == "permission"
    assert view._partial_banner.get_revealed() is False

    # Connected with permission and no photos shows empty state.
    view.set_photos([], permission_granted=True, partial_access=False, has_more=False)
    assert view._stack.get_visible_child_name() == "empty"
    assert view._load_more_button.get_visible() is False

    # Grid state with partial_access banner and Load More button.
    thumbs: dict[str, bytes] = {}
    view.set_photos(
        [photo_a, photo_b],
        permission_granted=True,
        partial_access=True,
        has_more=True,
        thumb_lookup=thumbs.get,
    )
    assert view._stack.get_visible_child_name() == "grid"
    assert view._partial_banner.get_revealed() is True
    assert view._load_more_button.get_visible() is True
    assert requested_thumbs == [["p-1", "p-2"]]

    # Markup safety on dynamic filenames.
    tile_a = view._tiles["p-1"]
    assert tile_a.label.get_use_markup() is False
    assert tile_a.label.get_label() == "R&D <photo>.jpg"
    assert tile_a.picture.get_paintable() is None

    # In-place thumbnail update preserves tile and picture widget identity.
    child_before = tile_a.child
    picture_before = tile_a.picture
    view.update_thumbnail("p-1", VALID_1X1_PNG)
    assert view._tiles["p-1"].child is child_before
    assert view._tiles["p-1"].picture is picture_before
    assert view._tiles["p-1"].picture.get_paintable() is not None

    # Invalid thumbnail bytes are ignored.
    tile_b = view._tiles["p-2"]
    view.update_thumbnail("p-2", b"bad")
    assert tile_b.picture.get_paintable() is None

    # Refresh & Load More callbacks.
    view._refresh_button.emit("clicked")
    view._load_more_button.emit("clicked")
    assert refreshed == [True]
    assert loaded_more == [True]

    # Hiding partial access banner and Load More when flags turn False.
    view.set_photos(
        [photo_a, photo_b],
        permission_granted=True,
        partial_access=False,
        has_more=False,
    )
    assert view._partial_banner.get_revealed() is False
    assert view._load_more_button.get_visible() is False

    # Drag prepare returns None and calls on_drag_unready when uncached.
    assert view._prepare_drag_content(photo_a) is None
    assert drag_unready == [photo_a]

    # Drag prepare returns Gdk.ContentProvider when cached file exists.
    real_file = tmp_path / "cached_photo.png"
    real_file.write_bytes(VALID_1X1_PNG)
    cached_paths["p-1"] = real_file
    provider = view._prepare_drag_content(photo_a)
    assert isinstance(provider, Gdk.ContentProvider)
    assert drag_unready == [photo_a]

    # Disconnecting switches back to disconnected state.
    view.set_connection_status(False, "Xiaomi 12")
    assert view._stack.get_visible_child_name() == "disconnected"

    # 25 uncached photos emit all missing IDs in chunked batches of [20, 5],
    # calling thumb_lookup strictly once per photo.
    many_photos = [
        PhotoItem(
            photo_id=f"batch-{i}",
            filename=f"IMG_{i:04d}.jpg",
            mime_type="image/jpeg",
            size_bytes=1024,
            width=640,
            height=480,
            date_taken_ms=1_733_068_000_000 - i,
        )
        for i in range(25)
    ]
    requested_batches: list[list[str]] = []
    lookup_counts: dict[str, int] = {}

    def _counting_lookup(pid: str) -> bytes | None:
        lookup_counts[pid] = lookup_counts.get(pid, 0) + 1
        return None

    chunk_view = PhotosView(on_request_thumbnails=requested_batches.append)
    chunk_view.set_connection_status(True, "Xiaomi 12")
    chunk_view.set_photos(
        many_photos,
        permission_granted=True,
        partial_access=False,
        has_more=False,
        thumb_lookup=_counting_lookup,
    )
    assert [len(batch) for batch in requested_batches] == [20, 5]
    assert requested_batches[0] + requested_batches[1] == [f"batch-{i}" for i in range(25)]
    assert all(count == 1 for count in lookup_counts.values())
    assert len(lookup_counts) == 25


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_photo_lightbox_dialog_loading_heic_fallback_and_full_res(tmp_path):
    from phonelink.state.models import PhotoItem
    from phonelink.ui.photos_view import PhotoLightboxDialog, UNDECODABLE_PREVIEW_NOTE

    photo = PhotoItem(
        photo_id="heic-1",
        filename="Trip & View <2026>.heic",
        mime_type="image/heic",
        size_bytes=524_288,
        width=4032,
        height=3024,
        date_taken_ms=1_733_068_000_000,
    )
    copied: list[PhotoItem] = []
    saved: list[PhotoItem] = []
    cancelled: list[PhotoItem] = []

    # Downloading state (local_path=None): spinner + Cancel visible, Save/Open disabled.
    dlg = PhotoLightboxDialog(
        photo,
        local_path=None,
        thumb_bytes=VALID_1X1_PNG,
        on_copy=copied.append,
        on_save=saved.append,
        on_cancel=cancelled.append,
    )
    assert dlg._title_label.get_use_markup() is False
    assert dlg._subtitle_label.get_use_markup() is False
    assert dlg._note_label.get_use_markup() is False
    assert dlg._preview_state == "loading"
    assert dlg._stack.get_visible_child_name() == "loading"
    assert dlg._cancel_button.get_visible() is True
    assert dlg._save_button.get_sensitive() is False
    assert dlg._open_button.get_sensitive() is False

    # Undecodable .heic fallback: displays cached thumbnail + note, keeps Save As & Open enabled.
    heic_file = tmp_path / "sample.heic"
    heic_file.write_bytes(b"not-a-valid-heic-stream")
    dlg.set_local_path(heic_file)
    assert dlg._preview_state == "thumb_fallback"
    assert dlg._stack.get_visible_child_name() == "image"
    assert dlg._picture.get_paintable() is not None
    assert dlg._note_label.get_visible() is True
    assert dlg._note_label.get_label() == UNDECODABLE_PREVIEW_NOTE
    assert dlg._cancel_button.get_visible() is False
    assert dlg._save_button.get_sensitive() is True
    assert dlg._open_button.get_sensitive() is True
    assert dlg._copy_button.get_sensitive() is True

    dlg._copy_button.emit("clicked")
    dlg._save_button.emit("clicked")
    assert copied == [photo]
    assert saved == [photo]

    # Valid decodable full-res image hides inline fallback note.
    png_file = tmp_path / "sample.png"
    png_file.write_bytes(VALID_1X1_PNG)
    dlg.set_local_path(png_file)
    assert dlg._preview_state == "full"
    assert dlg._picture.get_paintable() is not None
    assert dlg._note_label.get_visible() is False
    assert dlg._save_button.get_sensitive() is True
    assert dlg._open_button.get_sensitive() is True

    # Error state disables action buttons and displays plain-text message.
    dlg.set_error("Download failed: <timeout>")
    assert dlg._preview_state == "error"
    assert dlg._stack.get_visible_child_name() == "error"
    assert dlg._error_label.get_use_markup() is False
    assert dlg._error_label.get_label() == "Download failed: <timeout>"
    assert dlg._save_button.get_sensitive() is False
    assert dlg._open_button.get_sensitive() is False

    # Closing while loading invokes on_cancel once; Cancel button + close also invokes once.
    cancel_dismiss: list[PhotoItem] = []
    dlg_dismiss = PhotoLightboxDialog(photo, local_path=None, on_cancel=cancel_dismiss.append)
    dlg_dismiss.emit("closed")
    assert cancel_dismiss == [photo]

    cancel_btn: list[PhotoItem] = []
    dlg_btn = PhotoLightboxDialog(photo, local_path=None, on_cancel=cancel_btn.append)
    dlg_btn._cancel_button.emit("clicked")
    dlg_btn.emit("closed")
    assert cancel_btn == [photo]

    cancel_done: list[PhotoItem] = []
    dlg_done = PhotoLightboxDialog(photo, local_path=png_file, on_cancel=cancel_done.append)
    dlg_done.emit("closed")
    assert cancel_done == []


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_photos_tab_order_and_on_tab_changed(tmp_path):
    from phonelink.state.models import PhotoItem
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUiPhotos")
    tab_changes: list[str] = []
    win = MainWindow(
        application=app,
        on_quick_toggle=lambda _t, _v: None,
        on_media_action=lambda _a, _p: None,
        on_dismiss_notification=lambda _k: None,
        on_reply_notification=lambda _k, _t: None,
        on_clear_all_notifications=lambda: None,
        on_open_filter=lambda: None,
        on_open_pairing=lambda: None,
        on_tab_changed=tab_changes.append,
    )

    pages = win._view_stack.get_pages()
    page_names = [pages.get_item(i).get_name() for i in range(pages.get_n_items())]
    assert page_names == ["notifications", "screen", "photos", "messages", "calls", "files", "device"]
    assert not hasattr(win, "_view_switcher")

    photos_page = win._view_stack.get_page(win._photos_view)
    assert photos_page.get_name() == "photos"
    assert photos_page.get_title() == "Photos"
    assert photos_page.get_icon_name() == "folder-pictures-symbolic"

    win._view_stack.set_visible_child_name("photos")
    _drain_events()
    assert win.visible_tab_name == "photos"
    assert "photos" in tab_changes

    photo = PhotoItem(
        photo_id="mw-1",
        filename="mw.png",
        mime_type="image/png",
        size_bytes=len(VALID_1X1_PNG),
        width=1,
        height=1,
        date_taken_ms=1_733_068_000_000,
    )
    win.set_connection_status(True, "Xiaomi 12")
    win.set_photos([photo], permission_granted=True, partial_access=False, has_more=False)
    assert win._photos_view._stack.get_visible_child_name() == "grid"
    win.update_photo_thumbnail("mw-1", VALID_1X1_PNG)
    assert win._photos_view._tiles["mw-1"].picture.get_paintable() is not None

    dlg = win.open_photo_lightbox(photo, local_path=None, thumb_bytes=VALID_1X1_PNG)
    assert dlg._preview_state == "loading"
    png_file = tmp_path / "mw.png"
    png_file.write_bytes(VALID_1X1_PNG)
    win.on_photo_download_ready("mw-1", png_file)
    assert dlg._preview_state == "full"
    dlg.close()

    win.destroy()


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_messages_view_states_markup_sim_group_and_callbacks():
    from phonelink.state.models import (
        MMS_PLACEHOLDER_TEXT,
        ContactEntry,
        SmsMessage,
        SmsSimInfo,
        SmsThread,
    )
    from phonelink.ui.messages_view import (
        GROUP_MMS_READONLY_TEXT,
        MessagesView,
        format_sms_sim_label,
        format_sms_status_label,
    )

    sim1 = SmsSimInfo(sub_id=1, display_name="Work SIM", slot_index=0, is_default=True)
    sim2 = SmsSimInfo(sub_id=2, display_name="Personal SIM", slot_index=1, is_default=False)
    assert format_sms_sim_label(sim1) == "Work SIM"
    assert format_sms_sim_label(SmsSimInfo(sub_id=3, display_name="", slot_index=1, is_default=False)) == "SIM 2"

    assert format_sms_status_label(
        SmsMessage("m1", "1", "incoming", "hi", 1000, False, "received", 1)
    ) == ""
    assert format_sms_status_label(
        SmsMessage("m2", "1", "outgoing", "hi", 1000, False, "sending", 1)
    ) == "Sending…"
    assert format_sms_status_label(
        SmsMessage("m3", "1", "outgoing", "hi", 1000, False, "sent", 1)
    ) == "Sent"
    assert format_sms_status_label(
        SmsMessage("m4", "1", "outgoing", "hi", 1000, False, "delivered", 1)
    ) == "Delivered"
    assert format_sms_status_label(
        SmsMessage("m5", "1", "outgoing", "hi", 1000, False, "failed", 1, error="no_service")
    ) == "Failed: no_service"

    refreshed: list[bool] = []
    loaded_more_threads: list[bool] = []
    selected_threads: list[str] = []
    loaded_more_messages: list[str] = []
    sent_sms: list[tuple[str, str, int]] = []
    searched_contacts: list[str] = []

    view = MessagesView(
        on_refresh=lambda: refreshed.append(True),
        on_load_more_threads=lambda: loaded_more_threads.append(True),
        on_select_thread=selected_threads.append,
        on_load_more_messages=loaded_more_messages.append,
        on_send_sms=lambda addr, body, sub_id: sent_sms.append((addr, body, sub_id)),
        on_search_contacts=searched_contacts.append,
    )

    # Initial disconnected state.
    assert view._stack.get_visible_child_name() == "disconnected"
    assert view.active_thread_id is None

    # Connected without SMS permission shows generic sideloaded Restricted Settings guidance.
    view.set_connection_status(True, "Xiaomi 12")
    view.set_threads([], sims=[], permission_granted=False, has_more=False)
    assert view._stack.get_visible_child_name() == "permission"
    perm_desc = view._permission_page.get_description()
    assert "HyperOS 3" not in perm_desc
    assert "Allow restricted settings" in perm_desc
    assert "Send SMS" in perm_desc

    # Connected with permission and no threads shows empty state.
    view.set_threads([], sims=[], permission_granted=True, has_more=False)
    assert view._stack.get_visible_child_name() == "empty"
    assert view._load_more_threads_button.get_visible() is False

    # Load threads (0 SIMs -> SIM selector hidden).
    t1 = SmsThread(
        thread_id="10",
        address="+15551234567",
        display_name="Alice & <Bob>",
        snippet="Hello & <world>",
        timestamp_ms=int(time.time() * 1000) - 60_000,
        is_mms=False,
        is_group=False,
        unread_hint=True,
        sub_id=1,
    )
    t_group = SmsThread(
        thread_id="20",
        address="+15551112222,+15553334444",
        display_name="Team & <Ops>",
        snippet="",
        timestamp_ms=int(time.time() * 1000) - 120_000,
        is_mms=True,
        is_group=True,
        unread_hint=False,
        sub_id=1,
    )
    view.set_threads([t1, t_group], sims=[], permission_granted=True, has_more=True)
    assert view._stack.get_visible_child_name() == "messages"
    assert view._sim_dropdown.get_visible() is False
    assert view._load_more_threads_button.get_visible() is True

    # Markup safety, unread dot, and MMS indicator on thread rows.
    rw1 = view._thread_row_widgets["10"]
    assert rw1.name_label.get_use_markup() is False
    assert rw1.name_label.get_label() == "Alice & <Bob>"
    assert rw1.snippet_label.get_use_markup() is False
    assert rw1.snippet_label.get_label() == "Hello & <world>"
    assert rw1.unread_dot.get_visible() is True
    assert rw1.mms_badge.get_visible() is False

    rw_grp = view._thread_row_widgets["20"]
    assert rw_grp.unread_dot.get_visible() is False
    assert rw_grp.mms_badge.get_visible() is True
    assert rw_grp.snippet_label.get_label() == MMS_PLACEHOLDER_TEXT

    # Load More threads callback.
    view._load_more_threads_button.emit("clicked")
    assert loaded_more_threads == [True]

    # 1 SIM -> SIM dropdown still hidden, sends that SIM's sub_id.
    view.set_threads([t1, t_group], sims=[sim1], permission_granted=True, has_more=False)
    assert view._sim_dropdown.get_visible() is False
    assert view._load_more_threads_button.get_visible() is False

    view.select_and_focus_thread("10")
    assert view.active_thread_id == "10"
    assert "10" in selected_threads
    assert view._header_title_label.get_use_markup() is False
    assert view._header_title_label.get_label() == "Alice & <Bob>"
    assert view._group_readonly_label.get_visible() is False
    assert view._composer_entry.get_sensitive() is True
    assert view._send_button.get_sensitive() is True

    # Populate messages with markup-sensitive text and statuses + Load More.
    msgs = [
        SmsMessage("1", "10", "incoming", "R&D <test> 🍜", 1_733_068_700_000, False, "received", 1),
        SmsMessage("2", "10", "outgoing", "On it", 1_733_068_710_000, False, "sending", 1),
        SmsMessage("3", "10", "outgoing", "Sent ok", 1_733_068_720_000, False, "sent", 1),
        SmsMessage("4", "10", "outgoing", "Done", 1_733_068_730_000, False, "delivered", 1),
        SmsMessage("5", "10", "outgoing", "Oops", 1_733_068_740_000, False, "failed", 1, error="no_service"),
        SmsMessage("6", "10", "incoming", "", 1_733_068_750_000, True, "received", 1),
    ]
    view.set_messages("10", msgs, has_more=True)
    assert view._load_more_messages_button.get_visible() is True
    assert len(view._message_bubbles) == 6
    assert view._message_bubbles[0].body_label.get_use_markup() is False
    assert view._message_bubbles[0].body_label.get_label() == "R&D <test> 🍜"
    assert "Sending…" in view._message_bubbles[1].meta_label.get_label()
    assert "Sent" in view._message_bubbles[2].meta_label.get_label()
    assert "Delivered" in view._message_bubbles[3].meta_label.get_label()
    assert "Failed: no_service" in view._message_bubbles[4].meta_label.get_label()
    assert view._message_bubbles[5].body_label.get_label() == MMS_PLACEHOLDER_TEXT

    view._load_more_messages_button.emit("clicked")
    assert loaded_more_messages == ["10"]

    # Send SMS with 1 SIM -> sub_id=1.
    view._composer_entry.set_text("Reply 1")
    view._send_button.emit("clicked")
    assert sent_sms == [("+15551234567", "Reply 1", 1)]
    assert view._composer_entry.get_text() == ""

    # 2 SIMs -> SIM dropdown visible and selected sub_id is passed to on_send_sms.
    view.set_threads([t1, t_group], sims=[sim1, sim2], permission_granted=True, has_more=False)
    assert view._sim_dropdown.get_visible() is True
    view._sim_dropdown.set_selected(1)
    view._composer_entry.set_text("Reply via SIM 2")
    view._send_button.emit("clicked")
    assert sent_sms[-1] == ("+15551234567", "Reply via SIM 2", 2)

    # Selecting group MMS thread disables composer & Send and shows exact read-only label.
    view.select_and_focus_thread("20")
    assert view.active_thread_id == "20"
    assert view._composer_entry.get_sensitive() is False
    assert view._send_button.get_sensitive() is False
    assert view._group_readonly_label.get_visible() is True
    assert view._group_readonly_label.get_use_markup() is False
    assert view._group_readonly_label.get_label() == GROUP_MMS_READONLY_TEXT
    assert GROUP_MMS_READONLY_TEXT == "Group MMS is read-only — reply on phone"

    # Defensive send while group thread is active does not invoke callback.
    sent_count = len(sent_sms)
    view._composer_entry.set_text("Should not send")
    view._send_button.emit("clicked")
    assert len(sent_sms) == sent_count

    # Contact search & new message flow.
    view._search_entry.set_text("Alice")
    view._search_entry.emit("search-changed")
    _drain_events()
    assert "Alice" in searched_contacts
    view.set_contacts(
        [ContactEntry("c-1", "Alice & <Work>", "+15559998888", "Mobile")],
        permission_granted=True,
    )
    assert view._contacts_box.get_visible() is True
    contact_row = view._contacts_list.get_first_child()
    assert contact_row is not None
    assert contact_row.get_use_markup() is False
    assert view._composer_entry.get_max_length() == 2_000
    search_delegate = view._search_entry.get_delegate()
    assert search_delegate is not None
    assert search_delegate.get_max_length() == 128
    view.start_new_message("+15559998888", "Alice & <Work>")
    assert view._group_readonly_label.get_visible() is False
    assert view._composer_entry.get_sensitive() is True
    assert view._send_button.get_sensitive() is True
    assert view._header_title_label.get_label() == "Alice & <Work>"
    assert view.active_thread_id == "new:+15559998888"

    view._composer_entry.set_text("Hi Alice!")
    view._send_button.emit("clicked")
    assert sent_sms[-1] == ("+15559998888", "Hi Alice!", 2)

    # Refresh button callback.
    view._refresh_button.emit("clicked")
    assert refreshed == [True]

    # Disconnecting switches back to disconnected page and clears stale bubbles/contacts/active thread.
    view.set_connection_status(False, "Xiaomi 12")
    assert view._stack.get_visible_child_name() == "disconnected"
    assert view.active_thread_id is None
    assert view._message_bubbles == []
    assert view._contacts_permission_label.get_visible() is False
    assert view._contacts_box.get_visible() is False

    # Stale contacts permission hint must stay hidden when disconnected or search query is empty.
    view.set_contacts([], permission_granted=False)
    assert view._contacts_permission_label.get_visible() is False
    assert view._contacts_box.get_visible() is False
    view.set_connection_status(True, "Xiaomi 12")
    view._search_entry.set_text("")
    view.set_contacts([], permission_granted=False)
    assert view._contacts_permission_label.get_visible() is False
    assert view._contacts_box.get_visible() is False


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_messages_tab_order_and_forwarding():
    from phonelink.state.models import ContactEntry, SmsMessage, SmsSimInfo, SmsThread
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUiMessages")
    selected: list[str] = []
    sent: list[tuple[str, str, int]] = []
    searched: list[str] = []

    win = MainWindow(
        application=app,
        on_quick_toggle=lambda _t, _v: None,
        on_media_action=lambda _a, _p: None,
        on_dismiss_notification=lambda _k: None,
        on_reply_notification=lambda _k, _t: None,
        on_clear_all_notifications=lambda: None,
        on_open_filter=lambda: None,
        on_open_pairing=lambda: None,
        on_sms_select_thread=selected.append,
        on_send_sms=lambda a, b, s: sent.append((a, b, s)),
        on_search_contacts=searched.append,
    )

    pages = win._view_stack.get_pages()
    page_names = [pages.get_item(i).get_name() for i in range(pages.get_n_items())]
    assert page_names == ["notifications", "screen", "photos", "messages", "calls", "files", "device"]

    messages_page = win._view_stack.get_page(win._messages_view)
    assert messages_page.get_name() == "messages"
    assert messages_page.get_title() == "Messages"
    assert messages_page.get_icon_name() == "mail-unread-symbolic"
    assert not hasattr(win, "_view_switcher")

    win.set_connection_status(True, "Xiaomi 12")
    thread = SmsThread(
        thread_id="42",
        address="+15550001111",
        display_name="Bob",
        snippet="Hey",
        timestamp_ms=1_733_068_795_000,
        is_mms=False,
        is_group=False,
        unread_hint=True,
        sub_id=1,
    )
    sim = SmsSimInfo(sub_id=1, display_name="SIM 1", slot_index=0, is_default=True)
    win.set_sms_threads([thread], sims=[sim], permission_granted=True, has_more=False)
    win.select_and_focus_sms_thread("42")
    assert win.active_sms_thread_id == "42"
    assert "42" in selected

    msg = SmsMessage("1", "42", "incoming", "Hey!", 1_733_068_795_000, False, "received", 1)
    win.set_sms_messages("42", [msg], has_more=False)
    assert len(win._messages_view._message_bubbles) == 1

    win.set_contacts(
        [ContactEntry("c1", "Carol", "+15552223333", "Home")],
        permission_granted=True,
    )

    win._messages_view._composer_entry.set_text("Hello Bob")
    win._messages_view._send_button.emit("clicked")
    assert sent == [("+15550001111", "Hello Bob", 1)]

    win.set_connection_status(False, "Xiaomi 12", has_paired_devices=True)
    assert win._messages_view._stack.get_visible_child_name() == "disconnected"

    win.destroy()


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_calls_view_states_markup_dtmf_gating_bt_pill_and_sim_selector():
    from phonelink.calls.bluetooth_hfp import HfpAudioStatus
    from phonelink.state.models import (
        CallLogEntry,
        CallState,
        ContactEntry,
        SmsSimInfo,
    )
    from phonelink.ui.calls_view import (
        DTMF_HINT_SUPPORTED,
        DTMF_HINT_UNAVAILABLE,
        CallsView,
        format_bt_audio_detail,
        format_call_display_name,
        format_call_duration,
    )

    assert format_call_duration(0) == "00:00"
    assert format_call_duration(65) == "01:05"
    assert format_call_duration(3723) == "1:02:03"
    assert format_call_display_name(
        CallState("active", "c1", "", "", "incoming", 1000, False, False)
    ) == "Ongoing Call"
    assert format_call_display_name(
        CallState("ringing", "c2", "", "", "incoming", 0, False, False)
    ) == "Unknown Caller"
    assert format_call_display_name(
        CallState("ringing", "c3", "+15551234567", "Alice & <Bob>", "incoming", 0, False, False)
    ) == "Alice & <Bob>"
    assert format_bt_audio_detail(HfpAudioStatus()) == "Audio on phone"
    assert (
        format_bt_audio_detail(
            HfpAudioStatus(bt_connected=True, hfp_available=True, sco_active=True, device_name="Xiaomi 12")
        )
        == "BT Audio Active (Xiaomi 12)"
    )

    refreshed: list[bool] = []
    loaded_more: list[bool] = []
    call_actions: list[tuple[str, str, str, int]] = []
    dtmf_sent: list[str] = []
    searched_contacts: list[str] = []

    view = CallsView(
        on_refresh=lambda: refreshed.append(True),
        on_load_more_call_log=lambda: loaded_more.append(True),
        on_call_action=lambda a, n, d, s: call_actions.append((a, n, d, s)),
        on_send_dtmf=dtmf_sent.append,
        on_search_contacts=searched_contacts.append,
    )

    # Disconnected state initially.
    assert view._stack.get_visible_child_name() == "disconnected"
    assert view._call_banner.get_visible() is False

    # Connected without Call Log permission shows generic sideloaded Restricted Settings guidance.
    view.set_connection_status(True, "Xiaomi 12")
    assert view._stack.get_visible_child_name() == "calls"
    view.set_call_log([], permission_granted=False, has_more=False)
    assert view._log_stack.get_visible_child_name() == "permission"
    perm_desc = view._permission_page.get_description()
    assert "HyperOS 3" not in perm_desc
    assert "Allow restricted settings" in perm_desc

    # Empty call log state.
    view.set_call_log([], permission_granted=True, has_more=False)
    assert view._log_stack.get_visible_child_name() == "empty"
    assert view._load_more_button.get_visible() is False

    # Populated call log with markup-unsafe caller name + blank number + Load More.
    entries = [
        CallLogEntry("1", "+15551234567", "Alice & <Bob>", "incoming", 1_733_068_700_000, 125, 1),
        CallLogEntry("2", "+15559876543", "", "missed", 1_733_068_600_000, 0, 2),
        CallLogEntry("3", "   ", "Private Caller", "incoming", 1_733_068_500_000, 30, 1),
    ]
    view.set_call_log(entries, permission_granted=True, has_more=True)
    assert view._log_stack.get_visible_child_name() == "list"
    assert view._load_more_button.get_visible() is True
    assert view._call_log_buttons["1"].get_sensitive() is True
    assert view._call_log_buttons["3"].get_sensitive() is False
    row1 = view._call_log_rows["1"]
    assert row1.get_use_markup() is False
    assert row1.get_title() == "Alice & <Bob>"
    assert "Incoming" in row1.get_subtitle()
    assert "02:05" in row1.get_subtitle()
    view._load_more_button.emit("clicked")
    assert loaded_more == [True]

    # SearchEntry max length must be set via get_delegate().
    search_delegate = view._search_entry.get_delegate()
    assert search_delegate is not None
    assert search_delegate.get_max_length() == 128

    # Contact search markup safety.
    view._search_entry.set_text("Alice")
    view._search_entry.emit("search-changed")
    _drain_events()
    assert "Alice" in searched_contacts
    view.set_contacts(
        [ContactEntry("c-1", "Alice & <Work>", "+15551112222", "Mobile")],
        permission_granted=True,
    )
    assert view._contacts_box.get_visible() is True
    contact_row = view._contacts_list.get_first_child()
    assert contact_row is not None
    assert contact_row.get_use_markup() is False

    # Adaptive SIM selector: hidden with <= 1 SIM, visible with 2 SIMs.
    sim1 = SmsSimInfo(sub_id=1, display_name="Work SIM", slot_index=0, is_default=True)
    sim2 = SmsSimInfo(sub_id=2, display_name="Personal SIM", slot_index=1, is_default=False)
    view.set_sims([])
    assert view._sim_dropdown.get_visible() is False
    view.set_sims([sim1])
    assert view._sim_dropdown.get_visible() is False
    view.set_sims([sim1, sim2])
    assert view._sim_dropdown.get_visible() is True
    view._sim_dropdown.set_selected(1)

    # Idle dialpad mode appends digits and Call button emits dial with selected SIM sub_id.
    view._keypad_buttons["5"].emit("clicked")
    view._keypad_buttons["*"].emit("clicked")
    view._keypad_buttons["#"].emit("clicked")
    assert view._dial_entry.get_text() == "5*#"
    assert dtmf_sent == []
    view._call_button.emit("clicked")
    assert call_actions[-1] == ("dial", "5*#", "", 2)

    # Call back from call log row.
    view._call_log_buttons["1"].emit("clicked")
    assert call_actions[-1] == ("dial", "+15551234567", "", 2)

    # BT Audio pill transitions: Audio on phone -> BT Audio Connected -> BT Audio Active.
    view.set_bt_hfp_status(HfpAudioStatus())
    assert view._bt_audio_pill.get_label() == "Audio on phone"
    assert view._bt_audio_pill.get_use_markup() is False
    hfp_connected = HfpAudioStatus(
        bt_connected=True,
        hfp_available=True,
        sco_active=False,
        dtmf_supported=True,
        device_name="Xiaomi 12",
    )
    view.set_bt_hfp_status(hfp_connected)
    assert view._bt_audio_pill.get_label() == "BT Audio Connected"
    hfp_active = HfpAudioStatus(
        bt_connected=True,
        hfp_available=True,
        sco_active=True,
        dtmf_supported=True,
        device_name="Xiaomi 12",
    )
    view.set_bt_hfp_status(hfp_active)
    assert view._bt_audio_pill.get_label() == "BT Audio Active"

    # Ringing banner shows Answer/Decline and markup-safe caller name.
    view.set_call_state(
        CallState("ringing", "c-r", "+15551234567", "Alice & <Bob>", "incoming", 0, False, True)
    )
    assert view._call_banner.get_visible() is True
    assert view._banner_caller_label.get_use_markup() is False
    assert view._banner_caller_label.get_label() == "Alice & <Bob>"
    assert view._banner_ringing_actions.get_visible() is True
    assert view._banner_active_actions.get_visible() is False
    view._banner_answer_button.emit("clicked")
    view._banner_decline_button.emit("clicked")
    assert call_actions[-2:] == [
        ("answer", "", "", -1),
        ("decline", "", "", -1),
    ]

    # Active call with hidden number & name shows "Ongoing Call".
    # With dtmf_supported=True, keypad stays sensitive and fires on_send_dtmf.
    now_ms = int(time.time() * 1000) - 5_000
    view.set_call_state(
        CallState("active", "c-a", "", "", "incoming", now_ms, False, True)
    )
    assert view._banner_caller_label.get_label() == "Ongoing Call"
    assert view._banner_ringing_actions.get_visible() is False
    assert view._banner_active_actions.get_visible() is True
    assert view._banner_mute_button.get_label() == "Mute"
    assert view._keypad_hint_label.get_label() == DTMF_HINT_SUPPORTED
    assert view._keypad_buttons["7"].get_sensitive() is True
    view._keypad_buttons["7"].emit("clicked")
    assert dtmf_sent == ["7"]

    # Active call with dtmf_supported=False disables keypad and shows HFP hint.
    view.set_bt_hfp_status(HfpAudioStatus())
    assert view._bt_audio_pill.get_label() == "Audio on phone"
    assert view._keypad_hint_label.get_label() == DTMF_HINT_UNAVAILABLE
    assert all(not btn.get_sensitive() for btn in view._keypad_buttons.values())

    # Muted state toggles button label to Unmute and emits unmute action.
    view.set_call_state(
        CallState("active", "c-a", "", "", "incoming", now_ms, True, False)
    )
    assert view._banner_mute_button.get_label() == "Unmute"
    view._banner_mute_button.emit("clicked")
    view._banner_hangup_button.emit("clicked")
    assert call_actions[-2:] == [
        ("unmute", "", "", -1),
        ("hangup", "", "", -1),
    ]

    # Call-log callback buttons track connection transitions while keeping blank numbers disabled.
    view.set_connection_status(False, "Xiaomi 12")
    assert view._call_log_buttons["1"].get_sensitive() is False
    assert view._call_log_buttons["3"].get_sensitive() is False
    view.set_connection_status(True, "Xiaomi 12")
    assert view._call_log_buttons["1"].get_sensitive() is True
    assert view._call_log_buttons["3"].get_sensitive() is False

    # Refresh button callback and timer cleanup.
    view._refresh_button.emit("clicked")
    assert refreshed == [True]
    view.stop_timers()
    assert view._duration_timer_id is None


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_calls_tab_global_call_bar_and_bt_audio_row():
    from phonelink.calls.bluetooth_hfp import HfpAudioStatus
    from phonelink.state.models import CallLogEntry, CallState, ContactEntry, SmsSimInfo
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUiCalls")
    call_actions: list[tuple[str, str, str, int]] = []
    dtmf_sent: list[str] = []

    win = MainWindow(
        application=app,
        on_quick_toggle=lambda _t, _v: None,
        on_media_action=lambda _a, _p: None,
        on_dismiss_notification=lambda _k: None,
        on_reply_notification=lambda _k, _t: None,
        on_clear_all_notifications=lambda: None,
        on_open_filter=lambda: None,
        on_open_pairing=lambda: None,
        on_call_action=lambda a, n, d, s: call_actions.append((a, n, d, s)),
        on_send_dtmf=dtmf_sent.append,
    )

    pages = win._view_stack.get_pages()
    page_names = [pages.get_item(i).get_name() for i in range(pages.get_n_items())]
    assert page_names == ["notifications", "screen", "photos", "messages", "calls", "files", "device"]

    calls_page = win._view_stack.get_page(win._calls_view)
    assert calls_page.get_name() == "calls"
    assert calls_page.get_title() == "Calls"
    assert calls_page.get_icon_name() == "call-start-symbolic"
    assert not hasattr(win, "_view_switcher")

    # Device tab Bluetooth Call Audio row disables markup.
    assert win._summary_bt_audio_row.get_title() == "Bluetooth Call Audio"
    assert win._summary_bt_audio_row.get_use_markup() is False
    assert win._summary_bt_audio_row.get_subtitle() == "Audio on phone"

    # Global call bar hidden while idle.
    assert win._global_call_bar.get_visible() is False

    # Switch to a different tab and trigger ringing call -> global bar visible across all tabs.
    win._view_stack.set_visible_child_name("files")
    win.set_connection_status(True, "Xiaomi 12")
    win.set_bt_hfp_status(
        HfpAudioStatus(
            bt_connected=True,
            hfp_available=True,
            sco_active=True,
            dtmf_supported=True,
            device_name="Xiaomi 12 & <BT>",
        )
    )
    assert win._summary_bt_audio_row.get_subtitle() == "BT Audio Active (Xiaomi 12 & <BT>)"

    win.set_call_state(
        CallState("ringing", "c-1", "+15551234567", "Alice & <Bob>", "incoming", 0, False, True)
    )
    assert win._global_call_bar.get_visible() is True
    assert win._global_call_caller_label.get_use_markup() is False
    assert win._global_call_caller_label.get_label() == "Alice & <Bob>"
    assert win._global_call_bt_pill.get_label() == "BT Audio Active"
    assert win._global_call_ringing_box.get_visible() is True
    assert win._global_call_active_box.get_visible() is False

    # Open Calls button switches to calls tab.
    win._global_call_open_button.emit("clicked")
    assert win.visible_tab_name == "calls"

    win._global_call_answer_button.emit("clicked")
    win._global_call_decline_button.emit("clicked")
    assert call_actions == [
        ("answer", "", "", -1),
        ("decline", "", "", -1),
    ]

    # Forwarding setters work cleanly.
    win.set_calls_sims([SmsSimInfo(1, "SIM 1", 0, True)])
    win.set_call_log(
        [CallLogEntry("1", "+15551234567", "Alice", "incoming", 1_733_068_700_000, 60, 1)],
        permission_granted=True,
        has_more=False,
    )
    win.set_calls_contacts(
        [ContactEntry("c1", "Carol", "+15552223333", "Home")],
        permission_granted=True,
    )

    # Active call starts timer; disconnecting without explicit idle hides bar & stops timers.
    now_ms = int(time.time() * 1000) - 5_000
    win.set_call_state(
        CallState("active", "c-1", "+15551234567", "Alice", "incoming", now_ms, False, True)
    )
    assert win._global_call_bar.get_visible() is True
    assert win._call_duration_timer_id is not None
    win.set_connection_status(False, "Xiaomi 12", has_paired_devices=True)
    assert win._global_call_bar.get_visible() is False
    assert win._call_duration_timer_id is None
    assert win._calls_view._duration_timer_id is None

    # Reconnecting restores visibility only while state != idle; idle hides bar.
    win.set_connection_status(True, "Xiaomi 12")
    assert win._global_call_bar.get_visible() is True
    assert win._call_duration_timer_id is not None
    win.set_call_state(CallState.idle())
    assert win._global_call_bar.get_visible() is False
    win.stop_timers()
    assert win._call_duration_timer_id is None
    assert win._calls_view._duration_timer_id is None

    # MainWindow uses unrealize (not removed GTK4 destroy signal) for timer cleanup.
    win.set_call_state(
        CallState("active", "c-2", "+15551234567", "Alice", "incoming", now_ms, False, True)
    )
    assert win._call_duration_timer_id is not None
    win.present()
    _drain_events()
    win.destroy()
    assert win._call_duration_timer_id is None
    assert win._calls_view._duration_timer_id is None


@pytest.mark.skipif(not _gtk_available(), reason="GTK4 display unavailable")
def test_main_window_unified_sidebar_rail_popover_and_badges():
    from phonelink.ui.main_window import MainWindow

    app = Adw.Application(application_id="dev.phonelink.TestUiSidebar")
    toggles: list[tuple[str, str]] = []
    sent_clips: list[bool] = []
    tab_changes: list[str] = []

    win = MainWindow(
        application=app,
        on_quick_toggle=lambda t, v: toggles.append((t, v)),
        on_media_action=lambda _a, _p: None,
        on_dismiss_notification=lambda _k: None,
        on_reply_notification=lambda _k, _t: None,
        on_clear_all_notifications=lambda: None,
        on_open_filter=lambda: None,
        on_open_pairing=lambda: None,
        on_send_clipboard=lambda: sent_clips.append(True),
        on_tab_changed=tab_changes.append,
    )

    # Zero top tabs and 7 ordered pages starting on notifications.
    assert not hasattr(win, "_view_switcher")
    pages = win._view_stack.get_pages()
    page_names = [pages.get_item(i).get_name() for i in range(pages.get_n_items())]
    assert page_names == [
        "notifications",
        "screen",
        "photos",
        "messages",
        "calls",
        "files",
        "device",
    ]
    assert win.visible_tab_name == "notifications"
    assert win._page_title_label.get_label() == "Notifications"
    assert win.sidebar_minimized is False
    assert win._sidebar_stack.get_visible_child_name() == "expanded"
    assert win._header_menu_button.get_visible() is False

    # Minimize switches to always-open 64px rail and reveals header menu button.
    win._collapse_sidebar_button.emit("clicked")
    assert win.sidebar_minimized is True
    assert win._sidebar_stack.get_visible_child_name() == "rail"
    assert win._header_menu_button.get_visible() is True

    # Expand restores 255px sidebar and hides header menu button.
    win._expand_sidebar_button.emit("clicked")
    assert win.sidebar_minimized is False
    assert win._sidebar_stack.get_visible_child_name() == "expanded"
    assert win._header_menu_button.get_visible() is False

    win.toggle_sidebar()
    assert win.sidebar_minimized is True
    win.set_sidebar_minimized(False)
    assert win.sidebar_minimized is False

    # Rail navigation buttons sync view stack, header title, and active CSS class.
    win._rail_nav_buttons["messages"].emit("clicked")
    _drain_events()
    assert win.visible_tab_name == "messages"
    assert win._page_title_label.get_label() == "Messages"
    assert win._rail_nav_buttons["messages"].has_css_class("suggested-action")
    assert not win._rail_nav_buttons["notifications"].has_css_class("suggested-action")

    # Unknown tab names are ignored safely.
    win.set_visible_tab("nonexistent")
    assert win.visible_tab_name == "messages"

    # Rail quick controls popover stays synced with expanded controls without echo loops.
    win.set_connection_status(True, "Pixel & Phone <Test>")
    assert win._rail_device_label.get_use_markup() is False
    assert win._rail_device_label.get_label() == "Pixel & Phone <Test>"
    assert win._rail_dnd_button.get_sensitive() is True
    assert win._rail_ringer_button.get_sensitive() is True
    assert win._rail_send_clipboard_button.get_sensitive() is True

    win.set_device_status(
        DeviceStatus(
            battery_pct=72,
            charging=False,
            wifi_connected=True,
            wifi_ssid="Studio",
            wifi_signal=4,
            dnd_enabled=True,
            ringer_mode="vibrate",
            dnd_access=True,
        )
    )
    _drain_events()
    assert toggles == []
    assert win._rail_battery_label.get_label() == "72%"
    assert win._rail_dnd_button.get_active() is True
    assert win._rail_ringer_label.get_label() == "Vibrate"

    win._rail_dnd_button.set_active(False)
    _drain_events()
    assert toggles == [("dnd", "off")]
    assert win._dnd_button.get_active() is False

    win._rail_ringer_button.emit("clicked")
    win._rail_send_clipboard_button.emit("clicked")
    assert toggles[-1] == ("ringer", "silent")
    assert sent_clips == [True]

    # Disconnecting disables rail quick controls too.
    win.set_connection_status(False, "Pixel & Phone <Test>", has_paired_devices=True)
    assert win._rail_dnd_button.get_sensitive() is False
    assert win._rail_ringer_button.get_sensitive() is False
    assert win._rail_send_clipboard_button.get_sensitive() is False

    # Notification badges track live count on both expanded sidebar and rail.
    win.set_connection_status(True, "Pixel & Phone <Test>")
    items = [
        NotificationItem(
            key=f"n-{i}",
            package_name="com.whatsapp",
            app_name="WhatsApp",
            title="Alice",
            body="Ping",
            post_time=int(time.time() * 1000),
            clearable=True,
            ongoing=False,
            can_reply=(i == 0),
            reply_label="Reply",
        )
        for i in range(2)
    ]
    win.set_notifications(items, lambda _pkg: None, connected=True)
    assert win._notif_count_badge.get_visible() is True
    assert win._notif_count_badge.get_label() == "2"
    assert win._rail_notif_badge.get_visible() is True
    assert win._rail_notif_badge.get_label() == "2"

    # focus_notification_reply switches from messages -> notifications first.
    assert win.visible_tab_name == "messages"
    assert win.focus_notification_reply("n-0") is True
    assert win.visible_tab_name == "notifications"
    assert win._page_title_label.get_label() == "Notifications"

    # Clearing / disconnecting hides badges.
    win.set_notifications([], lambda _pkg: None, connected=False)
    assert win._notif_count_badge.get_visible() is False
    assert win._rail_notif_badge.get_visible() is False

    win.destroy()

