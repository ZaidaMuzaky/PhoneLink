"""Libadwaita per-app notification filter dialog."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from phonelink.state.models import NotificationFilterState
from phonelink.ui.helpers import make_app_image


class NotificationFilterDialog(Adw.Dialog):
    """Modal dialog for managing default-allow and per-app notification overrides."""

    def __init__(
        self,
        filter_state: NotificationFilterState,
        icon_lookup: Callable[[str], bytes | None],
        on_update: Callable[[bool, dict[str, bool]], None],
    ) -> None:
        super().__init__()
        self._on_update = on_update
        self._updating = False
        self._filter_state = filter_state
        self._app_rows: dict[str, Adw.SwitchRow] = {}
        self._app_names: dict[str, str] = {}
        self._group_rows: list[Gtk.Widget] = []

        self.set_title("Notification Filter")
        self.set_content_width(480)
        self.set_content_height(600)

        toolbar_view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar_view.add_top_bar(header)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        search_clamp = Adw.Clamp(maximum_size=520)
        search_clamp.set_margin_top(12)
        search_clamp.set_margin_bottom(8)
        search_clamp.set_margin_start(16)
        search_clamp.set_margin_end(16)

        self._search_entry = Gtk.SearchEntry(placeholder_text="Search apps…")
        self._search_entry.set_hexpand(True)
        self._search_entry.connect("changed", lambda _entry: self._apply_search_filter())
        self._search_entry.connect("search-changed", lambda _entry: self._apply_search_filter())
        search_clamp.set_child(self._search_entry)
        content_box.append(search_clamp)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        prefs_page = Adw.PreferencesPage()

        default_group = Adw.PreferencesGroup()
        self._default_switch = Adw.SwitchRow(
            title="Allow New Apps by Default",
            subtitle="Forward notifications from apps without an explicit override",
        )
        self._default_switch.connect("notify::active", self._on_switch_changed)
        default_group.add(self._default_switch)
        prefs_page.add(default_group)

        self._apps_group = Adw.PreferencesGroup(title="Installed Phone Apps")
        prefs_page.add(self._apps_group)

        scrolled.set_child(prefs_page)
        content_box.append(scrolled)
        toolbar_view.set_content(content_box)
        self.set_child(toolbar_view)

        self.update_filter_state(filter_state, icon_lookup)

    def _clear_app_rows(self) -> None:
        for row in self._group_rows:
            self._apps_group.remove(row)
        self._group_rows.clear()
        self._app_rows.clear()
        self._app_names.clear()

    def _apply_search_filter(self) -> None:
        query = self._search_entry.get_text().strip().lower()
        for pkg, row in self._app_rows.items():
            app_name = self._app_names.get(pkg, "")
            visible = not query or query in pkg.lower() or query in app_name.lower()
            row.set_visible(visible)

    def _collect_overrides(self, default_allow: bool) -> dict[str, bool]:
        merged: dict[str, bool] = dict(self._filter_state.overrides)
        for pkg, row in self._app_rows.items():
            merged[pkg] = bool(row.get_active())
        return {
            pkg: merged[pkg]
            for pkg in sorted(merged)
            if merged[pkg] != default_allow
        }

    def _on_switch_changed(self, _row: Adw.SwitchRow, _pspec: object) -> None:
        if self._updating:
            return
        default_allow = bool(self._default_switch.get_active())
        overrides = self._collect_overrides(default_allow)
        self._on_update(default_allow, overrides)

    def update_filter_state(
        self,
        filter_state: NotificationFilterState,
        icon_lookup: Callable[[str], bytes | None],
    ) -> None:
        """Programmatically refresh switches and app rows without triggering `on_update`."""
        self._updating = True
        try:
            self._filter_state = filter_state
            self._default_switch.set_active(bool(filter_state.default_allow))
            self._clear_app_rows()

            if not filter_state.apps:
                empty_row = Adw.ActionRow(
                    title="No Apps Available",
                    subtitle="Connect your phone to load its notification app catalog.",
                    use_markup=False,
                )
                self._apps_group.add(empty_row)
                self._group_rows.append(empty_row)
                return

            for entry in filter_state.apps:
                display_name = entry.app_name or entry.package_name
                row = Adw.SwitchRow(
                    title=display_name,
                    subtitle=entry.package_name,
                    use_markup=False,
                )
                icon_img = make_app_image(
                    icon_lookup(entry.package_name),
                    pixel_size=24,
                    fallback_icon="application-x-executable-symbolic",
                )
                row.add_prefix(icon_img)
                row.set_active(bool(entry.allowed))
                row.connect("notify::active", self._on_switch_changed)

                self._apps_group.add(row)
                self._group_rows.append(row)
                self._app_rows[entry.package_name] = row
                self._app_names[entry.package_name] = display_name

            self._apply_search_filter()
        finally:
            self._updating = False
