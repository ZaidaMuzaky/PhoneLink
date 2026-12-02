"""Typed Plan 2 state dataclasses, wire payload parsers, and command builders."""

from __future__ import annotations

from dataclasses import dataclass, field

from phonelink.protocol.framing import ProtocolError, make_message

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
