"""Tests for PhoneStateStore, Plan 2 state transitions, icon safety, and subscriptions."""

from __future__ import annotations

import base64

from phonelink.state.models import (
    MAX_ICON_PNG_BYTES,
    DeviceStatus,
    LockState,
    MediaMetadata,
    NotificationItem,
    ScreenConfig,
)
from phonelink.state.store import PhoneStateStore, StoreEvents

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _make_png_b64(size: int = 16) -> tuple[bytes, str]:
    raw = PNG_MAGIC + (b"\x00" * max(0, size - len(PNG_MAGIC)))
    return raw, base64.b64encode(raw).decode("ascii")


def _msg(msg_type: str, payload: dict) -> dict:
    return {
        "v": 1,
        "id": "00000000-0000-4000-8000-000000000001",
        "type": msg_type,
        "ts": 1733068800000,
        "payload": payload,
    }


def _notif_dict(
    key: str,
    *,
    pkg: str = "com.whatsapp",
    app_name: str = "WhatsApp",
    title: str = "Alice",
    body: str = "Hello",
    post_time: int = 1733068800000,
    clearable: bool = True,
    ongoing: bool = False,
    can_reply: bool = True,
    reply_label: str = "Reply",
    icon_png_b64: str = "",
) -> dict:
    return {
        "key": key,
        "package_name": pkg,
        "app_name": app_name,
        "title": title,
        "body": body,
        "post_time": post_time,
        "clearable": clearable,
        "ongoing": ongoing,
        "can_reply": can_reply,
        "reply_label": reply_label,
        "icon_png_b64": icon_png_b64,
    }


def test_initial_defaults():
    store = PhoneStateStore()
    assert store.device_status == DeviceStatus(
        battery_pct=-1,
        charging=False,
        wifi_connected=False,
        wifi_ssid="",
        wifi_signal=0,
        dnd_enabled=False,
        ringer_mode="normal",
        dnd_access=False,
    )
    assert store.lock_state == LockState(locked=False, screen_on=True)
    assert store.media_metadata == MediaMetadata.inactive()
    assert store.notifications == []
    assert store.filter_state.default_allow is True
    assert store.filter_state.apps == ()
    assert store.filter_state.overrides == {}


def test_unknown_and_plan1_messages_ignored_safely():
    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    for msg_type in (
        "hello",
        "ping",
        "pong",
        "quick_toggle",
        "media_action",
        "notification_reply",
        "totally_unknown_type",
    ):
        events = store.apply_message(_msg(msg_type, {}))
        assert events == StoreEvents()

    assert received == []


def test_device_status_lock_state_and_media_metadata():
    store = PhoneStateStore()
    events_log: list[StoreEvents] = []
    unsubscribe = store.subscribe(events_log.append)

    e1 = store.apply_message(
        _msg(
            "device_status",
            {
                "battery_pct": 85,
                "charging": True,
                "wifi_connected": True,
                "wifi_ssid": "Home · 5GHz",
                "wifi_signal": 3,
                "dnd_enabled": False,
                "ringer_mode": "vibrate",
                "dnd_access": True,
            },
        )
    )
    assert e1 == StoreEvents(status_changed=True)
    assert store.device_status.battery_pct == 85
    assert store.device_status.wifi_ssid == "Home · 5GHz"
    assert store.device_status.ringer_mode == "vibrate"
    assert store.device_status.dnd_access is True

    e2 = store.apply_message(_msg("lock_state", {"locked": True, "screen_on": False}))
    assert e2 == StoreEvents(lock_changed=True)
    assert store.lock_state == LockState(locked=True, screen_on=False)

    e3 = store.apply_message(
        _msg(
            "media_metadata",
            {
                "active": True,
                "package_name": "com.spotify.music",
                "app_name": "Spotify",
                "title": "夜に駆ける",
                "artist": "YOASOBI",
                "album": "THE BOOK",
                "playback_state": "playing",
                "can_play_pause": True,
                "can_next": True,
                "can_previous": True,
            },
        )
    )
    assert e3 == StoreEvents(media_changed=True)
    assert store.media_metadata.active is True
    assert store.media_metadata.title == "夜に駆ける"

    unsubscribe()
    store.apply_message(_msg("lock_state", {"locked": False, "screen_on": True}))
    assert len(events_log) == 3


def test_quick_toggle_state_success_and_missing_dnd_access_revert():
    store = PhoneStateStore()
    store.apply_message(
        _msg(
            "device_status",
            {
                "battery_pct": 70,
                "charging": False,
                "wifi_connected": True,
                "wifi_ssid": "LAN",
                "wifi_signal": 4,
                "dnd_enabled": False,
                "ringer_mode": "normal",
                "dnd_access": True,
            },
        )
    )

    ok_event = store.apply_message(
        _msg(
            "quick_toggle_state",
            {
                "target": "dnd",
                "applied": True,
                "reason": "ok",
                "dnd_enabled": True,
                "ringer_mode": "normal",
                "dnd_access": True,
            },
        )
    )
    assert ok_event == StoreEvents(status_changed=True, toggle_error=None)
    assert store.device_status.dnd_enabled is True

    fail_event = store.apply_message(
        _msg(
            "quick_toggle_state",
            {
                "target": "dnd",
                "applied": False,
                "reason": "missing_dnd_access",
                "dnd_enabled": False,
                "ringer_mode": "normal",
                "dnd_access": False,
            },
        )
    )
    assert fail_event.status_changed is True
    assert fail_event.toggle_error is not None
    assert "Do Not Disturb Access" in fail_event.toggle_error
    assert store.device_status.dnd_enabled is False
    assert store.device_status.ringer_mode == "normal"
    assert store.device_status.dnd_access is False


def test_notification_sync_is_silent_and_returns_withdrawn_keys():
    store = PhoneStateStore()
    store.apply_message(_msg("notification_post", {"notification": _notif_dict("k1", post_time=100)}))
    store.apply_message(_msg("notification_post", {"notification": _notif_dict("k2", post_time=200)}))

    sync_events = store.apply_message(
        _msg(
            "notification_sync",
            {
                "notifications": [
                    _notif_dict("k2", post_time=200),
                    _notif_dict("k3", post_time=300),
                    _notif_dict("k0", post_time=300),
                ]
            },
        )
    )
    assert sync_events.popup_notification is None
    assert sync_events.notifications_changed is True
    assert sync_events.withdrawn_keys == ("k1",)
    assert [n.key for n in store.notifications] == ["k0", "k3", "k2"]


def test_notification_post_deduplicates_and_updates():
    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    e1 = store.apply_message(
        _msg("notification_post", {"notification": _notif_dict("k1", title="A", body="B", post_time=100)})
    )
    assert e1.popup_notification is not None
    assert e1.popup_notification.key == "k1"
    assert e1.notifications_changed is True

    # Identical (title, body, post_time) is deduplicated -> no popup, no change.
    e2 = store.apply_message(
        _msg("notification_post", {"notification": _notif_dict("k1", title="A", body="B", post_time=100)})
    )
    assert e2 == StoreEvents()
    assert len(received) == 1

    # Updated body triggers popup and updates stored item.
    e3 = store.apply_message(
        _msg("notification_post", {"notification": _notif_dict("k1", title="A", body="B2", post_time=101)})
    )
    assert e3.popup_notification is not None
    assert e3.popup_notification.body == "B2"
    assert e3.notifications_changed is True
    assert len(received) == 2
    assert store.notifications[0].body == "B2"


def test_notification_dismiss_idempotent_and_local_methods():
    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    store.apply_message(
        _msg("notification_post", {"notification": _notif_dict("k1", post_time=100, clearable=True)})
    )
    store.apply_message(
        _msg("notification_post", {"notification": _notif_dict("k2", post_time=200, clearable=False)})
    )
    store.apply_message(
        _msg("notification_post", {"notification": _notif_dict("k3", post_time=300, clearable=True)})
    )
    received.clear()

    d1 = store.apply_message(_msg("notification_dismiss", {"key": "k1", "source": "android"}))
    assert d1 == StoreEvents(notifications_changed=True, withdrawn_keys=("k1",))
    assert len(received) == 1

    # Idempotent when already absent.
    d2 = store.apply_message(_msg("notification_dismiss", {"key": "k1", "source": "android"}))
    assert d2 == StoreEvents()
    assert len(received) == 1

    assert store.dismiss_local("k3") is True
    assert store.dismiss_local("k3") is False

    # Re-add clearable items and test clear_all_local keeps non-clearable k2.
    store.apply_message(
        _msg("notification_post", {"notification": _notif_dict("k4", post_time=400, clearable=True)})
    )
    removed = store.clear_all_local()
    assert removed == ["k4"]
    assert [n.key for n in store.notifications] == ["k2"]


def test_notification_apps_filter_update_and_set_filter_local():
    store = PhoneStateStore()
    _, png_b64 = _make_png_b64(32)

    e1 = store.apply_message(
        _msg(
            "notification_apps",
            {
                "default_allow": True,
                "apps": [
                    {
                        "package_name": "com.whatsapp",
                        "app_name": "WhatsApp",
                        "allowed": True,
                        "icon_png_b64": png_b64,
                    },
                    {
                        "package_name": "com.instagram.android",
                        "app_name": "Instagram",
                        "allowed": False,
                        "icon_png_b64": "",
                    },
                ],
            },
        )
    )
    assert e1 == StoreEvents(apps_changed=True)
    assert store.get_icon_png("com.whatsapp") is not None
    assert store.filter_state.overrides == {"com.instagram.android": False}

    e2 = store.apply_message(
        _msg(
            "notification_filter_update",
            {
                "default_allow": False,
                "overrides": {"com.whatsapp": True},
            },
        )
    )
    assert e2 == StoreEvents(apps_changed=True)
    assert store.filter_state.default_allow is False
    allowed_map = {a.package_name: a.allowed for a in store.filter_state.apps}
    assert allowed_map == {"com.whatsapp": True, "com.instagram.android": False}

    store.set_filter_local(True, {"com.whatsapp": False})
    assert store.filter_state.default_allow is True
    assert store.filter_state.overrides == {"com.whatsapp": False}
    allowed_map2 = {a.package_name: a.allowed for a in store.filter_state.apps}
    assert allowed_map2 == {"com.whatsapp": False, "com.instagram.android": True}


def test_corrupt_and_oversized_icons_ignored_and_lru_eviction():
    store = PhoneStateStore()

    # Corrupt base64, empty, non-PNG, and oversized PNG (> 32_768) never raise.
    for idx, bad_b64 in enumerate(
        [
            "",
            "not-valid-base64!!!",
            base64.b64encode(b"GIF89a12345").decode("ascii"),
            _make_png_b64(MAX_ICON_PNG_BYTES + 1)[1],
        ]
    ):
        pkg = f"com.bad.app{idx}"
        store.apply_message(
            _msg(
                "notification_post",
                {"notification": _notif_dict(f"bad-{idx}", pkg=pkg, icon_png_b64=bad_b64)},
            )
        )
        assert store.get_icon_png(pkg) is None

    # Exact MAX_ICON_PNG_BYTES PNG is accepted.
    exact_raw, exact_b64 = _make_png_b64(MAX_ICON_PNG_BYTES)
    store.apply_message(
        _msg(
            "notification_post",
            {"notification": _notif_dict("exact", pkg="com.exact", icon_png_b64=exact_b64)},
        )
    )
    assert store.get_icon_png("com.exact") == exact_raw

    # LRU cache cap at 256: inserting 256 more entries should evict unless touched.
    # Touch com.exact via get_icon_png after inserting 255 entries so com.exact stays,
    # and pkg_0 (inserted right after) becomes the oldest and gets evicted on #256.
    for i in range(255):
        _, b64 = _make_png_b64(16)
        store.apply_message(
            _msg(
                "notification_post",
                {"notification": _notif_dict(f"lru-{i}", pkg=f"com.lru.{i}", icon_png_b64=b64)},
            )
        )
    assert store.get_icon_png("com.exact") == exact_raw  # refreshes com.exact to MRU

    _, b64_last = _make_png_b64(16)
    store.apply_message(
        _msg(
            "notification_post",
            {"notification": _notif_dict("lru-255", pkg="com.lru.255", icon_png_b64=b64_last)},
        )
    )
    assert store.get_icon_png("com.exact") == exact_raw
    assert store.get_icon_png("com.lru.0") is None
    assert store.get_icon_png("com.lru.255") is not None


def test_on_disconnected_resets_transient_state_and_notifies():
    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    store.apply_message(
        _msg(
            "device_status",
            {
                "battery_pct": 90,
                "charging": True,
                "wifi_connected": True,
                "wifi_ssid": "Office",
                "wifi_signal": 4,
                "dnd_enabled": True,
                "ringer_mode": "silent",
                "dnd_access": True,
            },
        )
    )
    store.apply_message(_msg("lock_state", {"locked": True, "screen_on": False}))
    store.apply_message(
        _msg(
            "media_metadata",
            {
                "active": True,
                "package_name": "com.spotify.music",
                "app_name": "Spotify",
                "title": "Song",
                "artist": "Artist",
                "album": "Album",
                "playback_state": "playing",
                "can_play_pause": True,
                "can_next": True,
                "can_previous": True,
            },
        )
    )
    store.apply_message(_msg("notification_post", {"notification": _notif_dict("k1", post_time=10)}))
    store.apply_message(_msg("notification_post", {"notification": _notif_dict("k2", post_time=20)}))
    received.clear()

    ev = store.on_disconnected()
    assert len(received) == 1
    assert received[0] == ev
    assert set(ev.withdrawn_keys) == {"k1", "k2"}
    assert ev.notifications_changed is True
    assert ev.status_changed is True
    assert ev.lock_changed is True
    assert ev.media_changed is True
    assert store.notifications == []
    assert store.media_metadata == MediaMetadata.inactive()
    assert store.lock_state == LockState(locked=False, screen_on=True)
    assert store.device_status == DeviceStatus(
        battery_pct=-1,
        charging=False,
        wifi_connected=False,
        wifi_ssid="",
        wifi_signal=0,
        dnd_enabled=False,
        ringer_mode="normal",
        dnd_access=False,
    )


def test_screen_config_initial_default():
    store = PhoneStateStore()
    assert store.screen_config == ScreenConfig.idle()
    assert store.screen_config.active is False
    assert store.screen_config.state == "idle"
    assert store.screen_config.accessibility_enabled is False


def test_screen_config_and_screen_stop_preserve_accessibility_enabled():
    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    e1 = store.apply_message(
        _msg(
            "screen_config",
            {
                "active": True,
                "width": 1080,
                "height": 2400,
                "rotation": 90,
                "accessibility_enabled": True,
                "state": "streaming",
                "reason": "",
            },
        )
    )
    assert e1 == StoreEvents(screen_changed=True)
    assert store.screen_config == ScreenConfig(
        active=True,
        width=1080,
        height=2400,
        rotation=90,
        accessibility_enabled=True,
        state="streaming",
        reason="",
    )

    e2 = store.apply_message(_msg("screen_stop", {"reason": "phone_locked"}))
    assert e2 == StoreEvents(screen_changed=True)
    assert store.screen_config == ScreenConfig(
        active=False,
        width=0,
        height=0,
        rotation=0,
        accessibility_enabled=True,
        state="stopped",
        reason="phone_locked",
    )
    assert len(received) == 2


def test_screen_config_resets_to_idle_on_disconnected():
    store = PhoneStateStore()
    store.apply_message(
        _msg(
            "screen_config",
            {
                "active": True,
                "width": 1080,
                "height": 2400,
                "rotation": 0,
                "accessibility_enabled": True,
                "state": "streaming",
                "reason": "",
            },
        )
    )

    ev = store.on_disconnected()
    assert ev.screen_changed is True
    assert store.screen_config == ScreenConfig.idle()


def test_set_screen_state_local_preserves_accessibility_enabled():
    store = PhoneStateStore()
    store.apply_message(
        _msg(
            "screen_config",
            {
                "active": True,
                "width": 1080,
                "height": 2400,
                "rotation": 180,
                "accessibility_enabled": True,
                "state": "streaming",
                "reason": "",
            },
        )
    )

    updated = store.set_screen_state_local("error", "encoder_error")
    assert updated == ScreenConfig(
        active=False,
        width=0,
        height=0,
        rotation=0,
        accessibility_enabled=True,
        state="error",
        reason="encoder_error",
    )
    assert store.screen_config == updated


def _make_transfer(
    transfer_id: str,
    *,
    direction: str = "desktop_to_phone",
    purpose: str = "file",
    filename: str = "photo.jpg",
    mime_type: str = "image/jpeg",
    size_bytes: int = 1000,
    bytes_transferred: int = 0,
    state: str = "queued",
    saved_path: str | None = None,
    error: str = "",
):
    from phonelink.transfer.manager import TransferRecord

    return TransferRecord(
        transfer_id=transfer_id,
        direction=direction,
        purpose=purpose,
        filename=filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        bytes_transferred=bytes_transferred,
        state=state,
        saved_path=saved_path,
        error=error,
    )


def test_transfers_initial_empty():
    store = PhoneStateStore()
    assert store.transfers == []
    assert StoreEvents().transfers_changed is False


def test_upsert_transfer_order_progress_dedup_and_copy_safety():
    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    t1 = _make_transfer("tx-1", filename="first.txt", size_bytes=100, state="queued")
    e1 = store.upsert_transfer(t1)
    assert e1 == StoreEvents(transfers_changed=True)
    assert [r.transfer_id for r in store.transfers] == ["tx-1"]

    # Mutating caller's TransferRecord must not mutate store state.
    t1.state = "failed"
    assert store.transfers[0].state == "queued"

    # Inserting a second transfer places most recent first.
    t2 = _make_transfer("tx-2", filename="second.txt", size_bytes=200, state="offering")
    e2 = store.upsert_transfer(t2)
    assert e2 == StoreEvents(transfers_changed=True)
    assert [r.transfer_id for r in store.transfers] == ["tx-2", "tx-1"]

    # Updating progress on tx-1 updates in place without jumping rows or dropping order.
    t1_prog = _make_transfer(
        "tx-1",
        filename="first.txt",
        size_bytes=100,
        bytes_transferred=50,
        state="transferring",
    )
    e3 = store.upsert_transfer(t1_prog)
    assert e3 == StoreEvents(transfers_changed=True)
    assert [r.transfer_id for r in store.transfers] == ["tx-2", "tx-1"]
    assert store.transfers[1].bytes_transferred == 50
    assert store.transfers[1].state == "transferring"

    # Exact duplicate upsert emits no change event.
    e_dup = store.upsert_transfer(t1_prog)
    assert e_dup == StoreEvents()
    assert len(received) == 3

    # Mutating returned snapshot must not mutate store state.
    snap = store.transfers[0]
    snap.filename = "mutated.txt"
    assert store.transfers[0].filename == "second.txt"


def test_clear_finished_transfers_preserves_active_and_notifies():
    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    assert store.clear_finished_transfers() == StoreEvents()
    assert received == []

    store.upsert_transfer(_make_transfer("tx-queued", state="queued"))
    store.upsert_transfer(_make_transfer("tx-offering", state="offering"))
    store.upsert_transfer(_make_transfer("tx-active", state="transferring", bytes_transferred=50))
    store.upsert_transfer(_make_transfer("tx-done", state="completed", bytes_transferred=1000))
    store.upsert_transfer(_make_transfer("tx-fail", state="failed", error="io_error"))
    store.upsert_transfer(_make_transfer("tx-cancel", state="cancelled", error="user_cancelled"))
    received.clear()

    ev = store.clear_finished_transfers()
    assert ev == StoreEvents(transfers_changed=True)
    assert received == [ev]
    assert [r.transfer_id for r in store.transfers] == ["tx-active", "tx-offering", "tx-queued"]

    # Second call with only active transfers is a no-op.
    assert store.clear_finished_transfers() == StoreEvents()
    assert len(received) == 1


def test_on_disconnected_preserves_transfer_records():
    store = PhoneStateStore()
    done = _make_transfer(
        "tx-done",
        direction="phone_to_desktop",
        filename="report.pdf",
        size_bytes=500,
        bytes_transferred=500,
        state="completed",
        saved_path="/home/user/Downloads/report.pdf",
    )
    active = _make_transfer("tx-active", state="transferring", bytes_transferred=200)
    store.upsert_transfer(done)
    store.upsert_transfer(active)

    ev = store.on_disconnected()
    assert ev.transfers_changed is False
    assert [r.transfer_id for r in store.transfers] == ["tx-active", "tx-done"]
    assert store.transfers[1].state == "completed"
    assert store.transfers[1].saved_path == "/home/user/Downloads/report.pdf"

    # TransferManager.cancel_all("disconnected") subsequently updates in-flight record to cancelled.
    cancelled_active = _make_transfer(
        "tx-active",
        state="cancelled",
        bytes_transferred=200,
        error="disconnected",
    )
    ev2 = store.upsert_transfer(cancelled_active)
    assert ev2 == StoreEvents(transfers_changed=True)
    assert store.transfers[0].state == "cancelled"
    assert store.transfers[0].error == "disconnected"
    assert store.transfers[1].state == "completed"


def test_clipboard_state_defaults_updates_and_disconnect_preservation():
    from phonelink.state.store import ClipboardState

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    assert store.clipboard_state is None
    assert store.auto_clipboard_sync is True
    assert StoreEvents().clipboard_changed is False

    # No-op set_clipboard_state(None) emits nothing.
    assert store.set_clipboard_state(None) == StoreEvents()
    assert received == []

    # Setting clipboard state emits clipboard_changed=True.
    state = ClipboardState(
        content_type="text",
        text="Hello 你好",
        mime_type="text/plain",
        image_bytes=None,
        content_hash="a" * 64,
        source="android",
        applied_to_local=True,
    )
    e1 = store.set_clipboard_state(state)
    assert e1 == StoreEvents(clipboard_changed=True)
    assert store.clipboard_state == state
    assert len(received) == 1

    # Identical state emits nothing.
    assert store.set_clipboard_state(state) == StoreEvents()
    assert len(received) == 1

    # auto_clipboard_sync toggles and deduplicates.
    assert store.set_auto_clipboard_sync(True) == StoreEvents()
    e2 = store.set_auto_clipboard_sync(False)
    assert e2 == StoreEvents(clipboard_changed=True)
    assert store.auto_clipboard_sync is False
    assert len(received) == 2

    # Disconnect preserves clipboard_state and auto_clipboard_sync.
    ev_disc = store.on_disconnected()
    assert ev_disc.clipboard_changed is False
    assert store.clipboard_state == state
    assert store.auto_clipboard_sync is False
