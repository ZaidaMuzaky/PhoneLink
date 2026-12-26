"""Tests for unified Synced Link — Ocean branding assets and desktop icon setup."""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESKTOP_DIR = ROOT / "desktop"
SVG_PATH = ROOT / "desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg"
DESKTOP_FILE_PATH = ROOT / "desktop/data/dev.phonelink.Desktop.desktop"
SETUP_SCRIPT_PATH = ROOT / "scripts/setup-fedora.sh"


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def test_desktop_svg_logo_geometry_and_ocean_palette():
    assert SVG_PATH.is_file(), f"Missing desktop SVG logo: {SVG_PATH}"
    tree = ET.parse(SVG_PATH)
    root = tree.getroot()

    assert _local_name(root.tag) == "svg"
    assert root.attrib.get("viewBox") == "0 0 100 100"

    elements = list(root.iter())

    # Gradient stops: (0,0) -> (100,100), #0C4A6E (0%) -> #0284C7 (55%) -> #22D3EE (100%).
    gradients = [el for el in elements if _local_name(el.tag) == "linearGradient"]
    assert gradients, "SVG must define a linearGradient"
    grad = gradients[0]
    assert grad.attrib.get("x1") == "0"
    assert grad.attrib.get("y1") == "0"
    assert grad.attrib.get("x2") == "100"
    assert grad.attrib.get("y2") == "100"

    stops = [
        (el.attrib.get("offset"), el.attrib.get("stop-color", "").upper())
        for el in grad
        if _local_name(el.tag) == "stop"
    ]
    assert stops == [
        ("0%", "#0C4A6E"),
        ("55%", "#0284C7"),
        ("100%", "#22D3EE"),
    ]

    rects = [el for el in elements if _local_name(el.tag) == "rect"]
    assert any(
        el.attrib.get("width") == "100"
        and el.attrib.get("height") == "100"
        and el.attrib.get("rx") == "22"
        for el in rects
    ), "Missing rounded background rect"

    # Laptop screen rect.
    assert any(
        el.attrib.get("x") == "17"
        and el.attrib.get("y") == "25"
        and el.attrib.get("width") == "50"
        and el.attrib.get("height") == "34"
        and el.attrib.get("rx") == "5.5"
        and el.attrib.get("stroke", "").upper() == "#FFFFFF"
        and el.attrib.get("stroke-width") == "5.5"
        and el.attrib.get("fill") == "none"
        for el in rects
    ), "Missing exact laptop screen rect"

    # Overlapping phone rect.
    assert any(
        el.attrib.get("x") == "57"
        and el.attrib.get("y") == "38"
        and el.attrib.get("width") == "26"
        and el.attrib.get("height") == "42"
        and el.attrib.get("rx") == "6"
        and el.attrib.get("fill", "").upper() == "#0C4A6E"
        and el.attrib.get("stroke", "").upper() == "#FFFFFF"
        and el.attrib.get("stroke-width") == "5.5"
        for el in rects
    ), "Missing exact overlapping phone rect"

    paths = [el for el in elements if _local_name(el.tag) == "path"]
    # Laptop base.
    assert any(
        el.attrib.get("d") == "M12 65h44"
        and el.attrib.get("stroke", "").upper() == "#FFFFFF"
        and el.attrib.get("stroke-width") == "5.5"
        and el.attrib.get("stroke-linecap") == "round"
        for el in paths
    ), "Missing exact laptop base path"

    # Sync arc.
    assert any(
        el.attrib.get("d") == "M35 42c6-9 18-9 24-1"
        and el.attrib.get("stroke", "").upper() == "#BAE6FD"
        and el.attrib.get("stroke-width") == "4.5"
        and el.attrib.get("stroke-linecap") == "round"
        for el in paths
    ), "Missing exact sync arc path"

    # Phone home bar.
    assert any(
        el.attrib.get("d") == "M67 72h6"
        and el.attrib.get("stroke", "").upper() == "#BAE6FD"
        and el.attrib.get("stroke-width") == "4"
        and el.attrib.get("stroke-linecap") == "round"
        for el in paths
    ), "Missing exact phone home bar path"

    circles = [el for el in elements if _local_name(el.tag) == "circle"]
    assert any(
        el.attrib.get("cx") == "35"
        and el.attrib.get("cy") == "42"
        and el.attrib.get("r") == "2.8"
        and el.attrib.get("fill", "").upper() == "#BAE6FD"
        for el in circles
    ), "Missing exact sync dot circle"


def test_desktop_entry_uses_unified_icon_name():
    content = DESKTOP_FILE_PATH.read_text(encoding="utf-8")
    lines = [line.strip() for line in content.splitlines()]
    assert "Icon=dev.phonelink.Desktop" in lines
    assert "Icon=phone" not in lines


def test_setup_fedora_installs_icon_and_updates_icon_cache_conditionally():
    content = SETUP_SCRIPT_PATH.read_text(encoding="utf-8")
    assert "dev.phonelink.Desktop.svg" in content
    assert "$HOME/.local/share/icons/hicolor/scalable/apps" in content
    assert "if command -v gtk-update-icon-cache" in content
    assert "gtk-update-icon-cache" in content


def test_theme_constants_icons_dir_and_libadwaita_css_tokens():
    if str(DESKTOP_DIR) not in sys.path:
        sys.path.insert(0, str(DESKTOP_DIR))
    from phonelink.ui import theme

    assert theme.APP_ICON_NAME == "dev.phonelink.Desktop"
    icons_dir = theme.desktop_icons_dir()
    assert icons_dir == DESKTOP_DIR / "data" / "icons"
    assert icons_dir.is_dir()
    assert (icons_dir / "hicolor/scalable/apps/dev.phonelink.Desktop.svg").is_file()

    css = theme.APP_CSS
    assert isinstance(css, str) and len(css) > 0
    for token in (
        "@accent_bg_color",
        "@accent_fg_color",
        "@card_bg_color",
        "@window_fg_color",
        "@window_bg_color",
        "@headerbar_bg_color",
        "@borders",
        "@success_color",
    ):
        assert token in css, f"Missing Libadwaita token {token} in APP_CSS"

    for selector in (
        ".phonelink-sidebar",
        ".phonelink-rail",
        ".phonelink-device-card",
        ".phonelink-nav-row",
        ".phonelink-rail-btn",
        ".phonelink-badge",
        ".phonelink-quick-controls",
    ):
        assert selector in css, f"Missing CSS selector {selector} in APP_CSS"


def test_ui_and_theme_imports_are_lazy_without_gi():
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "sys.modules['gi'] = None; "
                "sys.modules['gi.repository'] = None; "
                "import phonelink.ui as ui; "
                "import phonelink.ui.theme as theme; "
                "assert ui.APP_ICON_NAME == 'dev.phonelink.Desktop'; "
                "assert ui.APP_CSS == theme.APP_CSS; "
                "assert ui.desktop_icons_dir() == theme.desktop_icons_dir(); "
                "assert callable(ui.install_theme); "
                "assert callable(ui.create_logo_widget); "
                "assert sys.modules.get('gi') is None"
            ),
        ],
        cwd=str(DESKTOP_DIR),
        capture_output=True,
        text=True,
    )
    assert probe.returncode == 0, f"Lazy gi check failed: {probe.stdout}{probe.stderr}"


def test_focus_and_reply_notification_actions_switch_to_notifications_tab():
    """Verify app._on_focus_notification_action and _on_reply_notification_action focus notifications tab."""
    probe_code = """
import sys, types
from pathlib import Path

# Stub gi / Adw / Gio / GLib cleanly so this runs with or without system PyGObject.
class _FakeVariant:
    def __init__(self, v): self._v = v
    def get_string(self): return self._v
    @staticmethod
    def new_boolean(v): return _FakeVariant(v)

class _FakeAction:
    def __init__(self, name, *_a, **_kw):
        self.name = name
        self._cbs = []
    @classmethod
    def new(cls, name, *_a): return cls(name)
    @classmethod
    def new_stateful(cls, name, *_a): return cls(name)
    def connect(self, _sig, cb): self._cbs.append(cb)
    def activate(self, param=None):
        for cb in self._cbs: cb(self, param)

class _FakeApp:
    def __init__(self, **_kw): self._actions = {}
    def add_action(self, a): self._actions[a.name] = a
    def lookup_action(self, n): return self._actions.get(n)
    def set_accels_for_action(self, *_a): pass
    def do_startup(self): pass

gi_mod = types.ModuleType("gi")
gi_mod.require_version = lambda *_a: None
repo = types.ModuleType("gi.repository")
repo.Adw = types.SimpleNamespace(Application=_FakeApp)
repo.Gio = types.SimpleNamespace(ApplicationFlags=types.SimpleNamespace(DEFAULT_FLAGS=0), SimpleAction=_FakeAction)
repo.GLib = types.SimpleNamespace(
    Variant=_FakeVariant,
    VariantType=types.SimpleNamespace(new=lambda s: s),
    get_user_config_dir=lambda: "/tmp/pl_cfg",
    get_user_special_dir=lambda _d: "/tmp/pl_dl",
    get_user_cache_dir=lambda: "/tmp/pl_cache",
    UserDirectory=types.SimpleNamespace(DIRECTORY_DOWNLOAD=0),
)
repo.Gtk = types.SimpleNamespace()
sys.modules.setdefault("gi", gi_mod)
sys.modules.setdefault("gi.repository", repo)
sys.modules.setdefault("phonelink.net.avahi", types.SimpleNamespace(AvahiPublisher=object))
sys.modules.setdefault("phonelink.net.server", types.SimpleNamespace(ControlServer=object))
sys.modules.setdefault("phonelink.net.sleep_monitor", types.SimpleNamespace(SleepMonitor=object))
sys.modules.setdefault("phonelink.security.identity", types.SimpleNamespace(DeviceIdentity=object, TrustStore=object, load_or_create_identity=lambda _d: None))
sys.modules.setdefault("phonelink.security.pairing", types.SimpleNamespace(PairingSession=object, list_candidate_lan_ips=lambda: []))
sys.modules.setdefault("phonelink.ui.main_window", types.SimpleNamespace(MainWindow=object))
sys.modules.setdefault("phonelink.ui.pairing_window", types.SimpleNamespace(PairingWindow=object))

from phonelink.app import PhoneLinkApp

class _SpyWindow:
    def __init__(self):
        self.events = []
    def focus_notifications_tab(self):
        self.events.append("focus_notifications_tab")
    def present(self):
        self.events.append("present")
    def focus_notification_reply(self, key):
        self.events.append(("reply", key))
        return True

app = PhoneLinkApp(config_dir=Path("/tmp/pl_test_cfg"), port=0, autostart_dir=Path("/tmp/pl_test_auto"))
spy = _SpyWindow()
app._main_window = spy
app._on_focus_notification_action(None, _FakeVariant("k1"))
assert spy.events == ["focus_notifications_tab", "present"], spy.events

spy.events.clear()
app._on_reply_notification_action(None, _FakeVariant("k2"))
assert spy.events == ["focus_notifications_tab", "present", ("reply", "k2")], spy.events
"""
    probe = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(DESKTOP_DIR),
        capture_output=True,
        text=True,
    )
    assert probe.returncode == 0, f"Notification tab focus test failed: {probe.stdout}{probe.stderr}"


def test_messages_and_calls_views_use_generic_restricted_settings_copy():
    import ast

    def _string_constants(path: Path) -> list[str]:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        return [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        ]

    messages_src = (DESKTOP_DIR / "phonelink/ui/messages_view.py").read_text(encoding="utf-8")
    calls_src = (DESKTOP_DIR / "phonelink/ui/calls_view.py").read_text(encoding="utf-8")

    assert "HyperOS 3" not in messages_src
    assert "Xiaomi" not in messages_src
    assert (
        "On sideloaded installs, open App info → ⋮ → Allow restricted settings, "
        "then grant SMS (and Send SMS on some phones) in the PhoneLink Android app."
    ) in _string_constants(DESKTOP_DIR / "phonelink/ui/messages_view.py")

    assert "HyperOS 3" not in calls_src
    assert "Xiaomi" not in calls_src
    assert (
        "On sideloaded installs, open App info → ⋮ → Allow restricted settings, "
        "then grant Phone and Call Log permissions in the PhoneLink Android app."
    ) in _string_constants(DESKTOP_DIR / "phonelink/ui/calls_view.py")


def test_desktop_ui_symbolic_icons_exist_in_adwaita_theme():
    import re

    ui_dir = DESKTOP_DIR / "phonelink/ui"
    icon_refs: set[tuple[str, str]] = set()
    for py_file in sorted(ui_dir.glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        for icon in re.findall(r"""['"]([a-z0-9-]+-symbolic)['"]""", src):
            icon_refs.add((py_file.name, icon))

    # Known Adwaita-missing icon names caught on Fedora 45 host verification.
    forbidden = {
        (fname, icon)
        for fname, icon in icon_refs
        if icon in {"notifications-symbolic", "funnel-symbolic"}
    }
    assert not forbidden, f"Missing Adwaita symbolic icons referenced: {sorted(forbidden)}"

    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, Gtk
    except Exception:
        return

    if not Gtk.init_check():
        return
    display = Gdk.Display.get_default()
    if display is None:
        return

    theme = Gtk.IconTheme.get_for_display(display)
    missing = sorted(
        (fname, icon)
        for fname, icon in icon_refs
        if not theme.has_icon(icon)
    )
    assert not missing, f"Symbolic icons missing from host Gtk.IconTheme: {missing}"


def test_v1_release_metadata_and_packaging_files():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text

    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "dev.phonelink.Desktop.svg" in readme_text
    assert "1.0.0" in readme_text
    assert "docs/media/demo.gif" in readme_text

    changelog_text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "[1.0.0]" in changelog_text

    pyproject_text = (DESKTOP_DIR / "pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "1.0.0"' in pyproject_text

    gradle_text = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert 'versionName = "1.0.0"' in gradle_text
    assert "versionCode = 10000" in gradle_text
    assert "keystore.properties" in gradle_text

    spec_text = (ROOT / "packaging/phonelink-desktop.spec").read_text(encoding="utf-8")
    assert "Version:        1.0.0" in spec_text
    assert "License:        MIT" in spec_text
    assert "dev.phonelink.Desktop.svg" in spec_text

    gitignore_text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("*.jks", "*.keystore", "android/keystore.properties", "dist/", "*.rpm"):
        assert pattern in gitignore_text, f"Missing .gitignore rule: {pattern}"

    autostart_src = (
        DESKTOP_DIR / "phonelink/desktop_integration/autostart.py"
    ).read_text(encoding="utf-8")
    assert "Icon=dev.phonelink.Desktop" in autostart_src
    assert 'shutil.which("phonelink-desktop")' in autostart_src
