"""Typed Plan 2 state dataclasses, wire payload parsers, and command builders."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass, field

from phonelink.protocol.framing import ProtocolError, make_message
from phonelink.transfer.naming import is_valid_transfer_id

MAX_TITLE_CHARS = 512
MAX_BODY_CHARS = 2048
MAX_ICON_PNG_BYTES = 32_768
MAX_APPS_FRAME_BYTES = 768_000
MAX_SYNC_NOTIFICATIONS = 100

PLAN2_MESSAGE_TYPES = frozenset({
    "device_status",
    "lock_state",
    "quick_toggle",
    "quick_toggle_state",
    "media_metadata",
    "media_action",
    "notification_sync",
    "notification_post",
    "notification_dismiss",
    "notification_reply",
    "notification_apps",
    "notification_filter_update",
})

RINGER_MODES = frozenset({"normal", "vibrate", "silent"})
PLAYBACK_STATES = frozenset({"playing", "paused", "stopped", "buffering", "none"})
MEDIA_ACTIONS = frozenset({"play", "pause", "play_pause", "next", "previous"})
TOGGLE_TARGETS = frozenset({"dnd", "ringer"})
TOGGLE_REASONS = frozenset({"ok", "missing_dnd_access", "unsupported", "error"})
DISMISS_SOURCES = frozenset({"desktop", "android"})
DND_TOGGLE_VALUES = frozenset({"on", "off"})


@dataclass(frozen=True)
class DeviceStatus:
    """Current battery, Wi-Fi, DND, and ringer status reported by Android."""

    battery_pct: int
    charging: bool
    wifi_connected: bool
    wifi_ssid: str
    wifi_signal: int
    dnd_enabled: bool
    ringer_mode: str
    dnd_access: bool


@dataclass(frozen=True)
class LockState:
    """Phone keyguard lock and screen-on state."""

    locked: bool
    screen_on: bool


@dataclass(frozen=True)
class QuickToggleResult:
    """Outcome and authoritative phone state returned after a quick_toggle."""

    target: str
    applied: bool
    reason: str
    dnd_enabled: bool
    ringer_mode: str
    dnd_access: bool


@dataclass(frozen=True)
class MediaMetadata:
    """Now Playing media session metadata and transport capabilities."""

    active: bool
    package_name: str
    app_name: str
    title: str
    artist: str
    album: str
    playback_state: str
    can_play_pause: bool
    can_next: bool
    can_previous: bool

    @classmethod
    def inactive(cls) -> MediaMetadata:
        """Return the canonical inactive media state."""
        return cls(
            active=False,
            package_name="",
            app_name="",
            title="",
            artist="",
            album="",
            playback_state="none",
            can_play_pause=False,
            can_next=False,
            can_previous=False,
        )


@dataclass(frozen=True)
class NotificationItem:
    """Normalized phone notification entry."""

    key: str
    package_name: str
    app_name: str
    title: str
    body: str
    post_time: int
    clearable: bool
    ongoing: bool
    can_reply: bool
    reply_label: str
    icon_png_b64: str = ""


@dataclass(frozen=True)
class AppFilterEntry:
    """Per-app notification filter entry from Android's installed app catalog."""

    package_name: str
    app_name: str
    allowed: bool
    icon_png_b64: str = ""


@dataclass(frozen=True)
class NotificationFilterState:
    """Complete per-app notification filter state including catalog and overrides."""

    default_allow: bool = True
    apps: tuple[AppFilterEntry, ...] = ()
    overrides: dict[str, bool] = field(default_factory=dict)


def _require_dict(obj: object, name: str) -> dict:
    if not isinstance(obj, dict):
        raise ProtocolError(f"{name} must be a JSON object")
    return obj


def _require_bool(payload: dict, key: str) -> bool:
    val = payload.get(key)
    if type(val) is not bool:
        raise ProtocolError(f"Field '{key}' must be a boolean")
    return val


def _optional_bool(payload: dict, key: str, default: bool) -> bool:
    if key not in payload:
        return default
    return _require_bool(payload, key)


def _require_int(
    payload: dict,
    key: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    val = payload.get(key)
    if type(val) is not int:
        raise ProtocolError(f"Field '{key}' must be an integer")
    if min_value is not None and val < min_value:
        raise ProtocolError(f"Field '{key}' must be >= {min_value}, got {val}")
    if max_value is not None and val > max_value:
        raise ProtocolError(f"Field '{key}' must be <= {max_value}, got {val}")
    return val


def _require_str(payload: dict, key: str, *, allow_empty: bool = True) -> str:
    val = payload.get(key)
    if not isinstance(val, str):
        raise ProtocolError(f"Field '{key}' must be a string")
    if not allow_empty and not val.strip():
        raise ProtocolError(f"Field '{key}' must be a non-blank string")
    return val


def _optional_str(payload: dict, key: str, default: str = "") -> str:
    if key not in payload:
        return default
    return _require_str(payload, key, allow_empty=True)


def _require_enum(value: str, allowed: frozenset[str], label: str) -> str:
    if value not in allowed:
        raise ProtocolError(f"Invalid {label} {value!r}; expected one of {sorted(allowed)}")
    return value


def parse_device_status(payload: object) -> DeviceStatus:
    """Parse and validate a `device_status` payload."""
    data = _require_dict(payload, "device_status")
    ringer_mode = _require_enum(_require_str(data, "ringer_mode"), RINGER_MODES, "ringer_mode")
    return DeviceStatus(
        battery_pct=_require_int(data, "battery_pct", min_value=-1, max_value=100),
        charging=_require_bool(data, "charging"),
        wifi_connected=_require_bool(data, "wifi_connected"),
        wifi_ssid=_optional_str(data, "wifi_ssid", ""),
        wifi_signal=_require_int(data, "wifi_signal", min_value=0, max_value=4),
        dnd_enabled=_require_bool(data, "dnd_enabled"),
        ringer_mode=ringer_mode,
        dnd_access=_optional_bool(data, "dnd_access", False),
    )


def parse_lock_state(payload: object) -> LockState:
    """Parse and validate a `lock_state` payload."""
    data = _require_dict(payload, "lock_state")
    return LockState(
        locked=_require_bool(data, "locked"),
        screen_on=_require_bool(data, "screen_on"),
    )


def parse_quick_toggle_state(payload: object) -> QuickToggleResult:
    """Parse and validate a `quick_toggle_state` payload."""
    data = _require_dict(payload, "quick_toggle_state")
    return QuickToggleResult(
        target=_require_enum(_require_str(data, "target"), TOGGLE_TARGETS, "target"),
        applied=_require_bool(data, "applied"),
        reason=_require_enum(_require_str(data, "reason"), TOGGLE_REASONS, "reason"),
        dnd_enabled=_require_bool(data, "dnd_enabled"),
        ringer_mode=_require_enum(_require_str(data, "ringer_mode"), RINGER_MODES, "ringer_mode"),
        dnd_access=_optional_bool(data, "dnd_access", False),
    )


def parse_media_metadata(payload: object) -> MediaMetadata:
    """Parse and validate a `media_metadata` payload."""
    data = _require_dict(payload, "media_metadata")
    active = _require_bool(data, "active")
    playback_state = _require_enum(
        _optional_str(data, "playback_state", "none"),
        PLAYBACK_STATES,
        "playback_state",
    )
    if not active and len(data) == 1:
        return MediaMetadata.inactive()
    return MediaMetadata(
        active=active,
        package_name=_optional_str(data, "package_name", ""),
        app_name=_optional_str(data, "app_name", ""),
        title=_optional_str(data, "title", ""),
        artist=_optional_str(data, "artist", ""),
        album=_optional_str(data, "album", ""),
        playback_state=playback_state,
        can_play_pause=_optional_bool(data, "can_play_pause", False),
        can_next=_optional_bool(data, "can_next", False),
        can_previous=_optional_bool(data, "can_previous", False),
    )


def parse_notification_item(payload: object) -> NotificationItem:
    """Parse and validate a single notification item object."""
    data = _require_dict(payload, "notification")
    return NotificationItem(
        key=_require_str(data, "key", allow_empty=False),
        package_name=_require_str(data, "package_name", allow_empty=False),
        app_name=_optional_str(data, "app_name", ""),
        title=_optional_str(data, "title", "")[:MAX_TITLE_CHARS],
        body=_optional_str(data, "body", "")[:MAX_BODY_CHARS],
        post_time=_require_int(data, "post_time"),
        clearable=_optional_bool(data, "clearable", True),
        ongoing=_optional_bool(data, "ongoing", False),
        can_reply=_optional_bool(data, "can_reply", False),
        reply_label=_optional_str(data, "reply_label", ""),
        icon_png_b64=_optional_str(data, "icon_png_b64", ""),
    )


def parse_notification_sync(payload: object) -> list[NotificationItem]:
    """Parse and validate a `notification_sync` payload (capped at 100 items)."""
    data = _require_dict(payload, "notification_sync")
    raw_items = data.get("notifications")
    if not isinstance(raw_items, list):
        raise ProtocolError("Field 'notifications' must be a JSON array")
    return [parse_notification_item(entry) for entry in raw_items[:MAX_SYNC_NOTIFICATIONS]]


def parse_notification_post(payload: object) -> NotificationItem:
    """Parse and validate a `notification_post` payload."""
    data = _require_dict(payload, "notification_post")
    return parse_notification_item(data.get("notification"))


def parse_notification_dismiss(payload: object) -> tuple[str, str]:
    """Parse and validate a `notification_dismiss` payload into `(key, source)`."""
    data = _require_dict(payload, "notification_dismiss")
    key = _require_str(data, "key", allow_empty=False)
    source = _require_enum(
        _optional_str(data, "source", "android"),
        DISMISS_SOURCES,
        "source",
    )
    return key, source


def parse_notification_apps(payload: object) -> NotificationFilterState:
    """Parse and validate a `notification_apps` payload."""
    data = _require_dict(payload, "notification_apps")
    default_allow = _require_bool(data, "default_allow")
    raw_apps = data.get("apps")
    if not isinstance(raw_apps, list):
        raise ProtocolError("Field 'apps' must be a JSON array")

    entries: list[AppFilterEntry] = []
    overrides: dict[str, bool] = {}
    for entry in raw_apps:
        app_obj = _require_dict(entry, "app")
        pkg = _require_str(app_obj, "package_name", allow_empty=False)
        allowed = _require_bool(app_obj, "allowed")
        app_name = _optional_str(app_obj, "app_name", pkg)
        icon_png_b64 = _optional_str(app_obj, "icon_png_b64", "")
        entries.append(
            AppFilterEntry(
                package_name=pkg,
                app_name=app_name,
                allowed=allowed,
                icon_png_b64=icon_png_b64,
            )
        )
        if allowed != default_allow:
            overrides[pkg] = allowed

    sorted_overrides = {pkg: overrides[pkg] for pkg in sorted(overrides)}
    return NotificationFilterState(
        default_allow=default_allow,
        apps=tuple(entries),
        overrides=sorted_overrides,
    )


def parse_notification_filter_update(payload: object) -> tuple[bool, dict[str, bool]]:
    """Parse and validate a `notification_filter_update` payload into `(default_allow, overrides)`."""
    data = _require_dict(payload, "notification_filter_update")
    default_allow = _require_bool(data, "default_allow")
    raw_overrides = data.get("overrides", {})
    if not isinstance(raw_overrides, dict):
        raise ProtocolError("Field 'overrides' must be a JSON object")

    validated: dict[str, bool] = {}
    for key, value in raw_overrides.items():
        if not isinstance(key, str) or not key.strip():
            raise ProtocolError("Override package_name keys must be non-blank strings")
        if type(value) is not bool:
            raise ProtocolError(f"Override value for {key!r} must be a boolean")
        validated[key] = value

    return default_allow, {pkg: validated[pkg] for pkg in sorted(validated)}


def build_quick_toggle(
    target: str,
    value: str,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `quick_toggle` control message."""
    _require_enum(target, TOGGLE_TARGETS, "target")
    if target == "dnd":
        _require_enum(value, DND_TOGGLE_VALUES, "dnd toggle value")
    else:
        _require_enum(value, RINGER_MODES, "ringer toggle value")
    return make_message(
        "quick_toggle",
        {"target": target, "value": value},
        msg_id=msg_id,
        ts=ts,
    )


def build_media_action(
    action: str,
    package_name: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `media_action` control message."""
    _require_enum(action, MEDIA_ACTIONS, "action")
    if not isinstance(package_name, str):
        raise ProtocolError("Field 'package_name' must be a string")
    return make_message(
        "media_action",
        {"action": action, "package_name": package_name},
        msg_id=msg_id,
        ts=ts,
    )


def build_notification_dismiss(
    key: str,
    source: str = "desktop",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `notification_dismiss` control message."""
    if not isinstance(key, str) or not key.strip():
        raise ProtocolError("Field 'key' must be a non-blank string")
    _require_enum(source, DISMISS_SOURCES, "source")
    return make_message(
        "notification_dismiss",
        {"key": key, "source": source},
        msg_id=msg_id,
        ts=ts,
    )


def build_notification_reply(
    key: str,
    text: str,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `notification_reply` control message."""
    if not isinstance(key, str) or not key.strip():
        raise ProtocolError("Field 'key' must be a non-blank string")
    if not isinstance(text, str) or not text.strip():
        raise ProtocolError("Field 'text' must be a non-blank string")
    return make_message(
        "notification_reply",
        {"key": key, "text": text},
        msg_id=msg_id,
        ts=ts,
    )


def build_notification_filter_update(
    default_allow: bool,
    overrides: dict[str, bool],
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `notification_filter_update` message with sorted override keys."""
    if type(default_allow) is not bool:
        raise ProtocolError("Field 'default_allow' must be a boolean")
    if not isinstance(overrides, dict):
        raise ProtocolError("Field 'overrides' must be a mapping")

    cleaned: dict[str, bool] = {}
    for pkg, allowed in overrides.items():
        if not isinstance(pkg, str) or not pkg.strip():
            raise ProtocolError("Override package_name keys must be non-blank strings")
        if type(allowed) is not bool:
            raise ProtocolError(f"Override value for {pkg!r} must be a boolean")
        cleaned[pkg] = allowed

    sorted_overrides = {pkg: cleaned[pkg] for pkg in sorted(cleaned)}
    return make_message(
        "notification_filter_update",
        {"default_allow": default_allow, "overrides": sorted_overrides},
        msg_id=msg_id,
        ts=ts,
    )


# --- Plan 3: Screen Mirroring & Remote Control ---

NORM_COORD_MAX = 10_000
MAX_TEXT_INPUT_CHARS = 512

SCREEN_MAX_SIZE_MIN = 360
SCREEN_MAX_SIZE_MAX = 2_160
SCREEN_FPS_MIN = 15
SCREEN_FPS_MAX = 60
SCREEN_BITRATE_MIN = 500_000
SCREEN_BITRATE_MAX = 12_000_000
SCREEN_DIM_MAX = 4_320

TAP_DURATION_MIN_MS = 10
SWIPE_DURATION_MIN_MS = 20
SCROLL_DURATION_MIN_MS = 20
GESTURE_DURATION_MAX_MS = 2_000

PLAN3_MESSAGE_TYPES = frozenset({
    "screen_start",
    "screen_stop",
    "screen_config",
    "request_keyframe",
    "input_event",
})

SCREEN_STOP_REASONS = frozenset({
    "user_stopped",
    "projection_stopped",
    "permission_denied",
    "phone_locked",
    "encoder_error",
    "disconnected",
})

SCREEN_STATES = frozenset({
    "idle",
    "awaiting_permission",
    "streaming",
    "stopped",
    "error",
})

SCREEN_ROTATIONS = frozenset({0, 90, 180, 270})

INPUT_EVENT_KINDS = frozenset({
    "tap",
    "swipe",
    "scroll",
    "nav_action",
    "text_input",
})

NAV_ACTIONS = frozenset({"back", "home", "recents"})
INPUT_KEYS = frozenset({"", "backspace", "enter", "tab"})


@dataclass(frozen=True)
class ScreenStartRequest:
    """Parameters sent by Desktop to start screen mirroring on Android."""

    max_size: int
    fps: int
    bitrate_bps: int


@dataclass(frozen=True)
class ScreenStopNotice:
    """Stop reason exchanged in `screen_stop`."""

    reason: str


@dataclass(frozen=True)
class ScreenConfig:
    """Current screen mirroring stream state and geometry reported by Android."""

    active: bool
    width: int
    height: int
    rotation: int
    accessibility_enabled: bool
    state: str
    reason: str = ""

    @classmethod
    def idle(cls) -> ScreenConfig:
        """Return the canonical idle screen mirroring configuration."""
        return cls(
            active=False,
            width=0,
            height=0,
            rotation=0,
            accessibility_enabled=False,
            state="idle",
            reason="",
        )


@dataclass(frozen=True)
class InputEvent:
    """Normalized remote input event sent from Desktop to Android."""

    kind: str
    x: int = 0
    y: int = 0
    end_x: int = 0
    end_y: int = 0
    dx: int = 0
    dy: int = 0
    duration_ms: int = 0
    action: str = ""
    text: str = ""
    key: str = ""


def _validate_int_range(value: object, name: str, min_value: int, max_value: int) -> int:
    if type(value) is not int:
        raise ProtocolError(f"Field '{name}' must be an integer")
    if value < min_value or value > max_value:
        raise ProtocolError(f"Field '{name}' must be in {min_value}..{max_value}, got {value}")
    return value


def _validate_text_input_xor(text: str, key: str) -> None:
    if not isinstance(text, str):
        raise ProtocolError("Field 'text' must be a string")
    if not isinstance(key, str):
        raise ProtocolError("Field 'key' must be a string")
    if len(text) > MAX_TEXT_INPUT_CHARS:
        raise ProtocolError(
            f"Field 'text' exceeds {MAX_TEXT_INPUT_CHARS} characters (got {len(text)})"
        )
    _require_enum(key, INPUT_KEYS, "key")
    has_text = bool(text)
    has_key = bool(key)
    if has_text == has_key:
        raise ProtocolError("text_input requires exactly one of 'text' or 'key' to be non-empty")


def parse_screen_start(payload: object) -> ScreenStartRequest:
    """Parse and validate a `screen_start` payload."""
    data = _require_dict(payload, "screen_start")
    return ScreenStartRequest(
        max_size=_require_int(data, "max_size", min_value=SCREEN_MAX_SIZE_MIN, max_value=SCREEN_MAX_SIZE_MAX),
        fps=_require_int(data, "fps", min_value=SCREEN_FPS_MIN, max_value=SCREEN_FPS_MAX),
        bitrate_bps=_require_int(data, "bitrate_bps", min_value=SCREEN_BITRATE_MIN, max_value=SCREEN_BITRATE_MAX),
    )


def parse_screen_stop(payload: object) -> ScreenStopNotice:
    """Parse and validate a `screen_stop` payload."""
    data = _require_dict(payload, "screen_stop")
    reason = _require_enum(_require_str(data, "reason"), SCREEN_STOP_REASONS, "screen_stop reason")
    return ScreenStopNotice(reason=reason)


def parse_screen_config(payload: object) -> ScreenConfig:
    """Parse and validate a `screen_config` payload."""
    data = _require_dict(payload, "screen_config")
    rotation = _require_int(data, "rotation")
    if rotation not in SCREEN_ROTATIONS:
        raise ProtocolError(
            f"Invalid rotation {rotation!r}; expected one of {sorted(SCREEN_ROTATIONS)}"
        )
    state = _require_enum(_require_str(data, "state"), SCREEN_STATES, "screen state")
    return ScreenConfig(
        active=_require_bool(data, "active"),
        width=_require_int(data, "width", min_value=0, max_value=SCREEN_DIM_MAX),
        height=_require_int(data, "height", min_value=0, max_value=SCREEN_DIM_MAX),
        rotation=rotation,
        accessibility_enabled=_require_bool(data, "accessibility_enabled"),
        state=state,
        reason=_optional_str(data, "reason", ""),
    )


def parse_request_keyframe(payload: object) -> None:
    """Parse and validate a `request_keyframe` payload."""
    _require_dict(payload, "request_keyframe")
    return None


def parse_input_event(payload: object) -> InputEvent:
    """Parse and validate an `input_event` payload."""
    data = _require_dict(payload, "input_event")
    kind = _require_enum(_require_str(data, "kind"), INPUT_EVENT_KINDS, "input_event kind")
    if kind == "tap":
        return InputEvent(
            kind="tap",
            x=_require_int(data, "x", min_value=0, max_value=NORM_COORD_MAX),
            y=_require_int(data, "y", min_value=0, max_value=NORM_COORD_MAX),
            duration_ms=_require_int(
                data, "duration_ms", min_value=TAP_DURATION_MIN_MS, max_value=GESTURE_DURATION_MAX_MS
            ),
        )
    if kind == "swipe":
        return InputEvent(
            kind="swipe",
            x=_require_int(data, "x", min_value=0, max_value=NORM_COORD_MAX),
            y=_require_int(data, "y", min_value=0, max_value=NORM_COORD_MAX),
            end_x=_require_int(data, "end_x", min_value=0, max_value=NORM_COORD_MAX),
            end_y=_require_int(data, "end_y", min_value=0, max_value=NORM_COORD_MAX),
            duration_ms=_require_int(
                data, "duration_ms", min_value=SWIPE_DURATION_MIN_MS, max_value=GESTURE_DURATION_MAX_MS
            ),
        )
    if kind == "scroll":
        return InputEvent(
            kind="scroll",
            x=_require_int(data, "x", min_value=0, max_value=NORM_COORD_MAX),
            y=_require_int(data, "y", min_value=0, max_value=NORM_COORD_MAX),
            dx=_require_int(data, "dx", min_value=-NORM_COORD_MAX, max_value=NORM_COORD_MAX),
            dy=_require_int(data, "dy", min_value=-NORM_COORD_MAX, max_value=NORM_COORD_MAX),
            duration_ms=_require_int(
                data, "duration_ms", min_value=SCROLL_DURATION_MIN_MS, max_value=GESTURE_DURATION_MAX_MS
            ),
        )
    if kind == "nav_action":
        action = _require_enum(_require_str(data, "action"), NAV_ACTIONS, "nav_action")
        return InputEvent(kind="nav_action", action=action)

    text = _optional_str(data, "text", "")
    key = _optional_str(data, "key", "")
    _validate_text_input_xor(text, key)
    return InputEvent(kind="text_input", text=text, key=key)


def build_screen_start(
    max_size: int = 1080,
    fps: int = 30,
    bitrate_bps: int = 4_000_000,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `screen_start` control message."""
    return make_message(
        "screen_start",
        {
            "max_size": _validate_int_range(max_size, "max_size", SCREEN_MAX_SIZE_MIN, SCREEN_MAX_SIZE_MAX),
            "fps": _validate_int_range(fps, "fps", SCREEN_FPS_MIN, SCREEN_FPS_MAX),
            "bitrate_bps": _validate_int_range(bitrate_bps, "bitrate_bps", SCREEN_BITRATE_MIN, SCREEN_BITRATE_MAX),
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_screen_stop(
    reason: str = "user_stopped",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `screen_stop` control message."""
    if not isinstance(reason, str):
        raise ProtocolError("Field 'reason' must be a string")
    _require_enum(reason, SCREEN_STOP_REASONS, "screen_stop reason")
    return make_message("screen_stop", {"reason": reason}, msg_id=msg_id, ts=ts)


def build_request_keyframe(
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `request_keyframe` control message."""
    return make_message("request_keyframe", {}, msg_id=msg_id, ts=ts)


def build_input_tap(
    x: int,
    y: int,
    duration_ms: int = 50,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `input_event` (`tap`) control message."""
    return make_message(
        "input_event",
        {
            "kind": "tap",
            "x": _validate_int_range(x, "x", 0, NORM_COORD_MAX),
            "y": _validate_int_range(y, "y", 0, NORM_COORD_MAX),
            "duration_ms": _validate_int_range(
                duration_ms, "duration_ms", TAP_DURATION_MIN_MS, GESTURE_DURATION_MAX_MS
            ),
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_input_swipe(
    x: int,
    y: int,
    end_x: int,
    end_y: int,
    duration_ms: int = 250,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `input_event` (`swipe`) control message."""
    return make_message(
        "input_event",
        {
            "kind": "swipe",
            "x": _validate_int_range(x, "x", 0, NORM_COORD_MAX),
            "y": _validate_int_range(y, "y", 0, NORM_COORD_MAX),
            "end_x": _validate_int_range(end_x, "end_x", 0, NORM_COORD_MAX),
            "end_y": _validate_int_range(end_y, "end_y", 0, NORM_COORD_MAX),
            "duration_ms": _validate_int_range(
                duration_ms, "duration_ms", SWIPE_DURATION_MIN_MS, GESTURE_DURATION_MAX_MS
            ),
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_input_scroll(
    x: int,
    y: int,
    dx: int,
    dy: int,
    duration_ms: int = 150,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `input_event` (`scroll`) control message."""
    return make_message(
        "input_event",
        {
            "kind": "scroll",
            "x": _validate_int_range(x, "x", 0, NORM_COORD_MAX),
            "y": _validate_int_range(y, "y", 0, NORM_COORD_MAX),
            "dx": _validate_int_range(dx, "dx", -NORM_COORD_MAX, NORM_COORD_MAX),
            "dy": _validate_int_range(dy, "dy", -NORM_COORD_MAX, NORM_COORD_MAX),
            "duration_ms": _validate_int_range(
                duration_ms, "duration_ms", SCROLL_DURATION_MIN_MS, GESTURE_DURATION_MAX_MS
            ),
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_input_nav_action(
    action: str,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `input_event` (`nav_action`) control message."""
    if not isinstance(action, str):
        raise ProtocolError("Field 'action' must be a string")
    _require_enum(action, NAV_ACTIONS, "nav_action")
    return make_message(
        "input_event",
        {"kind": "nav_action", "action": action},
        msg_id=msg_id,
        ts=ts,
    )


def build_input_text(
    text: str = "",
    key: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `input_event` (`text_input`) control message."""
    _validate_text_input_xor(text, key)
    return make_message(
        "input_event",
        {"kind": "text_input", "text": text, "key": key},
        msg_id=msg_id,
        ts=ts,
    )


# --- Phase 2 Plan 1: File Transfer ---

TRANSFER_MAX_BYTES_FILE = 4_294_967_296
TRANSFER_MAX_BYTES_CLIPBOARD_IMAGE = 20_971_520
TRANSFER_MAX_BYTES_PHOTO = 104_857_600

TRANSFER_MAX_BYTES_BY_PURPOSE: dict[str, int] = {
    "file": TRANSFER_MAX_BYTES_FILE,
    "clipboard_image": TRANSFER_MAX_BYTES_CLIPBOARD_IMAGE,
    "photo": TRANSFER_MAX_BYTES_PHOTO,
}

PHASE2_PLAN1_MESSAGE_TYPES = frozenset({
    "transfer_offer",
    "transfer_accept",
    "transfer_cancel",
    "transfer_complete",
})

TRANSFER_DIRECTIONS = frozenset({"phone_to_desktop", "desktop_to_phone"})
TRANSFER_PURPOSES = frozenset({"file", "clipboard_image", "photo"})
TRANSFER_ACCEPT_REASONS = frozenset({
    "ok",
    "rejected",
    "too_large",
    "busy",
    "unsupported",
    "storage_error",
    "not_found",
})
TRANSFER_CANCEL_REASONS = frozenset({
    "user_cancelled",
    "disconnected",
    "io_error",
    "checksum_mismatch",
    "timeout",
})
TRANSFER_STATUSES = frozenset({"completed", "failed", "cancelled"})

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)


@dataclass(frozen=True)
class TransferOffer:
    """Negotiated file/image transfer offer."""

    transfer_id: str
    direction: str
    purpose: str
    filename: str
    mime_type: str
    size_bytes: int
    photo_id: str = ""


@dataclass(frozen=True)
class TransferAccept:
    """Acceptance or rejection decision for a `transfer_offer`."""

    transfer_id: str
    accepted: bool
    reason: str


@dataclass(frozen=True)
class TransferCancel:
    """Cancellation notice for an in-flight transfer."""

    transfer_id: str
    reason: str


@dataclass(frozen=True)
class TransferComplete:
    """Terminal transfer outcome report."""

    transfer_id: str
    status: str
    bytes_transferred: int
    sha256: str
    saved_name: str
    error: str


def _validate_transfer_id(value: object) -> str:
    if not isinstance(value, str) or not is_valid_transfer_id(value):
        raise ProtocolError(f"Invalid transfer_id: {value!r}")
    return value


def _validate_sha256(value: object) -> str:
    if not isinstance(value, str):
        raise ProtocolError("Field 'sha256' must be a string")
    if value and _SHA256_HEX_RE.match(value) is None:
        raise ProtocolError(f"Field 'sha256' must be empty or 64 lowercase hex chars, got {value!r}")
    return value


def parse_transfer_offer(payload: object) -> TransferOffer:
    """Parse and validate a `transfer_offer` payload."""
    data = _require_dict(payload, "transfer_offer")
    transfer_id = _validate_transfer_id(data.get("transfer_id"))
    direction = _require_enum(_require_str(data, "direction"), TRANSFER_DIRECTIONS, "direction")
    purpose = _require_enum(_require_str(data, "purpose"), TRANSFER_PURPOSES, "purpose")
    filename = _require_str(data, "filename", allow_empty=False)
    mime_type = _optional_str(data, "mime_type", "")
    max_size = TRANSFER_MAX_BYTES_BY_PURPOSE[purpose]
    size_bytes = _require_int(data, "size_bytes", min_value=0, max_value=max_size)
    photo_id = _optional_str(data, "photo_id", "")
    return TransferOffer(
        transfer_id=transfer_id,
        direction=direction,
        purpose=purpose,
        filename=filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        photo_id=photo_id,
    )


def parse_transfer_accept(payload: object) -> TransferAccept:
    """Parse and validate a `transfer_accept` payload."""
    data = _require_dict(payload, "transfer_accept")
    return TransferAccept(
        transfer_id=_validate_transfer_id(data.get("transfer_id")),
        accepted=_require_bool(data, "accepted"),
        reason=_require_enum(_require_str(data, "reason"), TRANSFER_ACCEPT_REASONS, "transfer_accept reason"),
    )


def parse_transfer_cancel(payload: object) -> TransferCancel:
    """Parse and validate a `transfer_cancel` payload."""
    data = _require_dict(payload, "transfer_cancel")
    return TransferCancel(
        transfer_id=_validate_transfer_id(data.get("transfer_id")),
        reason=_require_enum(_require_str(data, "reason"), TRANSFER_CANCEL_REASONS, "transfer_cancel reason"),
    )


def parse_transfer_complete(payload: object) -> TransferComplete:
    """Parse and validate a `transfer_complete` payload."""
    data = _require_dict(payload, "transfer_complete")
    return TransferComplete(
        transfer_id=_validate_transfer_id(data.get("transfer_id")),
        status=_require_enum(_require_str(data, "status"), TRANSFER_STATUSES, "transfer status"),
        bytes_transferred=_require_int(data, "bytes_transferred", min_value=0, max_value=TRANSFER_MAX_BYTES_FILE),
        sha256=_validate_sha256(_optional_str(data, "sha256", "")),
        saved_name=_optional_str(data, "saved_name", ""),
        error=_optional_str(data, "error", ""),
    )


def build_transfer_offer(
    transfer_id: str,
    direction: str,
    purpose: str,
    filename: str,
    mime_type: str,
    size_bytes: int,
    photo_id: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `transfer_offer` control message."""
    _validate_transfer_id(transfer_id)
    if not isinstance(direction, str):
        raise ProtocolError("Field 'direction' must be a string")
    _require_enum(direction, TRANSFER_DIRECTIONS, "direction")
    if not isinstance(purpose, str):
        raise ProtocolError("Field 'purpose' must be a string")
    _require_enum(purpose, TRANSFER_PURPOSES, "purpose")
    if not isinstance(filename, str) or not filename.strip():
        raise ProtocolError("Field 'filename' must be a non-blank string")
    if not isinstance(mime_type, str):
        raise ProtocolError("Field 'mime_type' must be a string")
    _validate_int_range(size_bytes, "size_bytes", 0, TRANSFER_MAX_BYTES_BY_PURPOSE[purpose])
    if not isinstance(photo_id, str):
        raise ProtocolError("Field 'photo_id' must be a string")
    return make_message(
        "transfer_offer",
        {
            "transfer_id": transfer_id,
            "direction": direction,
            "purpose": purpose,
            "filename": filename,
            "mime_type": mime_type,
            "size_bytes": size_bytes,
            "photo_id": photo_id,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_transfer_accept(
    transfer_id: str,
    accepted: bool,
    reason: str = "ok",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `transfer_accept` control message."""
    _validate_transfer_id(transfer_id)
    if type(accepted) is not bool:
        raise ProtocolError("Field 'accepted' must be a boolean")
    if not isinstance(reason, str):
        raise ProtocolError("Field 'reason' must be a string")
    _require_enum(reason, TRANSFER_ACCEPT_REASONS, "transfer_accept reason")
    return make_message(
        "transfer_accept",
        {
            "transfer_id": transfer_id,
            "accepted": accepted,
            "reason": reason,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_transfer_cancel(
    transfer_id: str,
    reason: str = "user_cancelled",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `transfer_cancel` control message."""
    _validate_transfer_id(transfer_id)
    if not isinstance(reason, str):
        raise ProtocolError("Field 'reason' must be a string")
    _require_enum(reason, TRANSFER_CANCEL_REASONS, "transfer_cancel reason")
    return make_message(
        "transfer_cancel",
        {
            "transfer_id": transfer_id,
            "reason": reason,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_transfer_complete(
    transfer_id: str,
    status: str,
    bytes_transferred: int,
    sha256: str = "",
    saved_name: str = "",
    error: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `transfer_complete` control message."""
    _validate_transfer_id(transfer_id)
    if not isinstance(status, str):
        raise ProtocolError("Field 'status' must be a string")
    _require_enum(status, TRANSFER_STATUSES, "transfer status")
    _validate_int_range(bytes_transferred, "bytes_transferred", 0, TRANSFER_MAX_BYTES_FILE)
    _validate_sha256(sha256)
    if not isinstance(saved_name, str):
        raise ProtocolError("Field 'saved_name' must be a string")
    if not isinstance(error, str):
        raise ProtocolError("Field 'error' must be a string")
    return make_message(
        "transfer_complete",
        {
            "transfer_id": transfer_id,
            "status": status,
            "bytes_transferred": bytes_transferred,
            "sha256": sha256,
            "saved_name": saved_name,
            "error": error,
        },
        msg_id=msg_id,
        ts=ts,
    )


# --- Phase 2 Plan 2: Shared Clipboard ---

MAX_CLIPBOARD_TEXT_BYTES = 262_144
MAX_CLIPBOARD_IMAGE_BYTES = 20_971_520

PHASE2_PLAN2_MESSAGE_TYPES = frozenset({"clipboard_sync"})
CLIPBOARD_CONTENT_TYPES = frozenset({"text", "image"})
CLIPBOARD_IMAGE_MIME_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
CLIPBOARD_SOURCES = frozenset({"desktop", "android"})


@dataclass(frozen=True)
class ClipboardSyncPayload:
    """Validated `clipboard_sync` message payload."""

    content_type: str
    text: str
    mime_type: str
    size_bytes: int
    content_hash: str
    transfer_id: str
    source: str


def _validate_clipboard_sync(
    content_type: object,
    text: object,
    mime_type: object,
    size_bytes: object,
    content_hash: object,
    transfer_id: object,
    source: object,
) -> ClipboardSyncPayload:
    if not isinstance(content_type, str):
        raise ProtocolError("Field 'content_type' must be a string")
    _require_enum(content_type, CLIPBOARD_CONTENT_TYPES, "clipboard content_type")

    if not isinstance(text, str):
        raise ProtocolError("Field 'text' must be a string")
    if not isinstance(mime_type, str):
        raise ProtocolError("Field 'mime_type' must be a string")
    if not isinstance(transfer_id, str):
        raise ProtocolError("Field 'transfer_id' must be a string")
    if not isinstance(content_hash, str) or _SHA256_HEX_RE.match(content_hash) is None:
        raise ProtocolError(
            f"Field 'content_hash' must be 64 lowercase hex chars, got {content_hash!r}"
        )
    if not isinstance(source, str):
        raise ProtocolError("Field 'source' must be a string")
    _require_enum(source, CLIPBOARD_SOURCES, "clipboard source")

    if content_type == "text":
        if mime_type != "text/plain":
            raise ProtocolError(
                f"Text clipboard_sync requires mime_type 'text/plain', got {mime_type!r}"
            )
        if transfer_id != "":
            raise ProtocolError(
                f"Text clipboard_sync requires empty transfer_id, got {transfer_id!r}"
            )
        encoded = text.encode("utf-8")
        actual_size = len(encoded)
        if actual_size > MAX_CLIPBOARD_TEXT_BYTES:
            raise ProtocolError(
                f"Text clipboard_sync exceeds {MAX_CLIPBOARD_TEXT_BYTES} UTF-8 bytes (got {actual_size})"
            )
        _validate_int_range(size_bytes, "size_bytes", 0, MAX_CLIPBOARD_TEXT_BYTES)
        if size_bytes != actual_size:
            raise ProtocolError(
                f"Text clipboard_sync size_bytes {size_bytes} does not match UTF-8 length {actual_size}"
            )
        expected_hash = hashlib.sha256(encoded).hexdigest()
        if content_hash != expected_hash:
            raise ProtocolError(
                f"Text clipboard_sync content_hash mismatch: expected {expected_hash}, got {content_hash}"
            )
    else:
        if text != "":
            raise ProtocolError("Image clipboard_sync requires empty 'text'")
        _require_enum(mime_type, CLIPBOARD_IMAGE_MIME_TYPES, "clipboard image mime_type")
        _validate_int_range(size_bytes, "size_bytes", 1, MAX_CLIPBOARD_IMAGE_BYTES)
        _validate_transfer_id(transfer_id)

    return ClipboardSyncPayload(
        content_type=content_type,
        text=text,
        mime_type=mime_type,
        size_bytes=size_bytes,  # type: ignore[arg-type]
        content_hash=content_hash,
        transfer_id=transfer_id,
        source=source,
    )


def parse_clipboard_sync(payload: object) -> ClipboardSyncPayload:
    """Parse and validate a `clipboard_sync` payload."""
    data = _require_dict(payload, "clipboard_sync")
    return _validate_clipboard_sync(
        content_type=data.get("content_type"),
        text=data.get("text"),
        mime_type=data.get("mime_type"),
        size_bytes=data.get("size_bytes"),
        content_hash=data.get("content_hash"),
        transfer_id=data.get("transfer_id"),
        source=data.get("source"),
    )


def build_clipboard_sync(
    content_type: str,
    text: str,
    mime_type: str,
    size_bytes: int,
    content_hash: str,
    transfer_id: str = "",
    source: str = "desktop",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `clipboard_sync` control message."""
    validated = _validate_clipboard_sync(
        content_type=content_type,
        text=text,
        mime_type=mime_type,
        size_bytes=size_bytes,
        content_hash=content_hash,
        transfer_id=transfer_id,
        source=source,
    )
    return make_message(
        "clipboard_sync",
        {
            "content_type": validated.content_type,
            "text": validated.text,
            "mime_type": validated.mime_type,
            "size_bytes": validated.size_bytes,
            "content_hash": validated.content_hash,
            "transfer_id": validated.transfer_id,
            "source": validated.source,
        },
        msg_id=msg_id,
        ts=ts,
    )


# --- Phase 2 Plan 3: Photos Gallery ---

PHOTOS_LIST_LIMIT_MIN = 1
PHOTOS_LIST_LIMIT_MAX = 100
PHOTO_THUMB_MAX_IDS = 20
PHOTO_THUMB_DIM_MIN = 96
PHOTO_THUMB_DIM_MAX = 512
PHOTO_THUMB_MAX_BYTES = 49_152
PHOTO_THUMB_MAX_B64_CHARS = ((PHOTO_THUMB_MAX_BYTES + 2) // 3) * 4

PHASE2_PLAN3_MESSAGE_TYPES = frozenset({
    "photos_list_request",
    "photos_list_response",
    "photo_thumbnail_request",
    "photo_thumbnail_response",
    "photo_download_request",
    "photos_changed",
})

PHOTO_THUMB_ERRORS = frozenset({"", "not_found", "permission_denied", "decode_error"})
PHOTOS_CHANGED_REASONS = frozenset({"media_store_changed", "permission_changed"})

_PHOTO_CURSOR_RE = re.compile(r"^[0-9]+:[0-9]+\Z", re.ASCII)


def is_valid_photo_cursor(cursor: str) -> bool:
    """Return True iff `cursor` matches `<nonneg_int>:<nonneg_int>` (ASCII digits only)."""
    return isinstance(cursor, str) and _PHOTO_CURSOR_RE.match(cursor) is not None


@dataclass(frozen=True)
class PhotosListRequest:
    """Paginated gallery listing request sent by Desktop."""

    limit: int
    cursor: str = ""


@dataclass(frozen=True)
class PhotoItem:
    """Metadata entry for a single photo in `photos_list_response`."""

    photo_id: str
    filename: str
    mime_type: str
    size_bytes: int
    width: int
    height: int
    date_taken_ms: int


@dataclass(frozen=True)
class PhotosListResponse:
    """Paginated photo library response reported by Android."""

    permission_granted: bool
    partial_access: bool
    photos: tuple[PhotoItem, ...]
    next_cursor: str
    has_more: bool


@dataclass(frozen=True)
class PhotoThumbnailRequest:
    """Batch thumbnail request sent by Desktop."""

    photo_ids: tuple[str, ...]
    max_dim: int


@dataclass(frozen=True)
class PhotoThumbnailResponse:
    """Single thumbnail result or error reported by Android."""

    photo_id: str
    mime_type: str
    width: int
    height: int
    data_b64: str
    error: str = ""


@dataclass(frozen=True)
class PhotoDownloadRequest:
    """Full-resolution photo download request sent by Desktop."""

    transfer_id: str
    photo_id: str


@dataclass(frozen=True)
class PhotosChangedNotice:
    """MediaStore or permission change notification sent by Android."""

    reason: str


def _validate_photo_cursor_or_empty(cursor: object, field_name: str) -> str:
    if not isinstance(cursor, str):
        raise ProtocolError(f"Field '{field_name}' must be a string")
    if cursor != "" and not is_valid_photo_cursor(cursor):
        raise ProtocolError(f"Invalid {field_name}: {cursor!r}")
    return cursor


def _validate_photo_id(photo_id: object) -> str:
    if not isinstance(photo_id, str) or not photo_id.strip():
        raise ProtocolError("Field 'photo_id' must be a non-blank string")
    return photo_id


def _validate_photo_ids(photo_ids: object) -> tuple[str, ...]:
    if not isinstance(photo_ids, (list, tuple)):
        raise ProtocolError("Field 'photo_ids' must be a JSON array")
    if len(photo_ids) < 1 or len(photo_ids) > PHOTO_THUMB_MAX_IDS:
        raise ProtocolError(
            f"Field 'photo_ids' must contain 1..{PHOTO_THUMB_MAX_IDS} items, got {len(photo_ids)}"
        )
    validated: list[str] = []
    for item in photo_ids:
        if not isinstance(item, str) or not item.strip():
            raise ProtocolError("Entries in 'photo_ids' must be non-blank strings")
        validated.append(item)
    return tuple(validated)


def _validate_thumbnail_b64(data_b64: object, error: str) -> str:
    if not isinstance(data_b64, str):
        raise ProtocolError("Field 'data_b64' must be a string")
    if error != "":
        if data_b64 != "":
            raise ProtocolError("Field 'data_b64' must be empty when 'error' is non-empty")
        return data_b64
    if data_b64 == "":
        return data_b64
    if len(data_b64) > PHOTO_THUMB_MAX_B64_CHARS:
        raise ProtocolError(
            f"Field 'data_b64' encoded length {len(data_b64)} exceeds {PHOTO_THUMB_MAX_B64_CHARS} chars"
        )
    if not data_b64.isascii():
        raise ProtocolError("Field 'data_b64' must contain ASCII base64 characters")
    try:
        decoded = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProtocolError(f"Field 'data_b64' is not valid strict base64: {exc}") from exc
    if len(decoded) > PHOTO_THUMB_MAX_BYTES:
        raise ProtocolError(
            f"Field 'data_b64' decoded size {len(decoded)} exceeds {PHOTO_THUMB_MAX_BYTES} bytes"
        )
    return data_b64


def _validate_photo_item(item: PhotoItem) -> dict:
    _validate_photo_id(item.photo_id)
    if not isinstance(item.filename, str):
        raise ProtocolError("Field 'filename' must be a string")
    if not isinstance(item.mime_type, str):
        raise ProtocolError("Field 'mime_type' must be a string")
    if type(item.size_bytes) is not int or item.size_bytes < 0:
        raise ProtocolError("Field 'size_bytes' must be an integer >= 0")
    if type(item.width) is not int or item.width < 0:
        raise ProtocolError("Field 'width' must be an integer >= 0")
    if type(item.height) is not int or item.height < 0:
        raise ProtocolError("Field 'height' must be an integer >= 0")
    if type(item.date_taken_ms) is not int or item.date_taken_ms < 0:
        raise ProtocolError("Field 'date_taken_ms' must be an integer >= 0")
    return {
        "photo_id": item.photo_id,
        "filename": item.filename,
        "mime_type": item.mime_type,
        "size_bytes": item.size_bytes,
        "width": item.width,
        "height": item.height,
        "date_taken_ms": item.date_taken_ms,
    }


def parse_photos_list_request(payload: object) -> PhotosListRequest:
    """Parse and validate a `photos_list_request` payload."""
    data = _require_dict(payload, "photos_list_request")
    limit = _require_int(data, "limit", min_value=PHOTOS_LIST_LIMIT_MIN, max_value=PHOTOS_LIST_LIMIT_MAX)
    cursor = _validate_photo_cursor_or_empty(data.get("cursor"), "cursor")
    return PhotosListRequest(limit=limit, cursor=cursor)


def parse_photo_item(payload: object) -> PhotoItem:
    """Parse and validate a single photo metadata item."""
    data = _require_dict(payload, "photo")
    return PhotoItem(
        photo_id=_require_str(data, "photo_id", allow_empty=False),
        filename=_require_str(data, "filename", allow_empty=True),
        mime_type=_require_str(data, "mime_type", allow_empty=True),
        size_bytes=_require_int(data, "size_bytes", min_value=0),
        width=_require_int(data, "width", min_value=0),
        height=_require_int(data, "height", min_value=0),
        date_taken_ms=_require_int(data, "date_taken_ms", min_value=0),
    )


def parse_photos_list_response(payload: object) -> PhotosListResponse:
    """Parse and validate a `photos_list_response` payload."""
    data = _require_dict(payload, "photos_list_response")
    permission_granted = _require_bool(data, "permission_granted")
    partial_access = _require_bool(data, "partial_access")
    raw_photos = data.get("photos")
    if not isinstance(raw_photos, list):
        raise ProtocolError("Field 'photos' must be a JSON array")
    if len(raw_photos) > PHOTOS_LIST_LIMIT_MAX:
        raise ProtocolError(
            f"Field 'photos' exceeds {PHOTOS_LIST_LIMIT_MAX} items, got {len(raw_photos)}"
        )
    photos = tuple(parse_photo_item(entry) for entry in raw_photos)
    next_cursor = _validate_photo_cursor_or_empty(data.get("next_cursor"), "next_cursor")
    has_more = _require_bool(data, "has_more")
    return PhotosListResponse(
        permission_granted=permission_granted,
        partial_access=partial_access,
        photos=photos,
        next_cursor=next_cursor,
        has_more=has_more,
    )


def parse_photo_thumbnail_request(payload: object) -> PhotoThumbnailRequest:
    """Parse and validate a `photo_thumbnail_request` payload."""
    data = _require_dict(payload, "photo_thumbnail_request")
    photo_ids = _validate_photo_ids(data.get("photo_ids"))
    max_dim = _require_int(data, "max_dim", min_value=PHOTO_THUMB_DIM_MIN, max_value=PHOTO_THUMB_DIM_MAX)
    return PhotoThumbnailRequest(photo_ids=photo_ids, max_dim=max_dim)


def parse_photo_thumbnail_response(payload: object) -> PhotoThumbnailResponse:
    """Parse and validate a `photo_thumbnail_response` payload."""
    data = _require_dict(payload, "photo_thumbnail_response")
    photo_id = _require_str(data, "photo_id", allow_empty=False)
    mime_type = _require_str(data, "mime_type", allow_empty=True)
    width = _require_int(data, "width", min_value=0)
    height = _require_int(data, "height", min_value=0)
    error = _require_enum(_require_str(data, "error", allow_empty=True), PHOTO_THUMB_ERRORS, "photo thumbnail error")
    data_b64 = _validate_thumbnail_b64(data.get("data_b64"), error)
    return PhotoThumbnailResponse(
        photo_id=photo_id,
        mime_type=mime_type,
        width=width,
        height=height,
        data_b64=data_b64,
        error=error,
    )


def parse_photo_download_request(payload: object) -> PhotoDownloadRequest:
    """Parse and validate a `photo_download_request` payload."""
    data = _require_dict(payload, "photo_download_request")
    transfer_id = _validate_transfer_id(data.get("transfer_id"))
    photo_id = _require_str(data, "photo_id", allow_empty=False)
    return PhotoDownloadRequest(transfer_id=transfer_id, photo_id=photo_id)


def parse_photos_changed(payload: object) -> PhotosChangedNotice:
    """Parse and validate a `photos_changed` payload."""
    data = _require_dict(payload, "photos_changed")
    reason = _require_enum(_require_str(data, "reason"), PHOTOS_CHANGED_REASONS, "photos_changed reason")
    return PhotosChangedNotice(reason=reason)


def build_photos_list_request(
    limit: int = 40,
    cursor: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `photos_list_request` control message."""
    validated_limit = _validate_int_range(limit, "limit", PHOTOS_LIST_LIMIT_MIN, PHOTOS_LIST_LIMIT_MAX)
    validated_cursor = _validate_photo_cursor_or_empty(cursor, "cursor")
    return make_message(
        "photos_list_request",
        {"limit": validated_limit, "cursor": validated_cursor},
        msg_id=msg_id,
        ts=ts,
    )


def build_photos_list_response(
    permission_granted: bool,
    partial_access: bool,
    photos: list[PhotoItem] | tuple[PhotoItem, ...],
    next_cursor: str,
    has_more: bool,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `photos_list_response` control message."""
    if type(permission_granted) is not bool:
        raise ProtocolError("Field 'permission_granted' must be a boolean")
    if type(partial_access) is not bool:
        raise ProtocolError("Field 'partial_access' must be a boolean")
    if not isinstance(photos, (list, tuple)):
        raise ProtocolError("Field 'photos' must be a sequence")
    if len(photos) > PHOTOS_LIST_LIMIT_MAX:
        raise ProtocolError(
            f"Field 'photos' exceeds {PHOTOS_LIST_LIMIT_MAX} items, got {len(photos)}"
        )
    if type(has_more) is not bool:
        raise ProtocolError("Field 'has_more' must be a boolean")
    serialized_photos = [_validate_photo_item(item) for item in photos]
    validated_next = _validate_photo_cursor_or_empty(next_cursor, "next_cursor")
    return make_message(
        "photos_list_response",
        {
            "permission_granted": permission_granted,
            "partial_access": partial_access,
            "photos": serialized_photos,
            "next_cursor": validated_next,
            "has_more": has_more,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_photo_thumbnail_request(
    photo_ids: list[str] | tuple[str, ...],
    max_dim: int = 256,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `photo_thumbnail_request` control message."""
    validated_ids = list(_validate_photo_ids(photo_ids))
    validated_dim = _validate_int_range(max_dim, "max_dim", PHOTO_THUMB_DIM_MIN, PHOTO_THUMB_DIM_MAX)
    return make_message(
        "photo_thumbnail_request",
        {"photo_ids": validated_ids, "max_dim": validated_dim},
        msg_id=msg_id,
        ts=ts,
    )


def build_photo_thumbnail_response(
    photo_id: str,
    mime_type: str,
    width: int,
    height: int,
    data_b64: str,
    error: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `photo_thumbnail_response` control message."""
    validated_id = _validate_photo_id(photo_id)
    if not isinstance(mime_type, str):
        raise ProtocolError("Field 'mime_type' must be a string")
    if type(width) is not int or width < 0:
        raise ProtocolError("Field 'width' must be an integer >= 0")
    if type(height) is not int or height < 0:
        raise ProtocolError("Field 'height' must be an integer >= 0")
    if not isinstance(error, str):
        raise ProtocolError("Field 'error' must be a string")
    validated_error = _require_enum(error, PHOTO_THUMB_ERRORS, "photo thumbnail error")
    validated_b64 = _validate_thumbnail_b64(data_b64, validated_error)
    return make_message(
        "photo_thumbnail_response",
        {
            "photo_id": validated_id,
            "mime_type": mime_type,
            "width": width,
            "height": height,
            "data_b64": validated_b64,
            "error": validated_error,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_photo_download_request(
    transfer_id: str,
    photo_id: str,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `photo_download_request` control message."""
    validated_tx = _validate_transfer_id(transfer_id)
    validated_photo = _validate_photo_id(photo_id)
    return make_message(
        "photo_download_request",
        {"transfer_id": validated_tx, "photo_id": validated_photo},
        msg_id=msg_id,
        ts=ts,
    )


def build_photos_changed(
    reason: str,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `photos_changed` control message."""
    if not isinstance(reason, str):
        raise ProtocolError("Field 'reason' must be a string")
    validated_reason = _require_enum(reason, PHOTOS_CHANGED_REASONS, "photos_changed reason")
    return make_message(
        "photos_changed",
        {"reason": validated_reason},
        msg_id=msg_id,
        ts=ts,
    )


# --- Phase 3 Plan 1: SMS Messages & Contacts ---

MMS_PLACEHOLDER_TEXT = "[MMS attachment — view on phone]"
SMS_LIST_LIMIT_MIN = 1
SMS_LIST_LIMIT_MAX = 100
SMS_MAX_SIMS = 8
SMS_SEND_BODY_MAX_CHARS = 2_000
CONTACTS_SEARCH_QUERY_MAX_CHARS = 128
CONTACTS_SEARCH_LIMIT_MIN = 1
CONTACTS_SEARCH_LIMIT_MAX = 50
SMS_BODY_PREVIEW_MAX_CHARS = 512

PHASE3_PLAN1_MESSAGE_TYPES = frozenset({
    "sms_threads_request",
    "sms_threads_response",
    "sms_messages_request",
    "sms_messages_response",
    "sms_send_request",
    "sms_send_result",
    "contacts_search_request",
    "contacts_search_response",
    "sms_changed",
})

SMS_MESSAGE_DIRECTIONS = frozenset({"incoming", "outgoing"})
SMS_MESSAGE_STATUSES = frozenset({"received", "sending", "sent", "delivered", "failed"})
SMS_SEND_STATUSES = frozenset({"sent", "delivered", "failed"})
SMS_SEND_ERRORS = frozenset({
    "",
    "permission_denied",
    "invalid_address",
    "no_service",
    "radio_off",
    "send_error",
})
SMS_CHANGED_REASONS = frozenset({"sms_received", "sms_store_changed", "permission_changed"})

_SMS_CURSOR_RE = re.compile(r"^[0-9]+:[0-9]+\Z", re.ASCII)
_SMS_INT64_MAX = 9_223_372_036_854_775_807


def is_valid_sms_cursor(cursor: str) -> bool:
    """Return True iff `cursor` matches `<nonneg_i64>:<nonneg_i64>` (ASCII digits only)."""
    if not isinstance(cursor, str) or _SMS_CURSOR_RE.match(cursor) is None:
        return False
    ts_part, id_part = cursor.split(":", 1)
    ts_norm = ts_part.lstrip("0") or "0"
    id_norm = id_part.lstrip("0") or "0"
    if len(ts_norm) > 19 or len(id_norm) > 19:
        return False
    return int(ts_norm) <= _SMS_INT64_MAX and int(id_norm) <= _SMS_INT64_MAX


@dataclass(frozen=True)
class SmsSimInfo:
    """Active SIM subscription descriptor reported by Android."""

    sub_id: int
    display_name: str
    slot_index: int
    is_default: bool


@dataclass(frozen=True)
class SmsThread:
    """Summary row for an SMS or MMS/group-MMS conversation thread."""

    thread_id: str
    address: str
    display_name: str
    snippet: str
    timestamp_ms: int
    is_mms: bool
    is_group: bool
    unread_hint: bool
    sub_id: int


@dataclass(frozen=True)
class SmsThreadsRequest:
    """Paginated SMS threads listing request sent by Desktop."""

    limit: int
    cursor: str = ""


@dataclass(frozen=True)
class SmsThreadsResponse:
    """Paginated SMS threads and active SIMs reported by Android."""

    permission_granted: bool
    sims: tuple[SmsSimInfo, ...]
    threads: tuple[SmsThread, ...]
    next_cursor: str
    has_more: bool


@dataclass(frozen=True)
class SmsMessage:
    """Single SMS or read-only MMS message entry.

    `error` is an optional non-wire local UI field for failed optimistic outgoing
    messages; it is never parsed from or serialized to canonical wire JSON.
    """

    msg_id: str
    thread_id: str
    direction: str
    body: str
    timestamp_ms: int
    is_mms: bool
    status: str
    sub_id: int
    error: str = ""


@dataclass(frozen=True)
class SmsMessagesRequest:
    """Paginated SMS messages listing request sent by Desktop."""

    thread_id: str
    limit: int
    cursor: str = ""


@dataclass(frozen=True)
class SmsMessagesResponse:
    """Paginated thread messages reported by Android."""

    permission_granted: bool
    thread_id: str
    messages: tuple[SmsMessage, ...]
    next_cursor: str
    has_more: bool


@dataclass(frozen=True)
class SmsSendRequest:
    """Outgoing SMS send request sent by Desktop."""

    request_id: str
    address: str
    body: str
    sub_id: int = -1


@dataclass(frozen=True)
class SmsSendResult:
    """SENT / DELIVERED / failed outcome reported by Android."""

    request_id: str
    status: str
    error: str
    msg_id: str
    thread_id: str


@dataclass(frozen=True)
class ContactEntry:
    """Single phone contact search result."""

    contact_id: str
    display_name: str
    phone_number: str
    phone_label: str


@dataclass(frozen=True)
class ContactsSearchRequest:
    """Contacts search request sent by Desktop."""

    query: str
    limit: int


@dataclass(frozen=True)
class ContactsSearchResponse:
    """Contacts search results reported by Android."""

    permission_granted: bool
    contacts: tuple[ContactEntry, ...]


@dataclass(frozen=True)
class SmsChangedNotice:
    """Incoming SMS, store change, or permission change notification from Android."""

    reason: str
    thread_id: str
    sender: str
    display_name: str
    body_preview: str


def _validate_sms_cursor_or_empty(cursor: object, field_name: str) -> str:
    if not isinstance(cursor, str):
        raise ProtocolError(f"Field '{field_name}' must be a string")
    if cursor != "" and not is_valid_sms_cursor(cursor):
        raise ProtocolError(f"Invalid {field_name}: {cursor!r}")
    return cursor


def _validate_sms_request_id(value: object) -> str:
    if not isinstance(value, str) or not is_valid_transfer_id(value):
        raise ProtocolError(f"Invalid request_id: {value!r}")
    return value


def _validate_non_blank_field(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProtocolError(f"Field '{field_name}' must be a non-blank string")
    return value


def _validate_sms_send_body(body: object) -> str:
    if not isinstance(body, str) or len(body) == 0:
        raise ProtocolError("Field 'body' must be a non-empty string")
    if len(body) > SMS_SEND_BODY_MAX_CHARS:
        raise ProtocolError(
            f"Field 'body' exceeds {SMS_SEND_BODY_MAX_CHARS} chars (got {len(body)})"
        )
    return body


def _validate_sms_send_status_error(status: str, error: str) -> None:
    if status == "failed" and error == "":
        raise ProtocolError("Field 'error' must be non-empty when status is 'failed'")
    if status != "failed" and error != "":
        raise ProtocolError(f"Field 'error' must be empty when status is {status!r}, got {error!r}")


def _validate_sim_info(item: SmsSimInfo) -> dict:
    if type(item.sub_id) is not int or item.sub_id < -1:
        raise ProtocolError("Field 'sub_id' must be an integer >= -1")
    if not isinstance(item.display_name, str):
        raise ProtocolError("Field 'display_name' must be a string")
    if type(item.slot_index) is not int or item.slot_index < -1:
        raise ProtocolError("Field 'slot_index' must be an integer >= -1")
    if type(item.is_default) is not bool:
        raise ProtocolError("Field 'is_default' must be a boolean")
    return {
        "sub_id": item.sub_id,
        "display_name": item.display_name,
        "slot_index": item.slot_index,
        "is_default": item.is_default,
    }


def _validate_sms_thread(item: SmsThread) -> dict:
    _validate_non_blank_field(item.thread_id, "thread_id")
    if not isinstance(item.address, str):
        raise ProtocolError("Field 'address' must be a string")
    if not isinstance(item.display_name, str):
        raise ProtocolError("Field 'display_name' must be a string")
    if not isinstance(item.snippet, str):
        raise ProtocolError("Field 'snippet' must be a string")
    if type(item.timestamp_ms) is not int or item.timestamp_ms < 0:
        raise ProtocolError("Field 'timestamp_ms' must be an integer >= 0")
    if type(item.is_mms) is not bool:
        raise ProtocolError("Field 'is_mms' must be a boolean")
    if type(item.is_group) is not bool:
        raise ProtocolError("Field 'is_group' must be a boolean")
    if type(item.unread_hint) is not bool:
        raise ProtocolError("Field 'unread_hint' must be a boolean")
    if type(item.sub_id) is not int or item.sub_id < -1:
        raise ProtocolError("Field 'sub_id' must be an integer >= -1")
    return {
        "thread_id": item.thread_id,
        "address": item.address,
        "display_name": item.display_name,
        "snippet": item.snippet,
        "timestamp_ms": item.timestamp_ms,
        "is_mms": item.is_mms,
        "is_group": item.is_group,
        "unread_hint": item.unread_hint,
        "sub_id": item.sub_id,
    }


def _validate_sms_message_item(item: SmsMessage) -> dict:
    """Serialize strictly the 8 canonical wire keys (excludes non-wire `error`)."""
    _validate_non_blank_field(item.msg_id, "msg_id")
    _validate_non_blank_field(item.thread_id, "thread_id")
    if not isinstance(item.direction, str):
        raise ProtocolError("Field 'direction' must be a string")
    _require_enum(item.direction, SMS_MESSAGE_DIRECTIONS, "sms direction")
    if not isinstance(item.body, str):
        raise ProtocolError("Field 'body' must be a string")
    if type(item.timestamp_ms) is not int or item.timestamp_ms < 0:
        raise ProtocolError("Field 'timestamp_ms' must be an integer >= 0")
    if type(item.is_mms) is not bool:
        raise ProtocolError("Field 'is_mms' must be a boolean")
    if not isinstance(item.status, str):
        raise ProtocolError("Field 'status' must be a string")
    _require_enum(item.status, SMS_MESSAGE_STATUSES, "sms status")
    if type(item.sub_id) is not int or item.sub_id < -1:
        raise ProtocolError("Field 'sub_id' must be an integer >= -1")
    return {
        "msg_id": item.msg_id,
        "thread_id": item.thread_id,
        "direction": item.direction,
        "body": item.body,
        "timestamp_ms": item.timestamp_ms,
        "is_mms": item.is_mms,
        "status": item.status,
        "sub_id": item.sub_id,
    }


def _validate_contact_entry(item: ContactEntry) -> dict:
    _validate_non_blank_field(item.contact_id, "contact_id")
    if not isinstance(item.display_name, str):
        raise ProtocolError("Field 'display_name' must be a string")
    if not isinstance(item.phone_number, str):
        raise ProtocolError("Field 'phone_number' must be a string")
    if not isinstance(item.phone_label, str):
        raise ProtocolError("Field 'phone_label' must be a string")
    return {
        "contact_id": item.contact_id,
        "display_name": item.display_name,
        "phone_number": item.phone_number,
        "phone_label": item.phone_label,
    }


def parse_sms_sim_info(payload: object) -> SmsSimInfo:
    """Parse and validate a single SIM subscription item."""
    data = _require_dict(payload, "sim")
    return SmsSimInfo(
        sub_id=_require_int(data, "sub_id", min_value=-1),
        display_name=_require_str(data, "display_name", allow_empty=True),
        slot_index=_require_int(data, "slot_index", min_value=-1),
        is_default=_require_bool(data, "is_default"),
    )


def parse_sms_thread(payload: object) -> SmsThread:
    """Parse and validate a single SMS/MMS thread summary item."""
    data = _require_dict(payload, "thread")
    return SmsThread(
        thread_id=_require_str(data, "thread_id", allow_empty=False),
        address=_require_str(data, "address", allow_empty=True),
        display_name=_require_str(data, "display_name", allow_empty=True),
        snippet=_require_str(data, "snippet", allow_empty=True),
        timestamp_ms=_require_int(data, "timestamp_ms", min_value=0),
        is_mms=_require_bool(data, "is_mms"),
        is_group=_require_bool(data, "is_group"),
        unread_hint=_require_bool(data, "unread_hint"),
        sub_id=_require_int(data, "sub_id", min_value=-1),
    )


def parse_sms_threads_request(payload: object) -> SmsThreadsRequest:
    """Parse and validate an `sms_threads_request` payload."""
    data = _require_dict(payload, "sms_threads_request")
    limit = _require_int(data, "limit", min_value=SMS_LIST_LIMIT_MIN, max_value=SMS_LIST_LIMIT_MAX)
    cursor = _validate_sms_cursor_or_empty(data.get("cursor"), "cursor")
    return SmsThreadsRequest(limit=limit, cursor=cursor)


def parse_sms_threads_response(payload: object) -> SmsThreadsResponse:
    """Parse and validate an `sms_threads_response` payload."""
    data = _require_dict(payload, "sms_threads_response")
    permission_granted = _require_bool(data, "permission_granted")
    raw_sims = data.get("sims")
    if not isinstance(raw_sims, list):
        raise ProtocolError("Field 'sims' must be a JSON array")
    if len(raw_sims) > SMS_MAX_SIMS:
        raise ProtocolError(f"Field 'sims' exceeds {SMS_MAX_SIMS} items, got {len(raw_sims)}")
    sims = tuple(parse_sms_sim_info(entry) for entry in raw_sims)
    raw_threads = data.get("threads")
    if not isinstance(raw_threads, list):
        raise ProtocolError("Field 'threads' must be a JSON array")
    if len(raw_threads) > SMS_LIST_LIMIT_MAX:
        raise ProtocolError(f"Field 'threads' exceeds {SMS_LIST_LIMIT_MAX} items, got {len(raw_threads)}")
    threads = tuple(parse_sms_thread(entry) for entry in raw_threads)
    next_cursor = _validate_sms_cursor_or_empty(data.get("next_cursor"), "next_cursor")
    has_more = _require_bool(data, "has_more")
    return SmsThreadsResponse(
        permission_granted=permission_granted,
        sims=sims,
        threads=threads,
        next_cursor=next_cursor,
        has_more=has_more,
    )


def parse_sms_message(payload: object) -> SmsMessage:
    """Parse and validate a single wire SMS/MMS message item (8 canonical keys only)."""
    data = _require_dict(payload, "message")
    return SmsMessage(
        msg_id=_require_str(data, "msg_id", allow_empty=False),
        thread_id=_require_str(data, "thread_id", allow_empty=False),
        direction=_require_enum(_require_str(data, "direction"), SMS_MESSAGE_DIRECTIONS, "sms direction"),
        body=_require_str(data, "body", allow_empty=True),
        timestamp_ms=_require_int(data, "timestamp_ms", min_value=0),
        is_mms=_require_bool(data, "is_mms"),
        status=_require_enum(_require_str(data, "status"), SMS_MESSAGE_STATUSES, "sms status"),
        sub_id=_require_int(data, "sub_id", min_value=-1),
    )


def parse_sms_messages_request(payload: object) -> SmsMessagesRequest:
    """Parse and validate an `sms_messages_request` payload."""
    data = _require_dict(payload, "sms_messages_request")
    thread_id = _require_str(data, "thread_id", allow_empty=False)
    limit = _require_int(data, "limit", min_value=SMS_LIST_LIMIT_MIN, max_value=SMS_LIST_LIMIT_MAX)
    cursor = _validate_sms_cursor_or_empty(data.get("cursor"), "cursor")
    return SmsMessagesRequest(thread_id=thread_id, limit=limit, cursor=cursor)


def parse_sms_messages_response(payload: object) -> SmsMessagesResponse:
    """Parse and validate an `sms_messages_response` payload."""
    data = _require_dict(payload, "sms_messages_response")
    permission_granted = _require_bool(data, "permission_granted")
    thread_id = _require_str(data, "thread_id", allow_empty=False)
    raw_messages = data.get("messages")
    if not isinstance(raw_messages, list):
        raise ProtocolError("Field 'messages' must be a JSON array")
    if len(raw_messages) > SMS_LIST_LIMIT_MAX:
        raise ProtocolError(f"Field 'messages' exceeds {SMS_LIST_LIMIT_MAX} items, got {len(raw_messages)}")
    messages = tuple(parse_sms_message(entry) for entry in raw_messages)
    next_cursor = _validate_sms_cursor_or_empty(data.get("next_cursor"), "next_cursor")
    has_more = _require_bool(data, "has_more")
    return SmsMessagesResponse(
        permission_granted=permission_granted,
        thread_id=thread_id,
        messages=messages,
        next_cursor=next_cursor,
        has_more=has_more,
    )


def parse_sms_send_request(payload: object) -> SmsSendRequest:
    """Parse and validate an `sms_send_request` payload."""
    data = _require_dict(payload, "sms_send_request")
    request_id = _validate_sms_request_id(data.get("request_id"))
    address = _require_str(data, "address", allow_empty=False)
    body = _validate_sms_send_body(data.get("body"))
    sub_id = _require_int(data, "sub_id", min_value=-1)
    return SmsSendRequest(request_id=request_id, address=address, body=body, sub_id=sub_id)


def parse_sms_send_result(payload: object) -> SmsSendResult:
    """Parse and validate an `sms_send_result` payload."""
    data = _require_dict(payload, "sms_send_result")
    request_id = _validate_sms_request_id(data.get("request_id"))
    status = _require_enum(_require_str(data, "status"), SMS_SEND_STATUSES, "sms send status")
    error = _require_enum(_require_str(data, "error", allow_empty=True), SMS_SEND_ERRORS, "sms send error")
    _validate_sms_send_status_error(status, error)
    msg_id = _require_str(data, "msg_id", allow_empty=True)
    thread_id = _require_str(data, "thread_id", allow_empty=True)
    return SmsSendResult(
        request_id=request_id,
        status=status,
        error=error,
        msg_id=msg_id,
        thread_id=thread_id,
    )


def parse_contact_entry(payload: object) -> ContactEntry:
    """Parse and validate a single contact search entry."""
    data = _require_dict(payload, "contact")
    return ContactEntry(
        contact_id=_require_str(data, "contact_id", allow_empty=False),
        display_name=_require_str(data, "display_name", allow_empty=True),
        phone_number=_require_str(data, "phone_number", allow_empty=True),
        phone_label=_require_str(data, "phone_label", allow_empty=True),
    )


def parse_contacts_search_request(payload: object) -> ContactsSearchRequest:
    """Parse and validate a `contacts_search_request` payload."""
    data = _require_dict(payload, "contacts_search_request")
    query = _require_str(data, "query", allow_empty=True)
    if len(query) > CONTACTS_SEARCH_QUERY_MAX_CHARS:
        raise ProtocolError(
            f"Field 'query' exceeds {CONTACTS_SEARCH_QUERY_MAX_CHARS} chars (got {len(query)})"
        )
    limit = _require_int(
        data, "limit", min_value=CONTACTS_SEARCH_LIMIT_MIN, max_value=CONTACTS_SEARCH_LIMIT_MAX
    )
    return ContactsSearchRequest(query=query, limit=limit)


def parse_contacts_search_response(payload: object) -> ContactsSearchResponse:
    """Parse and validate a `contacts_search_response` payload."""
    data = _require_dict(payload, "contacts_search_response")
    permission_granted = _require_bool(data, "permission_granted")
    raw_contacts = data.get("contacts")
    if not isinstance(raw_contacts, list):
        raise ProtocolError("Field 'contacts' must be a JSON array")
    if len(raw_contacts) > CONTACTS_SEARCH_LIMIT_MAX:
        raise ProtocolError(
            f"Field 'contacts' exceeds {CONTACTS_SEARCH_LIMIT_MAX} items, got {len(raw_contacts)}"
        )
    contacts = tuple(parse_contact_entry(entry) for entry in raw_contacts)
    return ContactsSearchResponse(permission_granted=permission_granted, contacts=contacts)


def parse_sms_changed(payload: object) -> SmsChangedNotice:
    """Parse and validate an `sms_changed` payload."""
    data = _require_dict(payload, "sms_changed")
    reason = _require_enum(_require_str(data, "reason"), SMS_CHANGED_REASONS, "sms_changed reason")
    thread_id = _require_str(data, "thread_id", allow_empty=True)
    sender = _require_str(data, "sender", allow_empty=True)
    display_name = _require_str(data, "display_name", allow_empty=True)
    body_preview = _require_str(data, "body_preview", allow_empty=True)
    if len(body_preview) > SMS_BODY_PREVIEW_MAX_CHARS:
        raise ProtocolError(
            f"Field 'body_preview' exceeds {SMS_BODY_PREVIEW_MAX_CHARS} chars (got {len(body_preview)})"
        )
    return SmsChangedNotice(
        reason=reason,
        thread_id=thread_id,
        sender=sender,
        display_name=display_name,
        body_preview=body_preview,
    )


def build_sms_threads_request(
    limit: int = 30,
    cursor: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `sms_threads_request` control message."""
    validated_limit = _validate_int_range(limit, "limit", SMS_LIST_LIMIT_MIN, SMS_LIST_LIMIT_MAX)
    validated_cursor = _validate_sms_cursor_or_empty(cursor, "cursor")
    return make_message(
        "sms_threads_request",
        {"limit": validated_limit, "cursor": validated_cursor},
        msg_id=msg_id,
        ts=ts,
    )


def build_sms_threads_response(
    permission_granted: bool,
    sims: list[SmsSimInfo] | tuple[SmsSimInfo, ...],
    threads: list[SmsThread] | tuple[SmsThread, ...],
    next_cursor: str,
    has_more: bool,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `sms_threads_response` control message."""
    if type(permission_granted) is not bool:
        raise ProtocolError("Field 'permission_granted' must be a boolean")
    if not isinstance(sims, (list, tuple)):
        raise ProtocolError("Field 'sims' must be a sequence")
    if len(sims) > SMS_MAX_SIMS:
        raise ProtocolError(f"Field 'sims' exceeds {SMS_MAX_SIMS} items, got {len(sims)}")
    if not isinstance(threads, (list, tuple)):
        raise ProtocolError("Field 'threads' must be a sequence")
    if len(threads) > SMS_LIST_LIMIT_MAX:
        raise ProtocolError(f"Field 'threads' exceeds {SMS_LIST_LIMIT_MAX} items, got {len(threads)}")
    if type(has_more) is not bool:
        raise ProtocolError("Field 'has_more' must be a boolean")
    serialized_sims = [_validate_sim_info(item) for item in sims]
    serialized_threads = [_validate_sms_thread(item) for item in threads]
    validated_next = _validate_sms_cursor_or_empty(next_cursor, "next_cursor")
    return make_message(
        "sms_threads_response",
        {
            "permission_granted": permission_granted,
            "sims": serialized_sims,
            "threads": serialized_threads,
            "next_cursor": validated_next,
            "has_more": has_more,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_sms_messages_request(
    thread_id: str,
    limit: int = 50,
    cursor: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `sms_messages_request` control message."""
    validated_thread_id = _validate_non_blank_field(thread_id, "thread_id")
    validated_limit = _validate_int_range(limit, "limit", SMS_LIST_LIMIT_MIN, SMS_LIST_LIMIT_MAX)
    validated_cursor = _validate_sms_cursor_or_empty(cursor, "cursor")
    return make_message(
        "sms_messages_request",
        {
            "thread_id": validated_thread_id,
            "limit": validated_limit,
            "cursor": validated_cursor,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_sms_messages_response(
    permission_granted: bool,
    thread_id: str,
    messages: list[SmsMessage] | tuple[SmsMessage, ...],
    next_cursor: str,
    has_more: bool,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `sms_messages_response` control message (8 wire keys per item)."""
    if type(permission_granted) is not bool:
        raise ProtocolError("Field 'permission_granted' must be a boolean")
    validated_thread_id = _validate_non_blank_field(thread_id, "thread_id")
    if not isinstance(messages, (list, tuple)):
        raise ProtocolError("Field 'messages' must be a sequence")
    if len(messages) > SMS_LIST_LIMIT_MAX:
        raise ProtocolError(f"Field 'messages' exceeds {SMS_LIST_LIMIT_MAX} items, got {len(messages)}")
    if type(has_more) is not bool:
        raise ProtocolError("Field 'has_more' must be a boolean")
    serialized_messages = [_validate_sms_message_item(item) for item in messages]
    validated_next = _validate_sms_cursor_or_empty(next_cursor, "next_cursor")
    return make_message(
        "sms_messages_response",
        {
            "permission_granted": permission_granted,
            "thread_id": validated_thread_id,
            "messages": serialized_messages,
            "next_cursor": validated_next,
            "has_more": has_more,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_sms_send_request(
    request_id: str,
    address: str,
    body: str,
    sub_id: int = -1,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `sms_send_request` control message."""
    validated_request_id = _validate_sms_request_id(request_id)
    validated_address = _validate_non_blank_field(address, "address")
    validated_body = _validate_sms_send_body(body)
    if type(sub_id) is not int or sub_id < -1:
        raise ProtocolError("Field 'sub_id' must be an integer >= -1")
    return make_message(
        "sms_send_request",
        {
            "request_id": validated_request_id,
            "address": validated_address,
            "body": validated_body,
            "sub_id": sub_id,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_sms_send_result(
    request_id: str,
    status: str,
    error: str = "",
    msg_id_sms: str = "",
    thread_id: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `sms_send_result` control message."""
    validated_request_id = _validate_sms_request_id(request_id)
    if not isinstance(status, str):
        raise ProtocolError("Field 'status' must be a string")
    validated_status = _require_enum(status, SMS_SEND_STATUSES, "sms send status")
    if not isinstance(error, str):
        raise ProtocolError("Field 'error' must be a string")
    validated_error = _require_enum(error, SMS_SEND_ERRORS, "sms send error")
    _validate_sms_send_status_error(validated_status, validated_error)
    if not isinstance(msg_id_sms, str):
        raise ProtocolError("Field 'msg_id' must be a string")
    if not isinstance(thread_id, str):
        raise ProtocolError("Field 'thread_id' must be a string")
    return make_message(
        "sms_send_result",
        {
            "request_id": validated_request_id,
            "status": validated_status,
            "error": validated_error,
            "msg_id": msg_id_sms,
            "thread_id": thread_id,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_contacts_search_request(
    query: str,
    limit: int = 20,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `contacts_search_request` control message."""
    if not isinstance(query, str):
        raise ProtocolError("Field 'query' must be a string")
    if len(query) > CONTACTS_SEARCH_QUERY_MAX_CHARS:
        raise ProtocolError(
            f"Field 'query' exceeds {CONTACTS_SEARCH_QUERY_MAX_CHARS} chars (got {len(query)})"
        )
    validated_limit = _validate_int_range(
        limit, "limit", CONTACTS_SEARCH_LIMIT_MIN, CONTACTS_SEARCH_LIMIT_MAX
    )
    return make_message(
        "contacts_search_request",
        {"query": query, "limit": validated_limit},
        msg_id=msg_id,
        ts=ts,
    )


def build_contacts_search_response(
    permission_granted: bool,
    contacts: list[ContactEntry] | tuple[ContactEntry, ...],
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `contacts_search_response` control message."""
    if type(permission_granted) is not bool:
        raise ProtocolError("Field 'permission_granted' must be a boolean")
    if not isinstance(contacts, (list, tuple)):
        raise ProtocolError("Field 'contacts' must be a sequence")
    if len(contacts) > CONTACTS_SEARCH_LIMIT_MAX:
        raise ProtocolError(
            f"Field 'contacts' exceeds {CONTACTS_SEARCH_LIMIT_MAX} items, got {len(contacts)}"
        )
    serialized_contacts = [_validate_contact_entry(item) for item in contacts]
    return make_message(
        "contacts_search_response",
        {
            "permission_granted": permission_granted,
            "contacts": serialized_contacts,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_sms_changed(
    reason: str,
    thread_id: str = "",
    sender: str = "",
    display_name: str = "",
    body_preview: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `sms_changed` control message."""
    if not isinstance(reason, str):
        raise ProtocolError("Field 'reason' must be a string")
    validated_reason = _require_enum(reason, SMS_CHANGED_REASONS, "sms_changed reason")
    if not isinstance(thread_id, str):
        raise ProtocolError("Field 'thread_id' must be a string")
    if not isinstance(sender, str):
        raise ProtocolError("Field 'sender' must be a string")
    if not isinstance(display_name, str):
        raise ProtocolError("Field 'display_name' must be a string")
    if not isinstance(body_preview, str):
        raise ProtocolError("Field 'body_preview' must be a string")
    if len(body_preview) > SMS_BODY_PREVIEW_MAX_CHARS:
        raise ProtocolError(
            f"Field 'body_preview' exceeds {SMS_BODY_PREVIEW_MAX_CHARS} chars (got {len(body_preview)})"
        )
    return make_message(
        "sms_changed",
        {
            "reason": validated_reason,
            "thread_id": thread_id,
            "sender": sender,
            "display_name": display_name,
            "body_preview": body_preview,
        },
        msg_id=msg_id,
        ts=ts,
    )


# --- Phase 3 Plan 2: Phone Calls & Bluetooth HFP ---

CALL_ID_MAX_CHARS = 128
CALL_NUMBER_MAX_CHARS = 64
CALL_LOG_LIMIT_MIN = 1
CALL_LOG_LIMIT_MAX = 100
CALL_DTMF_DIGITS = frozenset("0123456789*#")

PHASE3_PLAN2_MESSAGE_TYPES = frozenset({
    "call_state",
    "call_action",
    "call_action_result",
    "call_log_request",
    "call_log_response",
    "calls_changed",
})

CALL_STATES = frozenset({"idle", "ringing", "dialing", "active"})
CALL_DIRECTIONS = frozenset({"", "incoming", "outgoing"})
CALL_ACTIONS = frozenset({"answer", "decline", "hangup", "mute", "unmute", "dial", "dtmf"})
CALL_ACTION_REASONS = frozenset({"ok", "permission_denied", "no_active_call", "unsupported", "error"})
CALL_LOG_TYPES = frozenset({"incoming", "outgoing", "missed", "rejected", "blocked", "voicemail", "unknown"})
CALLS_CHANGED_REASONS = frozenset({"call_log_changed", "permission_changed"})

_CALL_CURSOR_RE = re.compile(r"^[0-9]+:[0-9]+\Z", re.ASCII)
_CALL_INT64_MAX = 9_223_372_036_854_775_807


def is_valid_call_cursor(cursor: str) -> bool:
    """Return True iff `cursor` matches `<nonneg_i64>:<nonneg_i64>` (ASCII digits only)."""
    if not isinstance(cursor, str) or _CALL_CURSOR_RE.match(cursor) is None:
        return False
    ts_part, id_part = cursor.split(":", 1)
    ts_norm = ts_part.lstrip("0") or "0"
    id_norm = id_part.lstrip("0") or "0"
    if len(ts_norm) > 19 or len(id_norm) > 19:
        return False
    return int(ts_norm) <= _CALL_INT64_MAX and int(id_norm) <= _CALL_INT64_MAX


@dataclass(frozen=True)
class CallState:
    """Live call state reported by Android."""

    state: str
    call_id: str
    number: str
    display_name: str
    direction: str
    started_at_ms: int
    muted: bool
    bt_hfp_active: bool

    @classmethod
    def idle(cls) -> CallState:
        """Return the canonical idle call state."""
        return cls(
            state="idle",
            call_id="",
            number="",
            display_name="",
            direction="",
            started_at_ms=0,
            muted=False,
            bt_hfp_active=False,
        )


@dataclass(frozen=True)
class CallAction:
    """Call control command sent by Desktop to Android."""

    action: str
    number: str = ""
    digit: str = ""
    sub_id: int = -1


@dataclass(frozen=True)
class CallActionResult:
    """Outcome reported by Android after handling a `call_action`."""

    action: str
    accepted: bool
    reason: str


@dataclass(frozen=True)
class CallLogRequest:
    """Paginated recent calls listing request sent by Desktop."""

    limit: int
    cursor: str = ""


@dataclass(frozen=True)
class CallLogEntry:
    """Single recent call log entry reported by Android."""

    entry_id: str
    number: str
    display_name: str
    call_type: str
    timestamp_ms: int
    duration_sec: int
    sub_id: int


@dataclass(frozen=True)
class CallLogResponse:
    """Paginated recent call log page reported by Android."""

    permission_granted: bool
    entries: tuple[CallLogEntry, ...]
    next_cursor: str
    has_more: bool


@dataclass(frozen=True)
class CallsChangedNotice:
    """Call log or permission change notification from Android."""

    reason: str


def _validate_call_cursor_or_empty(cursor: object, field_name: str) -> str:
    if not isinstance(cursor, str):
        raise ProtocolError(f"Field '{field_name}' must be a string")
    if cursor != "" and not is_valid_call_cursor(cursor):
        raise ProtocolError(f"Invalid {field_name}: {cursor!r}")
    return cursor


def _validate_call_state_fields(
    state: str,
    call_id: str,
    number: str,
    display_name: str,
    direction: str,
    started_at_ms: int,
    muted: bool,
    bt_hfp_active: bool,
) -> None:
    if not isinstance(state, str):
        raise ProtocolError("Field 'state' must be a string")
    _require_enum(state, CALL_STATES, "call state")
    if not isinstance(call_id, str):
        raise ProtocolError("Field 'call_id' must be a string")
    if len(call_id) > CALL_ID_MAX_CHARS:
        raise ProtocolError(f"Field 'call_id' exceeds {CALL_ID_MAX_CHARS} chars (got {len(call_id)})")
    if not isinstance(number, str):
        raise ProtocolError("Field 'number' must be a string")
    if not isinstance(display_name, str):
        raise ProtocolError("Field 'display_name' must be a string")
    if not isinstance(direction, str):
        raise ProtocolError("Field 'direction' must be a string")
    _require_enum(direction, CALL_DIRECTIONS, "call direction")
    if state == "idle":
        if call_id != "":
            raise ProtocolError("Field 'call_id' must be empty when state is 'idle'")
        if direction != "":
            raise ProtocolError("Field 'direction' must be empty when state is 'idle'")
    if type(started_at_ms) is not int or started_at_ms < 0:
        raise ProtocolError("Field 'started_at_ms' must be an integer >= 0")
    if type(muted) is not bool:
        raise ProtocolError("Field 'muted' must be a boolean")
    if type(bt_hfp_active) is not bool:
        raise ProtocolError("Field 'bt_hfp_active' must be a boolean")


def _validate_call_action_fields(action: str, number: str, digit: str, sub_id: int) -> None:
    if not isinstance(action, str):
        raise ProtocolError("Field 'action' must be a string")
    _require_enum(action, CALL_ACTIONS, "call action")
    if not isinstance(number, str):
        raise ProtocolError("Field 'number' must be a string")
    if not isinstance(digit, str):
        raise ProtocolError("Field 'digit' must be a string")
    if type(sub_id) is not int or sub_id < -1:
        raise ProtocolError("Field 'sub_id' must be an integer >= -1")

    if action == "dial":
        if not number.strip():
            raise ProtocolError("Field 'number' must be non-blank when action is 'dial'")
        if len(number) > CALL_NUMBER_MAX_CHARS:
            raise ProtocolError(
                f"Field 'number' exceeds {CALL_NUMBER_MAX_CHARS} chars (got {len(number)})"
            )
        if digit != "":
            raise ProtocolError("Field 'digit' must be empty when action is 'dial'")
    elif action == "dtmf":
        if number != "":
            raise ProtocolError("Field 'number' must be empty when action is 'dtmf'")
        if len(digit) != 1 or digit not in CALL_DTMF_DIGITS:
            raise ProtocolError(f"Field 'digit' must be a single DTMF char in 0-9*#, got {digit!r}")
    else:
        if number != "":
            raise ProtocolError(f"Field 'number' must be empty when action is {action!r}")
        if digit != "":
            raise ProtocolError(f"Field 'digit' must be empty when action is {action!r}")


def _validate_call_action_result_fields(action: str, accepted: bool, reason: str) -> None:
    if not isinstance(action, str):
        raise ProtocolError("Field 'action' must be a string")
    _require_enum(action, CALL_ACTIONS, "call action")
    if type(accepted) is not bool:
        raise ProtocolError("Field 'accepted' must be a boolean")
    if not isinstance(reason, str):
        raise ProtocolError("Field 'reason' must be a string")
    _require_enum(reason, CALL_ACTION_REASONS, "call action reason")
    if accepted and reason != "ok":
        raise ProtocolError(f"Field 'reason' must be 'ok' when accepted is True, got {reason!r}")
    if not accepted and reason == "ok":
        raise ProtocolError("Field 'reason' cannot be 'ok' when accepted is False")


def _validate_call_log_entry(item: CallLogEntry) -> dict:
    _validate_non_blank_field(item.entry_id, "entry_id")
    if not isinstance(item.number, str):
        raise ProtocolError("Field 'number' must be a string")
    if not isinstance(item.display_name, str):
        raise ProtocolError("Field 'display_name' must be a string")
    if not isinstance(item.call_type, str):
        raise ProtocolError("Field 'call_type' must be a string")
    _require_enum(item.call_type, CALL_LOG_TYPES, "call_type")
    if type(item.timestamp_ms) is not int or item.timestamp_ms < 0:
        raise ProtocolError("Field 'timestamp_ms' must be an integer >= 0")
    if type(item.duration_sec) is not int or item.duration_sec < 0:
        raise ProtocolError("Field 'duration_sec' must be an integer >= 0")
    if type(item.sub_id) is not int or item.sub_id < -1:
        raise ProtocolError("Field 'sub_id' must be an integer >= -1")
    return {
        "entry_id": item.entry_id,
        "number": item.number,
        "display_name": item.display_name,
        "call_type": item.call_type,
        "timestamp_ms": item.timestamp_ms,
        "duration_sec": item.duration_sec,
        "sub_id": item.sub_id,
    }


def parse_call_state(payload: object) -> CallState:
    """Parse and validate a `call_state` payload."""
    data = _require_dict(payload, "call_state")
    state = _require_str(data, "state")
    call_id = _require_str(data, "call_id", allow_empty=True)
    number = _require_str(data, "number", allow_empty=True)
    display_name = _require_str(data, "display_name", allow_empty=True)
    direction = _require_str(data, "direction", allow_empty=True)
    started_at_ms = _require_int(data, "started_at_ms", min_value=0)
    muted = _require_bool(data, "muted")
    bt_hfp_active = _require_bool(data, "bt_hfp_active")
    _validate_call_state_fields(
        state, call_id, number, display_name, direction, started_at_ms, muted, bt_hfp_active
    )
    return CallState(
        state=state,
        call_id=call_id,
        number=number,
        display_name=display_name,
        direction=direction,
        started_at_ms=started_at_ms,
        muted=muted,
        bt_hfp_active=bt_hfp_active,
    )


def parse_call_action(payload: object) -> CallAction:
    """Parse and validate a `call_action` payload."""
    data = _require_dict(payload, "call_action")
    action = _require_str(data, "action")
    number = _require_str(data, "number", allow_empty=True)
    digit = _require_str(data, "digit", allow_empty=True)
    sub_id = _require_int(data, "sub_id", min_value=-1)
    _validate_call_action_fields(action, number, digit, sub_id)
    return CallAction(action=action, number=number, digit=digit, sub_id=sub_id)


def parse_call_action_result(payload: object) -> CallActionResult:
    """Parse and validate a `call_action_result` payload."""
    data = _require_dict(payload, "call_action_result")
    action = _require_str(data, "action")
    accepted = _require_bool(data, "accepted")
    reason = _require_str(data, "reason")
    _validate_call_action_result_fields(action, accepted, reason)
    return CallActionResult(action=action, accepted=accepted, reason=reason)


def parse_call_log_request(payload: object) -> CallLogRequest:
    """Parse and validate a `call_log_request` payload."""
    data = _require_dict(payload, "call_log_request")
    limit = _require_int(data, "limit", min_value=CALL_LOG_LIMIT_MIN, max_value=CALL_LOG_LIMIT_MAX)
    cursor = _validate_call_cursor_or_empty(data.get("cursor"), "cursor")
    return CallLogRequest(limit=limit, cursor=cursor)


def parse_call_log_entry(payload: object) -> CallLogEntry:
    """Parse and validate a single call log entry object."""
    data = _require_dict(payload, "call_log_entry")
    return CallLogEntry(
        entry_id=_require_str(data, "entry_id", allow_empty=False),
        number=_require_str(data, "number", allow_empty=True),
        display_name=_require_str(data, "display_name", allow_empty=True),
        call_type=_require_enum(_require_str(data, "call_type"), CALL_LOG_TYPES, "call_type"),
        timestamp_ms=_require_int(data, "timestamp_ms", min_value=0),
        duration_sec=_require_int(data, "duration_sec", min_value=0),
        sub_id=_require_int(data, "sub_id", min_value=-1),
    )


def parse_call_log_response(payload: object) -> CallLogResponse:
    """Parse and validate a `call_log_response` payload."""
    data = _require_dict(payload, "call_log_response")
    permission_granted = _require_bool(data, "permission_granted")
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list):
        raise ProtocolError("Field 'entries' must be a JSON array")
    if len(raw_entries) > CALL_LOG_LIMIT_MAX:
        raise ProtocolError(f"Field 'entries' exceeds {CALL_LOG_LIMIT_MAX} items, got {len(raw_entries)}")
    entries = tuple(parse_call_log_entry(entry) for entry in raw_entries)
    next_cursor = _validate_call_cursor_or_empty(data.get("next_cursor"), "next_cursor")
    has_more = _require_bool(data, "has_more")
    return CallLogResponse(
        permission_granted=permission_granted,
        entries=entries,
        next_cursor=next_cursor,
        has_more=has_more,
    )


def parse_calls_changed(payload: object) -> CallsChangedNotice:
    """Parse and validate a `calls_changed` payload."""
    data = _require_dict(payload, "calls_changed")
    reason = _require_enum(_require_str(data, "reason"), CALLS_CHANGED_REASONS, "calls_changed reason")
    return CallsChangedNotice(reason=reason)


def build_call_state(
    state: str,
    call_id: str = "",
    number: str = "",
    display_name: str = "",
    direction: str = "",
    started_at_ms: int = 0,
    muted: bool = False,
    bt_hfp_active: bool = False,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `call_state` control message."""
    _validate_call_state_fields(
        state, call_id, number, display_name, direction, started_at_ms, muted, bt_hfp_active
    )
    return make_message(
        "call_state",
        {
            "state": state,
            "call_id": call_id,
            "number": number,
            "display_name": display_name,
            "direction": direction,
            "started_at_ms": started_at_ms,
            "muted": muted,
            "bt_hfp_active": bt_hfp_active,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_call_action(
    action: str,
    number: str = "",
    digit: str = "",
    sub_id: int = -1,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `call_action` control message."""
    _validate_call_action_fields(action, number, digit, sub_id)
    return make_message(
        "call_action",
        {
            "action": action,
            "number": number,
            "digit": digit,
            "sub_id": sub_id,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_call_action_result(
    action: str,
    accepted: bool,
    reason: str,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `call_action_result` control message."""
    _validate_call_action_result_fields(action, accepted, reason)
    return make_message(
        "call_action_result",
        {
            "action": action,
            "accepted": accepted,
            "reason": reason,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_call_log_request(
    limit: int = 40,
    cursor: str = "",
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `call_log_request` control message."""
    validated_limit = _validate_int_range(limit, "limit", CALL_LOG_LIMIT_MIN, CALL_LOG_LIMIT_MAX)
    validated_cursor = _validate_call_cursor_or_empty(cursor, "cursor")
    return make_message(
        "call_log_request",
        {"limit": validated_limit, "cursor": validated_cursor},
        msg_id=msg_id,
        ts=ts,
    )


def build_call_log_response(
    permission_granted: bool,
    entries: list[CallLogEntry] | tuple[CallLogEntry, ...],
    next_cursor: str,
    has_more: bool,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `call_log_response` control message."""
    if type(permission_granted) is not bool:
        raise ProtocolError("Field 'permission_granted' must be a boolean")
    if not isinstance(entries, (list, tuple)):
        raise ProtocolError("Field 'entries' must be a sequence")
    if len(entries) > CALL_LOG_LIMIT_MAX:
        raise ProtocolError(f"Field 'entries' exceeds {CALL_LOG_LIMIT_MAX} items, got {len(entries)}")
    if type(has_more) is not bool:
        raise ProtocolError("Field 'has_more' must be a boolean")
    serialized_entries = [_validate_call_log_entry(item) for item in entries]
    validated_next = _validate_call_cursor_or_empty(next_cursor, "next_cursor")
    return make_message(
        "call_log_response",
        {
            "permission_granted": permission_granted,
            "entries": serialized_entries,
            "next_cursor": validated_next,
            "has_more": has_more,
        },
        msg_id=msg_id,
        ts=ts,
    )


def build_calls_changed(
    reason: str,
    *,
    msg_id: str | None = None,
    ts: int | None = None,
) -> dict:
    """Build a canonical `calls_changed` control message."""
    if not isinstance(reason, str):
        raise ProtocolError("Field 'reason' must be a string")
    validated_reason = _require_enum(reason, CALLS_CHANGED_REASONS, "calls_changed reason")
    return make_message("calls_changed", {"reason": validated_reason}, msg_id=msg_id, ts=ts)
