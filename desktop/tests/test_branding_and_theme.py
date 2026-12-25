"""Tests for unified Synced Link — Ocean branding assets and desktop icon setup."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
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
