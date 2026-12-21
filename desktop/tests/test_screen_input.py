"""Pure-Python unit tests for desktop ScreenView coordinate mapping and input translation."""

from __future__ import annotations

import math
import os
from pathlib import Path
import subprocess
import sys

from phonelink.state.models import NORM_COORD_MAX
from phonelink.ui.screen_input import (
    SCROLL_STEP_NORM,
    SCROLL_THROTTLE_MS,
    TAP_MAX_DISTANCE_PX,
    classify_pointer_gesture,
    compute_video_rect,
    translate_key_event,
    translate_scroll_event,
    widget_to_norm,
)


def test_no_gi_imported():
    desktop_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{desktop_dir}{os.pathsep}{existing_pp}" if existing_pp else str(desktop_dir)
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, phonelink.ui.screen_input; "
            "assert 'gi' not in sys.modules and 'gi.repository' not in sys.modules",
        ],
        env=env,
        check=True,
    )


def test_constants():
    assert TAP_MAX_DISTANCE_PX == 12.0
    assert SCROLL_STEP_NORM == 1200
    assert SCROLL_THROTTLE_MS == 60


def test_compute_video_rect_invalid_dims():
    assert compute_video_rect(0, 600, 720, 1600) == (0.0, 0.0, 0.0, 0.0)
    assert compute_video_rect(400, -1, 720, 1600) == (0.0, 0.0, 0.0, 0.0)
    assert compute_video_rect(400, 600, 0, 1600) == (0.0, 0.0, 0.0, 0.0)
    assert compute_video_rect(400, 600, 720, 0) == (0.0, 0.0, 0.0, 0.0)


def test_compute_video_rect_pillarbox_and_letterbox():
    # Portrait phone (720x1600 = 0.45) inside wide widget (800x800) -> pillarbox (left/right bars)
    ox, oy, dw, dh = compute_video_rect(800.0, 800.0, 720, 1600)
    assert math.isclose(dh, 800.0)
    assert math.isclose(dw, 360.0)
    assert math.isclose(ox, 220.0)
    assert math.isclose(oy, 0.0)

    # Landscape phone (1600x720) inside tall widget (400x800) -> letterbox (top/bottom bars)
    ox, oy, dw, dh = compute_video_rect(400.0, 800.0, 1600, 720)
    assert math.isclose(dw, 400.0)
    assert math.isclose(dh, 180.0)
    assert math.isclose(ox, 0.0)
    assert math.isclose(oy, 310.0)


def test_widget_to_norm_edges_center_and_outside():
    # Pillarboxed rect: x in [220, 580], y in [0, 800]
    assert widget_to_norm(220.0, 0.0, 800.0, 800.0, 720, 1600) == (0, 0)
    assert widget_to_norm(580.0, 800.0, 800.0, 800.0, 720, 1600) == (NORM_COORD_MAX, NORM_COORD_MAX)
    assert widget_to_norm(400.0, 400.0, 800.0, 800.0, 720, 1600) == (5000, 5000)

    # Outside pillarbox bars -> None
    assert widget_to_norm(219.9, 400.0, 800.0, 800.0, 720, 1600) is None
    assert widget_to_norm(580.1, 400.0, 800.0, 800.0, 720, 1600) is None
    assert widget_to_norm(400.0, -1.0, 800.0, 800.0, 720, 1600) is None
    assert widget_to_norm(400.0, 801.0, 800.0, 800.0, 720, 1600) is None

    # Invalid dimensions -> None
    assert widget_to_norm(10.0, 10.0, 0.0, 800.0, 720, 1600) is None


def test_classify_pointer_gesture_tap_and_swipe():
    # Start outside video rect -> None
    assert classify_pointer_gesture(10.0, 400.0, 10.0, 400.0, 50, 800.0, 800.0, 720, 1600) is None

    # Short drag (<= 12 px) -> tap with duration clamped to 10..2000
    msg_tap = classify_pointer_gesture(400.0, 400.0, 408.0, 406.0, 3, 800.0, 800.0, 720, 1600)
    assert msg_tap is not None
    assert msg_tap["type"] == "input_event"
    assert msg_tap["payload"] == {"kind": "tap", "x": 5000, "y": 5000, "duration_ms": 10}

    # Long press tap -> duration clamped at 2000
    msg_long = classify_pointer_gesture(400.0, 400.0, 400.0, 400.0, 5000, 800.0, 800.0, 720, 1600)
    assert msg_long is not None
    assert msg_long["payload"]["kind"] == "tap"
    assert msg_long["payload"]["duration_ms"] == 2000

    # Swipe (> 12 px) with end dragged outside right edge -> clamped to NORM_COORD_MAX
    msg_swipe = classify_pointer_gesture(400.0, 400.0, 900.0, 200.0, 5, 800.0, 800.0, 720, 1600)
    assert msg_swipe is not None
    assert msg_swipe["type"] == "input_event"
    assert msg_swipe["payload"] == {
        "kind": "swipe",
        "x": 5000,
        "y": 5000,
        "end_x": NORM_COORD_MAX,
        "end_y": 2500,
        "duration_ms": 20,
    }


def test_translate_scroll_event():
    # Outside video rect -> None
    assert translate_scroll_event(50.0, 400.0, 0.0, 1.0, 800.0, 800.0, 720, 1600) is None

    # Zero delta -> None
    assert translate_scroll_event(400.0, 400.0, 0.0, 0.0, 800.0, 800.0, 720, 1600) is None

    # Normal scroll (GTK4 wheel-up is -dy -> positive wire dy)
    msg = translate_scroll_event(400.0, 400.0, 0.0, -1.0, 800.0, 800.0, 720, 1600)
    assert msg is not None
    assert msg["type"] == "input_event"
    assert msg["payload"] == {
        "kind": "scroll",
        "x": 5000,
        "y": 5000,
        "dx": 0,
        "dy": SCROLL_STEP_NORM,
        "duration_ms": 150,
    }

    # Huge delta clamped to -10000..10000 (negated relative to GTK4 deltas)
    msg_clamped = translate_scroll_event(400.0, 400.0, 20.0, -20.0, 800.0, 800.0, 720, 1600)
    assert msg_clamped is not None
    assert msg_clamped["payload"]["dx"] == -NORM_COORD_MAX
    assert msg_clamped["payload"]["dy"] == NORM_COORD_MAX


def test_translate_key_event():
    # Ctrl/Alt/Super shortcuts ignored
    assert translate_key_event("q", "q", True) is None
    assert translate_key_event("BackSpace", "", True) is None
    assert translate_key_event("Escape", "", True) is None

    # Special keys
    assert translate_key_event("BackSpace", "", False)["payload"] == {
        "kind": "text_input",
        "text": "",
        "key": "backspace",
    }
    assert translate_key_event("Return", "\r", False)["payload"] == {
        "kind": "text_input",
        "text": "",
        "key": "enter",
    }
    assert translate_key_event("KP_Enter", "\r", False)["payload"] == {
        "kind": "text_input",
        "text": "",
        "key": "enter",
    }
    assert translate_key_event("Tab", "\t", False)["payload"] == {
        "kind": "text_input",
        "text": "",
        "key": "tab",
    }
    assert translate_key_event("Escape", "\x1b", False)["payload"] == {
        "kind": "nav_action",
        "action": "back",
    }

    # Printable ASCII and UTF-8
    assert translate_key_event("a", "a", False)["payload"] == {
        "kind": "text_input",
        "text": "a",
        "key": "",
    }
    assert translate_key_event("Unicode", "你", False)["payload"] == {
        "kind": "text_input",
        "text": "你",
        "key": "",
    }

    # Non-printable / empty
    assert translate_key_event("Shift_L", "", False) is None
    assert translate_key_event("Control_L", "\x03", False) is None
    assert translate_key_event("F5", "", False) is None
