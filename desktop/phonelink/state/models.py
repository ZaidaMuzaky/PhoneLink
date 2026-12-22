"""Typed Plan 2 state dataclasses, wire payload parsers, and command builders."""

from __future__ import annotations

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
