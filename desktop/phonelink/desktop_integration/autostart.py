"""XDG autostart `.desktop` entry manager for PhoneLink background service."""

from __future__ import annotations

import shutil
from pathlib import Path

import gi

gi.require_version("GLib", "2.0")

from gi.repository import GLib


class AutostartManager:
    """Manages `~/.config/autostart/dev.phonelink.Desktop.desktop` for GNOME login start."""

    def __init__(
        self,
        autostart_dir: Path | None = None,
        exec_path: str | None = None,
    ) -> None:
        self._autostart_dir = (
            Path(autostart_dir)
            if autostart_dir is not None
            else (Path(GLib.get_user_config_dir()) / "autostart")
        )
        self._exec_path = (
            exec_path
            if exec_path is not None
            else (
                shutil.which("phonelink-desktop")
                or str(Path.home() / ".local/bin/phonelink-desktop")
            )
        )

    @property
    def entry_path(self) -> Path:
        """Path to the user XDG autostart `.desktop` file."""
        return self._autostart_dir / "dev.phonelink.Desktop.desktop"

    def is_enabled(self) -> bool:
        """Return whether login autostart is currently enabled."""
        if not self.entry_path.is_file():
            return False
        lines = self.entry_path.read_text(encoding="utf-8").splitlines()
        for raw in lines:
            line = raw.strip()
            if line == "Hidden=true" or line == "X-GNOME-Autostart-enabled=false":
                return False
        return True

    def set_enabled(self, enabled: bool) -> bool:
        """Enable or disable login autostart and return the resulting enabled state."""
        if not enabled:
            self.entry_path.unlink(missing_ok=True)
            return False

        self._autostart_dir.mkdir(parents=True, exist_ok=True)
        content = "\n".join(
            [
                "[Desktop Entry]",
                "Type=Application",
                "Name=PhoneLink",
                "Comment=Connect and mirror your Android phone over local Wi-Fi",
                f"Exec={self._exec_path} --gapplication-service",
                "Icon=dev.phonelink.Desktop",
                "Terminal=false",
                "Categories=Utility;",
                "DBusActivatable=true",
                "StartupWMClass=dev.phonelink.Desktop",
                "X-GNOME-Autostart-enabled=true",
                "",
            ]
        )
        self.entry_path.write_text(content, encoding="utf-8")
        return True
