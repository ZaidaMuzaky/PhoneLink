import json
from pathlib import Path

import pytest

from phonelink.protocol.framing import ProtocolError, encode_frame
from phonelink.state.models import (
    MAX_APPS_FRAME_BYTES,
    MAX_BODY_CHARS,
    MAX_ICON_PNG_BYTES,
    MAX_TITLE_CHARS,
    MEDIA_ACTIONS,
    PLAN2_MESSAGE_TYPES,
    PLAYBACK_STATES,
    RINGER_MODES,
    TOGGLE_REASONS,
    TOGGLE_TARGETS,
    AppFilterEntry,
    DeviceStatus,
    LockState,
    MediaMetadata,
    NotificationFilterState,
    NotificationItem,
    QuickToggleResult,
    build_media_action,
    build_notification_dismiss,
    build_notification_filter_update,
    build_notification_reply,
    build_quick_toggle,
    parse_device_status,
    parse_lock_state,
    parse_media_metadata,
    parse_notification_apps,
    parse_notification_dismiss,
    parse_notification_filter_update,
    parse_notification_item,
    parse_notification_post,
    parse_notification_sync,
    parse_quick_toggle_state,
)

ROOT = Path(__file__).resolve().parents[2]
VECTORS_PATH = ROOT / "shared/test-vectors/control_frames.json"


def _load_vectors_by_name() -> dict[str, dict]:
    data = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    return {entry["name"]: entry for entry in data["valid"]}


def test_plan2_constants():
    assert MAX_TITLE_CHARS == 512
    assert MAX_BODY_CHARS == 2048
    assert MAX_ICON_PNG_BYTES == 32_768
    assert MAX_APPS_FRAME_BYTES == 768_000
    assert len(PLAN2_MESSAGE_TYPES) == 12
    assert RINGER_MODES == {"normal", "vibrate", "silent"}
    assert PLAYBACK_STATES == {"playing", "paused", "stopped", "buffering", "none"}
    assert MEDIA_ACTIONS == {"play", "pause", "play_pause", "next", "previous"}
    assert TOGGLE_TARGETS == {"dnd", "ringer"}
    assert TOGGLE_REASONS == {"ok", "missing_dnd_access", "unsupported", "error"}


def test_parse_all_plan2_vectors():
    vectors = _load_vectors_by_name()

    ds = parse_device_status(vectors["device_status"]["message"]["payload"])
    assert ds == DeviceStatus(
        battery_pct=85,
        charging=True,
        wifi_connected=True,
        wifi_ssid="Home · 5GHz",
        wifi_signal=3,
        dnd_enabled=False,
        ringer_mode="normal",
        dnd_access=True,
    )

    ls = parse_lock_state(vectors["lock_state"]["message"]["payload"])
    assert ls == LockState(locked=False, screen_on=True)

    qts = parse_quick_toggle_state(vectors["quick_toggle_state"]["message"]["payload"])
    assert qts == QuickToggleResult(
        target="dnd",
        applied=True,
        reason="ok",
        dnd_enabled=True,
        ringer_mode="normal",
        dnd_access=True,
    )

    mm = parse_media_metadata(vectors["media_metadata"]["message"]["payload"])
    assert mm == MediaMetadata(
        active=True,
        package_name="com.spotify.music",
        app_name="Spotify",
        title="夜に駆ける",
        artist="YOASOBI",
        album="THE BOOK",
        playback_state="playing",
        can_play_pause=True,
        can_next=True,
        can_previous=True,
    )
    assert MediaMetadata.inactive() == MediaMetadata(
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

    sync_items = parse_notification_sync(vectors["notification_sync"]["message"]["payload"])
    assert len(sync_items) == 1
    assert sync_items[0] == NotificationItem(
        key="0|com.whatsapp|101|null|1001",
        package_name="com.whatsapp",
        app_name="WhatsApp",
        title="Alice",
        body="Dinner at 7? 🍜",
        post_time=1733068795000,
        clearable=True,
        ongoing=False,
        can_reply=True,
        reply_label="Reply",
        icon_png_b64="",
    )

    post_item = parse_notification_post(vectors["notification_post"]["message"]["payload"])
    assert post_item.key == "0|com.whatsapp|102|null|1001"
    assert post_item.body == "On my way 🍜"
    assert post_item.icon_png_b64 != ""

    dismiss_key, dismiss_source = parse_notification_dismiss(vectors["notification_dismiss"]["message"]["payload"])
    assert (dismiss_key, dismiss_source) == ("0|com.whatsapp|101|null|1001", "desktop")

    apps_state = parse_notification_apps(vectors["notification_apps"]["message"]["payload"])
    assert apps_state == NotificationFilterState(
        default_allow=True,
        apps=(
            AppFilterEntry("com.instagram.android", "Instagram", False, ""),
            AppFilterEntry("com.whatsapp", "WhatsApp", True, ""),
        ),
        overrides={"com.instagram.android": False},
    )

    default_allow, overrides = parse_notification_filter_update(
        vectors["notification_filter_update"]["message"]["payload"]
    )
    assert default_allow is True
    assert overrides == {"com.instagram.android": False, "com.whatsapp": True}


def test_build_plan2_messages_match_vector_bytes():
    vectors = _load_vectors_by_name()

    qt = vectors["quick_toggle"]
    built_qt = build_quick_toggle(
        "dnd",
        "on",
        msg_id=qt["message"]["id"],
        ts=qt["message"]["ts"],
    )
    assert encode_frame(built_qt).hex() == qt["frame_hex"]

    ma = vectors["media_action"]
    built_ma = build_media_action(
        "play_pause",
        "com.spotify.music",
        msg_id=ma["message"]["id"],
        ts=ma["message"]["ts"],
    )
    assert encode_frame(built_ma).hex() == ma["frame_hex"]

    nd = vectors["notification_dismiss"]
    built_nd = build_notification_dismiss(
        "0|com.whatsapp|101|null|1001",
        source="desktop",
        msg_id=nd["message"]["id"],
        ts=nd["message"]["ts"],
    )
    assert encode_frame(built_nd).hex() == nd["frame_hex"]

    nr = vectors["notification_reply"]
    built_nr = build_notification_reply(
        "0|com.whatsapp|102|null|1001",
        "See you soon! 🍜",
        msg_id=nr["message"]["id"],
        ts=nr["message"]["ts"],
    )
    assert encode_frame(built_nr).hex() == nr["frame_hex"]

    nfu = vectors["notification_filter_update"]
    # Provide overrides in reverse alphabetical order to verify canonical sorting
    built_nfu = build_notification_filter_update(
        True,
        {"com.whatsapp": True, "com.instagram.android": False},
        msg_id=nfu["message"]["id"],
        ts=nfu["message"]["ts"],
    )
    assert list(built_nfu["payload"]["overrides"].keys()) == [
        "com.instagram.android",
        "com.whatsapp",
    ]
    assert encode_frame(built_nfu).hex() == nfu["frame_hex"]


def test_optional_field_fallbacks_and_truncation():
    ds = parse_device_status(
        {
            "battery_pct": -1,
            "charging": False,
            "wifi_connected": False,
            "wifi_signal": 0,
            "dnd_enabled": False,
            "ringer_mode": "vibrate",
        }
    )
    assert ds.wifi_ssid == ""
    assert ds.dnd_access is False

    mm = parse_media_metadata({"active": False})
    assert mm == MediaMetadata.inactive()

    item = parse_notification_item(
        {
            "key": "k1",
            "package_name": "com.example",
            "title": "A" * 600,
            "body": "B" * 2500,
            "post_time": 12345,
        }
    )
    assert len(item.title) == MAX_TITLE_CHARS
    assert len(item.body) == MAX_BODY_CHARS
    assert item.clearable is True
    assert item.ongoing is False
    assert item.can_reply is False
    assert item.icon_png_b64 == ""

    assert parse_notification_dismiss({"key": "k1"}) == ("k1", "android")
    assert parse_notification_filter_update({"default_allow": False}) == (False, {})


def test_invalid_required_fields_raise_protocol_error():
    with pytest.raises(ProtocolError):
        parse_notification_item({"key": "", "package_name": "com.a", "post_time": 1})
    with pytest.raises(ProtocolError):
        parse_notification_item({"key": "   ", "package_name": "com.a", "post_time": 1})
    with pytest.raises(ProtocolError):
        parse_notification_item({"key": "k", "package_name": "", "post_time": 1})
    with pytest.raises(ProtocolError):
        parse_notification_dismiss({"key": "  ", "source": "desktop"})
    with pytest.raises(ProtocolError):
        parse_notification_dismiss({"key": "k", "source": "cloud"})
    with pytest.raises(ProtocolError):
        build_notification_dismiss("  ")
    with pytest.raises(ProtocolError):
        build_notification_reply("", "hi")
    with pytest.raises(ProtocolError):
        build_notification_reply("k1", "   ")
    with pytest.raises(ProtocolError):
        parse_device_status(
            {
                "battery_pct": 101,
                "charging": False,
                "wifi_connected": True,
                "wifi_signal": 2,
                "dnd_enabled": False,
                "ringer_mode": "normal",
            }
        )
    with pytest.raises(ProtocolError):
        parse_device_status(
            {
                "battery_pct": True,  # bool must not pass int check
                "charging": False,
                "wifi_connected": True,
                "wifi_signal": 2,
                "dnd_enabled": False,
                "ringer_mode": "normal",
            }
        )
    with pytest.raises(ProtocolError):
        parse_lock_state({"locked": "false", "screen_on": True})
    with pytest.raises(ProtocolError):
        parse_quick_toggle_state(
            {
                "target": "dnd",
                "applied": True,
                "reason": "unknown",
                "dnd_enabled": True,
                "ringer_mode": "normal",
            }
        )
    with pytest.raises(ProtocolError):
        build_quick_toggle("dnd", "silent")
    with pytest.raises(ProtocolError):
        build_quick_toggle("ringer", "on")
    with pytest.raises(ProtocolError):
        build_media_action("rewind")
    with pytest.raises(ProtocolError):
        build_notification_filter_update(True, {"": False})
    with pytest.raises(ProtocolError):
        parse_notification_filter_update({"default_allow": True, "overrides": {"com.a": "yes"}})
