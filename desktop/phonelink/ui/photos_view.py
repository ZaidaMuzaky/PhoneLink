"""GTK4 / Libadwaita PhotosView gallery grid and PhotoLightboxDialog."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from phonelink.state.models import PHOTO_THUMB_MAX_BYTES, PHOTO_THUMB_MAX_IDS, PhotoItem

THUMB_JPEG_MAGIC = b"\xff\xd8\xff"
THUMB_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
THUMB_TILE_SIZE = 160
UNDECODABLE_PREVIEW_NOTE = "Preview unavailable for this format — use Save As or Open"


def validate_thumbnail_bytes(data: bytes | None) -> bool:
    """Return True iff `data` is a non-empty JPEG or PNG thumbnail within size limits."""
    if not isinstance(data, (bytes, bytearray)):
        return False
    size = len(data)
    if size < 1 or size > PHOTO_THUMB_MAX_BYTES:
        return False
    return data.startswith(THUMB_JPEG_MAGIC) or data.startswith(THUMB_PNG_MAGIC)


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


def format_photo_metadata(photo: PhotoItem) -> str:
    """Format plain-text metadata (filename, dimensions, file size) for display."""
    parts: list[str] = []
    if photo.filename:
        parts.append(photo.filename)
    if photo.width > 0 and photo.height > 0:
        parts.append(f"{photo.width}×{photo.height}")
    parts.append(_format_bytes(photo.size_bytes))
    return " · ".join(parts)


def _decode_thumbnail_texture(data: bytes | None) -> Gdk.Texture | None:
    """Safely decode validated JPEG/PNG thumbnail bytes into a `Gdk.Texture`."""
    if not validate_thumbnail_bytes(data):
        return None
    assert data is not None
    try:
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(bytes(data)))
    except (GLib.Error, Exception):
        return None


def build_drag_content_for_path(path: Path | None) -> Gdk.ContentProvider | None:
    """Build a `Gdk.FileList` content provider iff `path` is an existing local file."""
    if path is None:
        return None
    candidate = Path(path)
    if not candidate.is_file():
        return None
    gio_file = Gio.File.new_for_path(str(candidate))
    file_list = Gdk.FileList.new_from_list([gio_file])
    value = GObject.Value(Gdk.FileList, file_list)
    return Gdk.ContentProvider.new_for_value(value)


def _set_banner_use_markup_false(banner: Adw.Banner) -> None:
    if hasattr(banner, "set_use_markup"):
        banner.set_use_markup(False)


@dataclass
class _PhotoTile:
    photo: PhotoItem
    child: Gtk.FlowBoxChild
    picture: Gtk.Picture
    label: Gtk.Label
    motion_controller: Gtk.EventControllerMotion
    click_gesture: Gtk.GestureClick
    drag_source: Gtk.DragSource


class PhotoLightboxDialog(Adw.Dialog):
    """Modal lightbox dialog displaying a full-resolution photo or thumbnail fallback."""

    def __init__(
        self,
        photo: PhotoItem,
        local_path: Path | None = None,
        thumb_bytes: bytes | None = None,
        on_copy: Callable[[PhotoItem], None] | None = None,
        on_save: Callable[[PhotoItem], None] | None = None,
        on_cancel: Callable[[PhotoItem], None] | None = None,
    ) -> None:
        super().__init__()
        self._photo = photo
        self._local_path: Path | None = Path(local_path) if local_path is not None else None
        self._thumb_bytes: bytes | None = thumb_bytes
        self._on_copy = on_copy
        self._on_save = on_save
        self._on_cancel = on_cancel
        self._cancel_emitted = False
        self._preview_state = "loading"

        display_name = photo.filename or photo.photo_id
        self.set_title(display_name)
        self.set_content_width(720)
        self.set_content_height(600)

        toolbar_view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title_box.set_valign(Gtk.Align.CENTER)

        self._title_label = Gtk.Label(label=display_name)
        self._title_label.set_use_markup(False)
        self._title_label.add_css_class("heading")
        self._title_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self._title_label.set_max_width_chars(42)
        title_box.append(self._title_label)

        self._subtitle_label = Gtk.Label(label=format_photo_metadata(photo))
        self._subtitle_label.set_use_markup(False)
        self._subtitle_label.add_css_class("caption")
        self._subtitle_label.add_css_class("dim-label")
        self._subtitle_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._subtitle_label.set_max_width_chars(56)
        title_box.append(self._subtitle_label)

        header.set_title_widget(title_box)
        toolbar_view.add_top_bar(header)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content_box.set_margin_top(12)
        content_box.set_margin_bottom(12)
        content_box.set_margin_start(12)
        content_box.set_margin_end(12)
        content_box.set_hexpand(True)
        content_box.set_vexpand(True)

        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)

        self._picture = Gtk.Picture()
        self._picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._picture.set_can_shrink(True)
        self._picture.set_hexpand(True)
        self._picture.set_vexpand(True)
        self._stack.add_named(self._picture, "image")

        loading_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        loading_box.set_halign(Gtk.Align.CENTER)
        loading_box.set_valign(Gtk.Align.CENTER)

        self._spinner = Gtk.Spinner()
        self._spinner.set_size_request(32, 32)
        loading_box.append(self._spinner)

        loading_label = Gtk.Label(label="Downloading full-resolution photo…")
        loading_label.set_use_markup(False)
        loading_label.add_css_class("dim-label")
        loading_box.append(loading_label)

        self._cancel_button = Gtk.Button(label="Cancel")
        self._cancel_button.set_halign(Gtk.Align.CENTER)
        self._cancel_button.connect("clicked", self._on_cancel_clicked)
        loading_box.append(self._cancel_button)

        self._stack.add_named(loading_box, "loading")

        error_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        error_box.set_halign(Gtk.Align.CENTER)
        error_box.set_valign(Gtk.Align.CENTER)

        error_icon = Gtk.Image.new_from_icon_name("dialog-error-symbolic")
        error_icon.set_pixel_size(32)
        error_box.append(error_icon)

        self._error_label = Gtk.Label(label="")
        self._error_label.set_use_markup(False)
        self._error_label.set_wrap(True)
        self._error_label.set_justify(Gtk.Justification.CENTER)
        self._error_label.add_css_class("dim-label")
        error_box.append(self._error_label)

        self._stack.add_named(error_box, "error")

        content_box.append(self._stack)

        self._note_label = Gtk.Label(label="")
        self._note_label.set_use_markup(False)
        self._note_label.set_wrap(True)
        self._note_label.set_xalign(0.5)
        self._note_label.set_justify(Gtk.Justification.CENTER)
        self._note_label.add_css_class("caption")
        self._note_label.add_css_class("dim-label")
        self._note_label.set_visible(False)
        content_box.append(self._note_label)

        toolbar_view.set_content(content_box)

        action_bar = Gtk.ActionBar()

        self._copy_button = Gtk.Button(label="Copy Image")
        self._copy_button.set_sensitive(False)
        self._copy_button.connect("clicked", self._on_copy_clicked)
        action_bar.pack_start(self._copy_button)

        self._save_button = Gtk.Button(label="Save As…")
        self._save_button.add_css_class("suggested-action")
        self._save_button.set_sensitive(False)
        self._save_button.connect("clicked", self._on_save_clicked)
        action_bar.pack_end(self._save_button)

        self._open_button = Gtk.Button(label="Open")
        self._open_button.set_sensitive(False)
        self._open_button.connect("clicked", self._on_open_clicked)
        action_bar.pack_end(self._open_button)

        toolbar_view.add_bottom_bar(action_bar)
        self.set_child(toolbar_view)

        self.connect("closed", self._on_dialog_closed)
        self._apply_local_file()

    def _apply_local_file(self) -> None:
        if self._local_path is None:
            self._picture.set_paintable(None)
            self._note_label.set_text("")
            self._note_label.set_visible(False)
            self._cancel_button.set_visible(True)
            self._cancel_button.set_sensitive(True)
            self._copy_button.set_sensitive(False)
            self._save_button.set_sensitive(False)
            self._open_button.set_sensitive(False)
            self._spinner.start()
            self._stack.set_visible_child_name("loading")
            self._preview_state = "loading"
            return

        texture: Gdk.Texture | None
        try:
            texture = Gdk.Texture.new_from_filename(str(self._local_path))
        except (GLib.Error, OSError, Exception):
            texture = None

        self._spinner.stop()
        self._cancel_button.set_visible(False)
        self._copy_button.set_sensitive(True)
        self._save_button.set_sensitive(True)
        self._open_button.set_sensitive(True)
        self._stack.set_visible_child_name("image")

        if texture is not None:
            self._picture.set_paintable(texture)
            self._note_label.set_text("")
            self._note_label.set_visible(False)
            self._preview_state = "full"
            return

        fallback = _decode_thumbnail_texture(self._thumb_bytes)
        self._picture.set_paintable(fallback)
        self._note_label.set_text(UNDECODABLE_PREVIEW_NOTE)
        self._note_label.set_visible(True)
        self._preview_state = "thumb_fallback"

    def set_local_path(self, path: Path, thumb_bytes: bytes | None = None) -> None:
        """Update the lightbox with the downloaded full-resolution file path."""
        self._local_path = Path(path)
        if thumb_bytes is not None:
            self._thumb_bytes = thumb_bytes
        self._apply_local_file()

    def set_error(self, message: str) -> None:
        """Switch the lightbox to its error view with a plain-text message."""
        self._spinner.stop()
        self._cancel_button.set_visible(False)
        self._picture.set_paintable(None)
        self._note_label.set_text("")
        self._note_label.set_visible(False)
        self._error_label.set_text(str(message))
        self._copy_button.set_sensitive(False)
        self._save_button.set_sensitive(False)
        self._open_button.set_sensitive(False)
        self._stack.set_visible_child_name("error")
        self._preview_state = "error"

    def _on_copy_clicked(self, _button: Gtk.Button) -> None:
        if self._on_copy is not None:
            self._on_copy(self._photo)

    def _on_save_clicked(self, _button: Gtk.Button) -> None:
        if self._local_path is None:
            return
        if self._on_save is not None:
            self._on_save(self._photo)
            return
        dialog = Gtk.FileDialog(
            title="Save Photo As…",
            initial_name=self._photo.filename or self._local_path.name,
        )
        root = self.get_root()
        parent = root if isinstance(root, Gtk.Window) else None
        dialog.save(parent, None, self._on_save_selected)

    def _on_save_selected(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            dest_file = dialog.save_finish(result)
        except GLib.Error:
            return
        if dest_file is None or self._local_path is None:
            return
        dest_path = dest_file.get_path()
        if not dest_path:
            return
        try:
            shutil.copy2(self._local_path, dest_path)
        except OSError:
            pass

    def _on_open_clicked(self, _button: Gtk.Button) -> None:
        if self._local_path is None or not self._local_path.is_file():
            return
        try:
            gio_file = Gio.File.new_for_path(str(self._local_path))
            launcher = Gtk.FileLauncher.new(gio_file)
            root = self.get_root()
            parent = root if isinstance(root, Gtk.Window) else None
            launcher.launch(parent, None, self._on_open_finished)
        except (GLib.Error, Exception):
            pass

    def _on_open_finished(self, launcher: Gtk.FileLauncher, result: Gio.AsyncResult) -> None:
        try:
            launcher.launch_finish(result)
        except GLib.Error:
            pass

    def _emit_cancel_once(self) -> None:
        if not self._cancel_emitted:
            self._cancel_emitted = True
            if self._on_cancel is not None:
                self._on_cancel(self._photo)

    def _on_dialog_closed(self, _dlg: Adw.Dialog) -> None:
        if self._preview_state == "loading":
            self._emit_cancel_once()

    def _on_cancel_clicked(self, _button: Gtk.Button) -> None:
        self._emit_cancel_once()
        self.close()


class PhotosView(Gtk.Box):
    """Displays recent phone photos in a FlowBox grid with lazy thumbnails, hover prefetch, and DnD."""

    def __init__(
        self,
        *,
        on_refresh: Callable[[], None] | None = None,
        on_load_more: Callable[[], None] | None = None,
        on_request_thumbnails: Callable[[list[str]], None] | None = None,
        on_prefetch_photo: Callable[[str], None] | None = None,
        on_open_photo: Callable[[PhotoItem], None] | None = None,
        on_copy_photo: Callable[[PhotoItem], None] | None = None,
        on_save_photo: Callable[[PhotoItem], None] | None = None,
        on_drag_unready: Callable[[PhotoItem], None] | None = None,
        cached_path_lookup: Callable[[str], Path | None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_hexpand(True)
        self.set_vexpand(True)

        self._on_refresh = on_refresh or (lambda: None)
        self._on_load_more = on_load_more or (lambda: None)
        self._on_request_thumbnails = on_request_thumbnails or (lambda _ids: None)
        self._on_prefetch_photo = on_prefetch_photo or (lambda _pid: None)
        self._on_open_photo = on_open_photo or (lambda _photo: None)
        self._on_copy_photo = on_copy_photo or (lambda _photo: None)
        self._on_save_photo = on_save_photo or (lambda _photo: None)
        self._on_drag_unready = on_drag_unready or (lambda _photo: None)
        self._cached_path_lookup = cached_path_lookup or (lambda _pid: None)

        self._connected = False
        self._device_label: str | None = None
        self._permission_granted = False
        self._partial_access = False
        self._has_more = False
        self._photos: list[PhotoItem] = []
        self._tiles: dict[str, _PhotoTile] = {}
        self._active_lightbox: PhotoLightboxDialog | None = None

        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self.append(self._stack)

        # Disconnected state
        self._disconnected_page = Adw.StatusPage()
        self._disconnected_page.set_icon_name("network-offline-symbolic")
        self._disconnected_page.set_title("Phone Disconnected")
        self._disconnected_page.set_description("Connect your phone to browse recent photos.")
        self._stack.add_named(self._disconnected_page, "disconnected")

        # Permission denied state
        self._permission_page = Adw.StatusPage()
        self._permission_page.set_icon_name("dialog-warning-symbolic")
        self._permission_page.set_title("Photos Access Required")
        self._permission_page.set_description(
            "Grant Photos Access in the Android PhoneLink app to browse recent photos."
        )
        self._permission_refresh_button = Gtk.Button(label="Refresh")
        self._permission_refresh_button.add_css_class("pill")
        self._permission_refresh_button.set_halign(Gtk.Align.CENTER)
        self._permission_refresh_button.connect("clicked", lambda _b: self._on_refresh())
        self._permission_page.set_child(self._permission_refresh_button)
        self._stack.add_named(self._permission_page, "permission")

        # Empty state
        self._empty_page = Adw.StatusPage()
        self._empty_page.set_icon_name("folder-pictures-symbolic")
        self._empty_page.set_title("No Photos Found")
        self._empty_page.set_description("Take a photo on your phone or refresh to check again.")
        self._empty_refresh_button = Gtk.Button(label="Refresh")
        self._empty_refresh_button.add_css_class("pill")
        self._empty_refresh_button.set_halign(Gtk.Align.CENTER)
        self._empty_refresh_button.connect("clicked", lambda _b: self._on_refresh())
        self._empty_page.set_child(self._empty_refresh_button)
        self._stack.add_named(self._empty_page, "empty")

        # Grid state
        grid_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        grid_page.set_hexpand(True)
        grid_page.set_vexpand(True)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.set_margin_top(10)
        toolbar.set_margin_bottom(10)
        toolbar.set_margin_start(12)
        toolbar.set_margin_end(12)

        heading = Gtk.Label(label="Photos")
        heading.set_use_markup(False)
        heading.add_css_class("title-4")
        heading.set_xalign(0.0)
        heading.set_hexpand(True)
        toolbar.append(heading)

        self._refresh_button = Gtk.Button(label="Refresh")
        self._refresh_button.connect("clicked", lambda _b: self._on_refresh())
        toolbar.append(self._refresh_button)

        grid_page.append(toolbar)
        grid_page.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        self._partial_banner = Adw.Banner(
            title="Showing selected photos only — grant full Photos access on your phone to view all."
        )
        _set_banner_use_markup_false(self._partial_banner)
        self._partial_banner.set_revealed(False)
        grid_page.append(self._partial_banner)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_hexpand(True)
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        scroll_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        scroll_content.set_margin_top(12)
        scroll_content.set_margin_bottom(16)
        scroll_content.set_margin_start(12)
        scroll_content.set_margin_end(12)

        self._flow_box = Gtk.FlowBox()
        self._flow_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._flow_box.set_homogeneous(True)
        self._flow_box.set_row_spacing(12)
        self._flow_box.set_column_spacing(12)
        self._flow_box.set_min_children_per_line(2)
        self._flow_box.set_max_children_per_line(8)
        self._flow_box.set_hexpand(True)
        scroll_content.append(self._flow_box)

        self._load_more_button = Gtk.Button(label="Load More")
        self._load_more_button.add_css_class("pill")
        self._load_more_button.set_halign(Gtk.Align.CENTER)
        self._load_more_button.set_visible(False)
        self._load_more_button.connect("clicked", lambda _b: self._on_load_more())
        scroll_content.append(self._load_more_button)

        scrolled.set_child(scroll_content)
        grid_page.append(scrolled)
        self._stack.add_named(grid_page, "grid")

        self._refresh_state()

    def _clear_tiles(self) -> None:
        child = self._flow_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._flow_box.remove(child)
            child = nxt
        self._tiles.clear()

    def _prepare_drag_content(self, photo: PhotoItem) -> Gdk.ContentProvider | None:
        cached = self._cached_path_lookup(photo.photo_id)
        provider = build_drag_content_for_path(cached)
        if provider is not None:
            return provider
        self._on_drag_unready(photo)
        return None

    def _build_tile(self, photo: PhotoItem, thumb_bytes: bytes | None) -> _PhotoTile:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("card")
        card.set_size_request(THUMB_TILE_SIZE, -1)

        picture = Gtk.Picture()
        picture.set_size_request(THUMB_TILE_SIZE, THUMB_TILE_SIZE)
        picture.set_content_fit(Gtk.ContentFit.COVER)
        picture.set_can_shrink(True)
        picture.set_hexpand(True)

        texture = _decode_thumbnail_texture(thumb_bytes)
        if texture is not None:
            picture.set_paintable(texture)
        card.append(picture)

        label = Gtk.Label(label=photo.filename or photo.photo_id)
        label.set_use_markup(False)
        label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        label.set_max_width_chars(20)
        label.set_xalign(0.5)
        label.set_margin_start(6)
        label.set_margin_end(6)
        label.set_margin_bottom(6)
        label.add_css_class("caption")
        card.append(label)

        motion = Gtk.EventControllerMotion()
        motion.connect(
            "enter",
            lambda _ctrl, _x, _y, pid=photo.photo_id: self._on_prefetch_photo(pid),
        )
        card.add_controller(motion)

        click = Gtk.GestureClick()
        click.connect(
            "released",
            lambda _gesture, _n_press, _x, _y, p=photo: self._on_open_photo(p),
        )
        card.add_controller(click)

        drag_source = Gtk.DragSource()
        drag_source.set_actions(Gdk.DragAction.COPY)
        drag_source.connect(
            "prepare",
            lambda _src, _x, _y, p=photo: self._prepare_drag_content(p),
        )
        card.add_controller(drag_source)

        child = Gtk.FlowBoxChild()
        child.set_focusable(True)
        child.set_child(card)

        return _PhotoTile(
            photo=photo,
            child=child,
            picture=picture,
            label=label,
            motion_controller=motion,
            click_gesture=click,
            drag_source=drag_source,
        )

    def _refresh_state(self) -> None:
        self._refresh_button.set_sensitive(self._connected)
        if not self._connected:
            self._partial_banner.set_revealed(False)
            self._load_more_button.set_visible(False)
            self._stack.set_visible_child_name("disconnected")
            return

        if not self._permission_granted:
            self._partial_banner.set_revealed(False)
            self._load_more_button.set_visible(False)
            self._stack.set_visible_child_name("permission")
            return

        if not self._photos:
            self._partial_banner.set_revealed(False)
            self._load_more_button.set_visible(False)
            if self._partial_access:
                self._empty_page.set_description(
                    "No photos selected. Grant full Photos access or select photos in the Android PhoneLink app."
                )
            else:
                self._empty_page.set_description(
                    "Take a photo on your phone or refresh to check again."
                )
            self._stack.set_visible_child_name("empty")
            return

        self._partial_banner.set_revealed(self._partial_access)
        self._load_more_button.set_visible(self._has_more)
        self._stack.set_visible_child_name("grid")

    def set_connection_status(self, connected: bool, device_label: str | None = None) -> None:
        """Update connection state and switch to disconnected page when offline."""
        self._connected = bool(connected)
        self._device_label = device_label
        self._refresh_state()

    def set_photos(
        self,
        photos: list[PhotoItem],
        *,
        permission_granted: bool,
        partial_access: bool,
        has_more: bool,
        thumb_lookup: Callable[[str], bytes | None] | None = None,
    ) -> None:
        """Update the gallery grid items, permission/banner state, and Load More visibility."""
        new_photos = list(photos)
        self._permission_granted = bool(permission_granted)
        self._partial_access = bool(partial_access)
        self._has_more = bool(has_more)

        old_ids = [p.photo_id for p in self._photos]
        new_ids = [p.photo_id for p in new_photos]
        can_update_in_place = old_ids == new_ids and all(pid in self._tiles for pid in new_ids)

        missing: list[str] = []
        self._photos = new_photos
        if can_update_in_place:
            for photo in self._photos:
                tile = self._tiles[photo.photo_id]
                tile.photo = photo
                tile.label.set_label(photo.filename or photo.photo_id)
                if thumb_lookup is not None:
                    raw = thumb_lookup(photo.photo_id)
                    if raw is None:
                        missing.append(photo.photo_id)
                    else:
                        texture = _decode_thumbnail_texture(raw)
                        if texture is not None:
                            tile.picture.set_paintable(texture)
        else:
            self._clear_tiles()
            for photo in self._photos:
                raw = None
                if thumb_lookup is not None:
                    raw = thumb_lookup(photo.photo_id)
                    if raw is None:
                        missing.append(photo.photo_id)
                tile = self._build_tile(photo, raw)
                self._tiles[photo.photo_id] = tile
                self._flow_box.append(tile.child)

        self._refresh_state()

        if self._connected and self._permission_granted and missing:
            for i in range(0, len(missing), PHOTO_THUMB_MAX_IDS):
                self._on_request_thumbnails(missing[i : i + PHOTO_THUMB_MAX_IDS])

    def update_thumbnail(self, photo_id: str, data: bytes | None) -> None:
        """Update a single tile's thumbnail texture in place without rebuilding the grid."""
        tile = self._tiles.get(photo_id)
        if tile is None:
            return
        texture = _decode_thumbnail_texture(data)
        if texture is not None:
            tile.picture.set_paintable(texture)

    def open_lightbox(
        self,
        photo: PhotoItem,
        local_path: Path | None = None,
        thumb_bytes: bytes | None = None,
        *,
        on_cancel: Callable[[PhotoItem], None] | None = None,
    ) -> PhotoLightboxDialog:
        """Open a `PhotoLightboxDialog` for `photo` and track it for live download updates."""
        if self._active_lightbox is not None:
            self._active_lightbox.close()

        dialog = PhotoLightboxDialog(
            photo,
            local_path=local_path,
            thumb_bytes=thumb_bytes,
            on_copy=self._on_copy_photo,
            on_save=self._on_save_photo,
            on_cancel=on_cancel,
        )

        def _on_closed(_dlg: Adw.Dialog) -> None:
            if self._active_lightbox is dialog:
                self._active_lightbox = None

        dialog.connect("closed", _on_closed)
        self._active_lightbox = dialog

        root = self.get_root()
        if root is not None:
            dialog.present(root)
        return dialog

    def on_photo_download_ready(
        self,
        photo_id: str,
        local_path: Path,
        thumb_bytes: bytes | None = None,
    ) -> None:
        """Deliver a completed full-resolution download to the matching open lightbox."""
        if self._active_lightbox is not None and self._active_lightbox._photo.photo_id == photo_id:
            self._active_lightbox.set_local_path(local_path, thumb_bytes=thumb_bytes)

    def on_photo_download_failed(self, photo_id: str, error: str) -> None:
        """Report a failed full-resolution download to the matching open lightbox."""
        if self._active_lightbox is not None and self._active_lightbox._photo.photo_id == photo_id:
            self._active_lightbox.set_error(error)
