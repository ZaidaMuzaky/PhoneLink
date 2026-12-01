"""Tests for Fedora desktop packaging, D-Bus activation files, QR RGB rendering, and app helpers."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from phonelink.security.identity import load_or_create_identity

ROOT = Path(__file__).resolve().parents[2]


def test_desktop_and_dbus_service_files_match_app_id():
    desktop_file = (ROOT / "desktop/data/dev.phonelink.Desktop.desktop").read_text(encoding="utf-8")
    service_file = (ROOT / "desktop/data/dev.phonelink.Desktop.service").read_text(encoding="utf-8")
    assert "DBusActivatable=true" in desktop_file
    assert "StartupWMClass=dev.phonelink.Desktop" in desktop_file
    assert "Exec=@EXEC_PATH@" in desktop_file
    assert "Name=dev.phonelink.Desktop" in service_file
    assert "Exec=@EXEC_PATH@ --gapplication-service" in service_file
    assert "--gapplication-service" in service_file


def test_desktop_file_validates_with_desktop_file_validate(tmp_path: Path):
    desktop_src = ROOT / "desktop/data/dev.phonelink.Desktop.desktop"
    result = subprocess.run(
        ["desktop-file-validate", str(desktop_src)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"desktop-file-validate failed: {result.stdout}{result.stderr}"

    rendered = tmp_path / "dev.phonelink.Desktop.desktop"
    rendered.write_text(
        desktop_src.read_text(encoding="utf-8").replace("@EXEC_PATH@", "/usr/bin/true"),
        encoding="utf-8",
    )
    rendered_result = subprocess.run(
        ["desktop-file-validate", str(rendered)],
        capture_output=True,
        text=True,
    )
    assert rendered_result.returncode == 0, (
        f"desktop-file-validate on rendered file failed: {rendered_result.stdout}{rendered_result.stderr}"
    )


def test_qr_matrix_to_rgb_bytes_renders_r8g8b8_without_pillow():
    from phonelink.ui.pairing_window import qr_data_to_texture, qr_matrix_to_rgb_bytes

    payload = (
        '{"v":1,"ips":["192.168.1.42"],"port":54870,'
        '"token":"00112233445566778899aabbccddeeff",'
        '"cert_sha256":"' + ("a" * 64) + '","host":"fedora"}'
    )
    rgb, width, height = qr_matrix_to_rgb_bytes(payload, box_size=4, border=4)

    assert width > 0
    assert height == width
    assert len(rgb) == width * height * 3
    # Top-left corner is quiet zone (border), so it must be white (255, 255, 255).
    assert rgb[:3] == b"\xff\xff\xff"
    # Payload must contain dark modules (0, 0, 0).
    assert b"\x00\x00\x00" in rgb

    texture = qr_data_to_texture(payload, box_size=4, border=4)
    assert texture.get_width() == width
    assert texture.get_height() == height

    # Verify rendering succeeds in a clean interpreter where PIL/Pillow is completely unavailable.
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; sys.modules['PIL'] = None; sys.modules['PIL.Image'] = None; "
                "from phonelink.ui.pairing_window import qr_matrix_to_rgb_bytes; "
                "rgb, w, h = qr_matrix_to_rgb_bytes('phonelink-test', box_size=2, border=2); "
                "assert w == h > 0 and len(rgb) == w * h * 3"
            ),
        ],
        cwd=str(ROOT / "desktop"),
        capture_output=True,
        text=True,
    )
    assert probe.returncode == 0, f"QR rendering failed without PIL: {probe.stdout}{probe.stderr}"


def test_app_constants_and_avahi_txt_records(tmp_path: Path):
    from phonelink.app import APP_ID, DEFAULT_PORT, build_avahi_txt_records

    identity = load_or_create_identity(tmp_path)
    records = build_avahi_txt_records("fedora-workstation", identity)

    assert APP_ID == "dev.phonelink.Desktop"
    assert DEFAULT_PORT == 54870
    assert records == [
        b"v=1",
        b"host=fedora-workstation",
        f"fp={identity.sha256_hex[:16]}".encode("utf-8"),
    ]


def test_resolve_future_threadsafe_handles_pending_done_cancelled_and_closed_loop():
    import asyncio
    from phonelink.app import resolve_future_threadsafe

    loop = asyncio.new_event_loop()
    try:
        # 1. Pending future resolves to the delivered value.
        pending = loop.create_future()
        resolve_future_threadsafe(loop, pending, True)
        loop.run_until_complete(asyncio.sleep(0))
        assert pending.done() and pending.result() is True

        # 2. Already-resolved future does not raise InvalidStateError.
        done_fut = loop.create_future()
        done_fut.set_result(False)
        resolve_future_threadsafe(loop, done_fut, True)
        loop.run_until_complete(asyncio.sleep(0))
        assert done_fut.result() is False

        # 3. Cancelled future does not raise InvalidStateError.
        cancelled = loop.create_future()
        cancelled.cancel()
        resolve_future_threadsafe(loop, cancelled, True)
        loop.run_until_complete(asyncio.sleep(0))
        assert cancelled.cancelled()
    finally:
        loop.close()

    # 4. Closed event loop does not raise RuntimeError.
    resolve_future_threadsafe(loop, pending, False)
