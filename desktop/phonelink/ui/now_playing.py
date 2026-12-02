"""GTK4 Now Playing media bar widget."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gtk, Pango

from phonelink.state.models import MediaMetadata


class NowPlayingBar(Gtk.Revealer):
    """Collapsible Now Playing media controller shown at the top of the sidebar."""

    def __init__(self, on_action: Callable[[str, str], None]) -> None:
        super().__init__()
        self._on_action = on_action
        self._current_package = ""

        self.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.set_reveal_child(False)

        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        outer.add_css_class("card")
        outer.set_margin_top(8)
        outer.set_margin_bottom(4)
        outer.set_margin_start(8)
        outer.set_margin_end(8)

        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        inner.set_margin_top(10)
        inner.set_margin_bottom(10)
        inner.set_margin_start(12)
        inner.set_margin_end(8)
        inner.set_hexpand(True)
        outer.append(inner)

        music_icon = Gtk.Image.new_from_icon_name("audio-x-generic-symbolic")
        music_icon.set_pixel_size(24)
        music_icon.set_valign(Gtk.Align.CENTER)
        inner.append(music_icon)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_box.set_hexpand(True)
        text_box.set_valign(Gtk.Align.CENTER)

        self.title_label = Gtk.Label(label="")
        self.title_label.add_css_class("heading")
        self.title_label.set_xalign(0.0)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        text_box.append(self.title_label)

        self.subtitle_label = Gtk.Label(label="")
        self.subtitle_label.add_css_class("dim-label")
        self.subtitle_label.add_css_class("caption")
        self.subtitle_label.set_xalign(0.0)
        self.subtitle_label.set_ellipsize(Pango.EllipsizeMode.END)
        text_box.append(self.subtitle_label)

        inner.append(text_box)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        controls.set_valign(Gtk.Align.CENTER)

        self.prev_button = Gtk.Button(
            icon_name="media-skip-backward-symbolic",
            tooltip_text="Previous",
        )
        self.prev_button.add_css_class("flat")
        self.prev_button.connect(
            "clicked",
            lambda _btn: self._on_action("previous", self._current_package),
        )
        controls.append(self.prev_button)

        self.play_pause_button = Gtk.Button(
            icon_name="media-playback-start-symbolic",
            tooltip_text="Play / Pause",
        )
        self.play_pause_button.add_css_class("flat")
        self.play_pause_button.connect(
            "clicked",
            lambda _btn: self._on_action("play_pause", self._current_package),
        )
        controls.append(self.play_pause_button)

        self.next_button = Gtk.Button(
            icon_name="media-skip-forward-symbolic",
            tooltip_text="Next",
        )
        self.next_button.add_css_class("flat")
        self.next_button.connect(
            "clicked",
            lambda _btn: self._on_action("next", self._current_package),
        )
        controls.append(self.next_button)

        inner.append(controls)
        self.set_child(outer)

    def update_media(self, media: MediaMetadata) -> None:
        """Reveal or hide the bar and refresh track metadata and control sensitivities."""
        self._current_package = media.package_name
        active = bool(media.active)
        self.set_reveal_child(active)

        title = media.title or media.app_name or "Media Playing"
        subtitle_parts = [part for part in (media.artist, media.app_name) if part]
        subtitle = " · ".join(subtitle_parts)

        self.title_label.set_label(title)
        self.subtitle_label.set_label(subtitle)
        self.subtitle_label.set_visible(bool(subtitle))

        is_playing = media.playback_state in ("playing", "buffering")
        self.play_pause_button.set_icon_name(
            "media-playback-pause-symbolic" if is_playing else "media-playback-start-symbolic"
        )

        self.prev_button.set_sensitive(active and bool(media.can_previous))
        self.play_pause_button.set_sensitive(active and bool(media.can_play_pause))
        self.next_button.set_sensitive(active and bool(media.can_next))
