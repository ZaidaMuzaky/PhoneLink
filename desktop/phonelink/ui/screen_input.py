"""Pure-Python coordinate mapping and input translation for ScreenView (zero `gi` imports)."""

from __future__ import annotations

import math

from phonelink.state.models import (
    GESTURE_DURATION_MAX_MS,
    MAX_TEXT_INPUT_CHARS,
    NORM_COORD_MAX,
    SWIPE_DURATION_MIN_MS,
    TAP_DURATION_MIN_MS,
    build_input_nav_action,
    build_input_scroll,
    build_input_swipe,
    build_input_tap,
    build_input_text,
)

TAP_MAX_DISTANCE_PX = 12.0
SCROLL_STEP_NORM = 1200
SCROLL_THROTTLE_MS = 60

_KEY_MAP = {
    "BackSpace": "backspace",
    "Return": "enter",
    "KP_Enter": "enter",
    "Tab": "tab",
}


def _clamp_int(value: int, low: int, high: int) -> int:
    if value < low:
        return low
    if value > high:
        return high
    return value


def _clamp_float(value: float, low: float, high: float) -> float:
    if value < low:
        return low
    if value > high:
        return high
    return value


def compute_video_rect(
    widget_w: float,
    widget_h: float,
    video_w: int,
    video_h: int,
) -> tuple[float, float, float, float]:
    """Compute `(offset_x, offset_y, draw_w, draw_h)` for `CONTAIN` letterboxing."""
    if widget_w <= 0 or widget_h <= 0 or video_w <= 0 or video_h <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    scale = min(widget_w / video_w, widget_h / video_h)
    draw_w = video_w * scale
    draw_h = video_h * scale
    offset_x = (widget_w - draw_w) / 2.0
    offset_y = (widget_h - draw_h) / 2.0
    return (offset_x, offset_y, draw_w, draw_h)


def widget_to_norm(
    px: float,
    py: float,
    widget_w: float,
    widget_h: float,
    video_w: int,
    video_h: int,
) -> tuple[int, int] | None:
    """Convert widget pixel coords to normalized `0..NORM_COORD_MAX`, or `None` outside rect."""
    offset_x, offset_y, draw_w, draw_h = compute_video_rect(widget_w, widget_h, video_w, video_h)
    if draw_w <= 0.0 or draw_h <= 0.0:
        return None
    if px < offset_x or px > offset_x + draw_w or py < offset_y or py > offset_y + draw_h:
        return None
    nx = round(((px - offset_x) / draw_w) * NORM_COORD_MAX)
    ny = round(((py - offset_y) / draw_h) * NORM_COORD_MAX)
    return (
        _clamp_int(nx, 0, NORM_COORD_MAX),
        _clamp_int(ny, 0, NORM_COORD_MAX),
    )


def classify_pointer_gesture(
    start_px: float,
    start_py: float,
    end_px: float,
    end_py: float,
    duration_ms: int,
    widget_w: float,
    widget_h: float,
    video_w: int,
    video_h: int,
) -> dict | None:
    """Classify a pointer drag into a canonical `tap` or `swipe` `input_event` message."""
    start_norm = widget_to_norm(start_px, start_py, widget_w, widget_h, video_w, video_h)
    if start_norm is None:
        return None
    sx, sy = start_norm

    dist = math.hypot(end_px - start_px, end_py - start_py)
    if dist <= TAP_MAX_DISTANCE_PX:
        clamped_dur = _clamp_int(int(duration_ms), TAP_DURATION_MIN_MS, GESTURE_DURATION_MAX_MS)
        return build_input_tap(sx, sy, clamped_dur)

    offset_x, offset_y, draw_w, draw_h = compute_video_rect(widget_w, widget_h, video_w, video_h)
    clamped_end_x = _clamp_float(end_px, offset_x, offset_x + draw_w)
    clamped_end_y = _clamp_float(end_py, offset_y, offset_y + draw_h)
    end_norm = widget_to_norm(clamped_end_x, clamped_end_y, widget_w, widget_h, video_w, video_h)
    if end_norm is None:
        return None
    ex, ey = end_norm
    clamped_dur = _clamp_int(int(duration_ms), SWIPE_DURATION_MIN_MS, GESTURE_DURATION_MAX_MS)
    return build_input_swipe(sx, sy, ex, ey, clamped_dur)


def translate_scroll_event(
    px: float,
    py: float,
    dx: float,
    dy: float,
    widget_w: float,
    widget_h: float,
    video_w: int,
    video_h: int,
) -> dict | None:
    """Translate a scroll event at widget coords `(px, py)` into a canonical `scroll` message."""
    pos = widget_to_norm(px, py, widget_w, widget_h, video_w, video_h)
    if pos is None:
        return None
    nx, ny = pos
    ndx = _clamp_int(round(-dx * SCROLL_STEP_NORM), -NORM_COORD_MAX, NORM_COORD_MAX)
    ndy = _clamp_int(round(-dy * SCROLL_STEP_NORM), -NORM_COORD_MAX, NORM_COORD_MAX)
    if ndx == 0 and ndy == 0:
        return None
    return build_input_scroll(nx, ny, ndx, ndy, 150)


def translate_key_event(
    keyval_name: str,
    unicode_char: str,
    has_ctrl_alt_super: bool,
) -> dict | None:
    """Translate a GDK key press into a canonical `text_input` or `nav_action` message."""
    if has_ctrl_alt_super:
        return None
    if keyval_name == "Escape":
        return build_input_nav_action("back")
    mapped_key = _KEY_MAP.get(keyval_name)
    if mapped_key is not None:
        return build_input_text(key=mapped_key)
    if unicode_char and unicode_char.isprintable():
        return build_input_text(text=unicode_char[:MAX_TEXT_INPUT_CHARS])
    return None
