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


JPEG_MAGIC = b"\xff\xd8\xff"


def _make_jpeg_b64(size: int = 16) -> tuple[bytes, str]:
    raw = JPEG_MAGIC + (b"\x01" * max(0, size - len(JPEG_MAGIC)))
    return raw, base64.b64encode(raw).decode("ascii")


def _photo_item(photo_id: str, filename: str | None = None):
    from phonelink.state.models import PhotoItem

    return PhotoItem(
        photo_id=photo_id,
        filename=filename or f"{photo_id}.jpg",
        mime_type="image/jpeg",
        size_bytes=12345,
        width=1080,
        height=1920,
        date_taken_ms=1733068800000,
    )


def test_photos_initial_defaults():
    store = PhoneStateStore()
    assert store.photos == []
    assert store.photos_permission_granted is False
    assert store.photos_partial_access is False
    assert store.photos_next_cursor == ""
    assert store.photos_has_more is False
    assert store.photos_loaded is False
    assert StoreEvents().photos_changed is False
    assert StoreEvents().photo_thumbnail_ready is None
    assert StoreEvents().photos_refresh_needed is False


def test_apply_photos_list_replace_append_dedup_and_permission_denied():
    from phonelink.state.models import PhotosListResponse

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    page1 = PhotosListResponse(
        permission_granted=True,
        partial_access=False,
        photos=(_photo_item("p1"), _photo_item("p2")),
        next_cursor="1733068800000:2",
        has_more=True,
    )
    e1 = store.apply_photos_list(page1, append=False)
    assert e1 == StoreEvents(photos_changed=True)
    assert [p.photo_id for p in store.photos] == ["p1", "p2"]
    assert store.photos_permission_granted is True
    assert store.photos_partial_access is False
    assert store.photos_next_cursor == "1733068800000:2"
    assert store.photos_has_more is True
    assert store.photos_loaded is True

    # Returned list is a snapshot copy.
    snap = store.photos
    snap.clear()
    assert len(store.photos) == 2

    # Paginated append deduplicates photo_id while preserving order.
    page2 = PhotosListResponse(
        permission_granted=True,
        partial_access=True,
        photos=(_photo_item("p2", filename="p2-updated.jpg"), _photo_item("p3")),
        next_cursor="",
        has_more=False,
    )
    e2 = store.apply_photos_list(page2, append=True)
    assert e2 == StoreEvents(photos_changed=True)
    assert [p.photo_id for p in store.photos] == ["p1", "p2", "p3"]
    assert store.photos[1].filename == "p2-updated.jpg"
    assert store.photos_partial_access is True
    assert store.photos_next_cursor == ""
    assert store.photos_has_more is False

    # Replace mode replaces existing list.
    replace_resp = PhotosListResponse(
        permission_granted=True,
        partial_access=False,
        photos=(_photo_item("p9"),),
        next_cursor="",
        has_more=False,
    )
    store.apply_photos_list(replace_resp, append=False)
    assert [p.photo_id for p in store.photos] == ["p9"]

    # Cache a thumbnail and verify permission denied clears photos, flags, and thumbnails.
    from phonelink.state.models import PhotoThumbnailResponse

    _, jpg_b64 = _make_jpeg_b64(32)
    store.apply_photo_thumbnail(
        PhotoThumbnailResponse(
            photo_id="p9",
            mime_type="image/jpeg",
            width=128,
            height=128,
            data_b64=jpg_b64,
            error="",
        )
    )
    assert store.get_photo_thumbnail("p9") is not None

    denied = PhotosListResponse(
        permission_granted=False,
        partial_access=True,
        photos=(_photo_item("should-not-appear"),),
        next_cursor="100:1",
        has_more=True,
    )
    e_denied = store.apply_photos_list(denied, append=True)
    assert e_denied == StoreEvents(photos_changed=True)
    assert store.photos == []
    assert store.photos_permission_granted is False
    assert store.photos_partial_access is False
    assert store.photos_next_cursor == ""
    assert store.photos_has_more is False
    assert store.photos_loaded is True
    assert store.get_photo_thumbnail("p9") is None


def test_photo_thumbnails_validation_and_lru_eviction():
    from phonelink.state.models import PHOTO_THUMB_MAX_BYTES, PhotoThumbnailResponse

    store = PhoneStateStore(max_photo_thumbs=3)
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    # Error response, empty, invalid b64, bad magic, oversized decoded bytes are all ignored.
    bad_cases = [
        PhotoThumbnailResponse("bad-err", "image/jpeg", 0, 0, _make_jpeg_b64(16)[1], error="not_found"),
        PhotoThumbnailResponse("bad-empty", "image/jpeg", 0, 0, "", error=""),
        PhotoThumbnailResponse("bad-b64", "image/jpeg", 0, 0, "!!!not-base64!!!", error=""),
        PhotoThumbnailResponse(
            "bad-magic",
            "image/gif",
            10,
            10,
            base64.b64encode(b"GIF89a123456").decode("ascii"),
            error="",
        ),
        PhotoThumbnailResponse(
            "bad-size",
            "image/jpeg",
            10,
            10,
            _make_jpeg_b64(PHOTO_THUMB_MAX_BYTES + 1)[1],
            error="",
        ),
        PhotoThumbnailResponse(
            "bad-non-ascii",
            "image/jpeg",
            10,
            10,
            "aGVsbG8=\u20ac",
            error="",
        ),
    ]
    for resp in bad_cases:
        assert store.apply_photo_thumbnail(resp) == StoreEvents()
        assert store.get_photo_thumbnail(resp.photo_id) is None
    assert received == []

    # Valid JPEG and exact-limit PNG accepted.
    jpg_raw, jpg_b64 = _make_jpeg_b64(32)
    png_raw, png_b64 = _make_png_b64(PHOTO_THUMB_MAX_BYTES)
    jpg2_raw, jpg2_b64 = _make_jpeg_b64(24)
    jpg3_raw, jpg3_b64 = _make_jpeg_b64(20)

    ev1 = store.apply_photo_thumbnail(PhotoThumbnailResponse("t1", "image/jpeg", 64, 64, jpg_b64))
    assert ev1 == StoreEvents(photo_thumbnail_ready="t1")
    ev2 = store.apply_photo_thumbnail(PhotoThumbnailResponse("t2", "image/png", 64, 64, png_b64))
    assert ev2 == StoreEvents(photo_thumbnail_ready="t2")
    ev3 = store.apply_photo_thumbnail(PhotoThumbnailResponse("t3", "image/jpeg", 64, 64, jpg2_b64))
    assert ev3 == StoreEvents(photo_thumbnail_ready="t3")
    assert store.get_photo_thumbnail("t1") == jpg_raw  # refreshes t1 to MRU
    assert store.get_photo_thumbnail("t2") == png_raw  # refreshes t2 to MRU -> t3 is now LRU

    ev4 = store.apply_photo_thumbnail(PhotoThumbnailResponse("t4", "image/jpeg", 64, 64, jpg3_b64))
    assert ev4 == StoreEvents(photo_thumbnail_ready="t4")
    assert store.get_photo_thumbnail("t3") is None
    assert store.get_photo_thumbnail("t1") == jpg_raw
    assert store.get_photo_thumbnail("t2") == png_raw
    assert store.get_photo_thumbnail("t4") == jpg3_raw
    assert len(received) == 4


def test_photos_changed_message_reset_and_disconnect():
    from phonelink.state.models import PhotosListResponse, PhotoThumbnailResponse

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    ev_refresh = store.apply_message(_msg("photos_changed", {"reason": "media_store_changed"}))
    assert ev_refresh == StoreEvents(photos_refresh_needed=True)
    assert received == [ev_refresh]

    # Invalid photos_changed payload raises ProtocolError.
    from phonelink.protocol.framing import ProtocolError

    try:
        store.apply_message(_msg("photos_changed", {"reason": "bogus"}))
    except ProtocolError:
        pass
    else:
        raise AssertionError("Expected ProtocolError for invalid photos_changed reason")

    # reset_photos on empty store is a no-op.
    received.clear()
    assert store.reset_photos() == StoreEvents()
    assert received == []

    # Populate photos and thumbnail, then reset_photos().
    store.apply_photos_list(
        PhotosListResponse(
            permission_granted=True,
            partial_access=False,
            photos=(_photo_item("p1"),),
            next_cursor="10:1",
            has_more=True,
        )
    )
    store.apply_photo_thumbnail(
        PhotoThumbnailResponse("p1", "image/jpeg", 64, 64, _make_jpeg_b64(24)[1])
    )
    received.clear()

    ev_reset = store.reset_photos()
    assert ev_reset == StoreEvents(photos_changed=True)
    assert received == [ev_reset]
    assert store.photos == []
    assert store.photos_permission_granted is False
    assert store.photos_partial_access is False
    assert store.photos_next_cursor == ""
    assert store.photos_has_more is False
    assert store.photos_loaded is False
    assert store.get_photo_thumbnail("p1") is None

    # Populate again and verify on_disconnected() resets photos state and emits photos_changed=True.
    store.apply_photos_list(
        PhotosListResponse(
            permission_granted=True,
            partial_access=True,
            photos=(_photo_item("p2"),),
            next_cursor="20:1",
            has_more=True,
        )
    )
    store.apply_photo_thumbnail(
        PhotoThumbnailResponse("p2", "image/jpeg", 64, 64, _make_jpeg_b64(24)[1])
    )
    received.clear()

    ev_disc = store.on_disconnected()
    assert ev_disc.photos_changed is True
    assert store.photos == []
    assert store.photos_permission_granted is False
    assert store.photos_partial_access is False
    assert store.photos_next_cursor == ""
    assert store.photos_has_more is False
    assert store.photos_loaded is False
    assert store.get_photo_thumbnail("p2") is None

    # Second disconnect with no photos has photos_changed=False.
    ev_disc2 = store.on_disconnected()
    assert ev_disc2.photos_changed is False


# --- Phase 3 Plan 1: SMS, Contacts, Unread & Optimistic Send State ---


def _sim(
    sub_id: int = 1,
    display_name: str = "SIM 1",
    slot_index: int = 0,
    is_default: bool = True,
):
    from phonelink.state.models import SmsSimInfo

    return SmsSimInfo(
        sub_id=sub_id,
        display_name=display_name,
        slot_index=slot_index,
        is_default=is_default,
    )


def _sms_thread(
    thread_id: str,
    *,
    address: str = "+15551234567",
    display_name: str = "Alice",
    snippet: str = "Hello",
    timestamp_ms: int = 1000,
    is_mms: bool = False,
    is_group: bool = False,
    unread_hint: bool = False,
    sub_id: int = 1,
):
    from phonelink.state.models import SmsThread

    return SmsThread(
        thread_id=thread_id,
        address=address,
        display_name=display_name,
        snippet=snippet,
        timestamp_ms=timestamp_ms,
        is_mms=is_mms,
        is_group=is_group,
        unread_hint=unread_hint,
        sub_id=sub_id,
    )


def _sms_msg(
    msg_id: str,
    thread_id: str = "12",
    *,
    direction: str = "incoming",
    body: str = "Hello",
    timestamp_ms: int = 1000,
    is_mms: bool = False,
    status: str = "received",
    sub_id: int = 1,
    error: str = "",
):
    from phonelink.state.models import SmsMessage

    return SmsMessage(
        msg_id=msg_id,
        thread_id=thread_id,
        direction=direction,
        body=body,
        timestamp_ms=timestamp_ms,
        is_mms=is_mms,
        status=status,
        sub_id=sub_id,
        error=error,
    )


def test_sms_initial_defaults():
    store = PhoneStateStore()
    assert store.sms_permission_granted is False
    assert store.sms_loaded is False
    assert store.sms_sims == []
    assert store.sms_threads == []
    assert store.sms_threads_next_cursor == ""
    assert store.sms_threads_has_more is False
    assert store.contacts_permission_granted is False
    assert store.contacts == []
    assert store.get_sms_messages("12") == []
    assert store.get_sms_messages_meta("12") == ("", False)
    defaults = StoreEvents()
    assert defaults.sms_threads_changed is False
    assert defaults.sms_messages_changed is None
    assert defaults.contacts_changed is False
    assert defaults.sms_refresh_needed is False
    assert defaults.incoming_sms is None


def test_apply_sms_threads_pagination_dedup_and_permission_denied():
    from phonelink.state.models import SmsMessagesResponse, SmsThreadsResponse

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    page1 = SmsThreadsResponse(
        permission_granted=True,
        sims=(_sim(1, "SIM 1", 0, True), _sim(2, "SIM 2", 1, False)),
        threads=(
            _sms_thread("12", display_name="Alice", timestamp_ms=2000),
            _sms_thread("11", display_name="Bob", timestamp_ms=1500),
        ),
        next_cursor="1500:11",
        has_more=True,
    )
    e1 = store.apply_sms_threads(page1, append=False)
    assert e1 == StoreEvents(sms_threads_changed=True)
    assert store.sms_permission_granted is True
    assert store.sms_loaded is True
    assert len(store.sms_sims) == 2
    assert [t.thread_id for t in store.sms_threads] == ["12", "11"]
    assert store.sms_threads_next_cursor == "1500:11"
    assert store.sms_threads_has_more is True

    # Snapshot copies must not mutate internal store state.
    threads_snap = store.sms_threads
    threads_snap.clear()
    sims_snap = store.sms_sims
    sims_snap.clear()
    assert len(store.sms_threads) == 2
    assert len(store.sms_sims) == 2

    # Pagination append deduplicates thread_id and updates existing entry in place.
    page2 = SmsThreadsResponse(
        permission_granted=True,
        sims=(),
        threads=(
            _sms_thread("11", display_name="Bob", snippet="Updated", timestamp_ms=1500),
            _sms_thread("10", display_name="Carol", timestamp_ms=1000),
        ),
        next_cursor="",
        has_more=False,
    )
    e2 = store.apply_sms_threads(page2, append=True)
    assert e2 == StoreEvents(sms_threads_changed=True)
    assert [t.thread_id for t in store.sms_threads] == ["12", "11", "10"]
    assert store.sms_threads[1].snippet == "Updated"
    assert len(store.sms_sims) == 2
    assert store.sms_threads_next_cursor == ""
    assert store.sms_threads_has_more is False

    # Populate messages and a pending SMS, then verify permission_granted=False clears all.
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(_sms_msg("101", "12"),),
            next_cursor="1000:101",
            has_more=True,
        )
    )
    store.add_pending_sms("req-p", "12", "+15551234567", "Hi", 1, 3000)

    denied = SmsThreadsResponse(
        permission_granted=False,
        sims=(_sim(1),),
        threads=(_sms_thread("99"),),
        next_cursor="99:99",
        has_more=True,
    )
    e_denied = store.apply_sms_threads(denied, append=True)
    assert e_denied == StoreEvents(sms_threads_changed=True)
    assert store.sms_permission_granted is False
    assert store.sms_loaded is True
    assert store.sms_sims == []
    assert store.sms_threads == []
    assert store.sms_threads_next_cursor == ""
    assert store.sms_threads_has_more is False
    assert store.get_sms_messages("12") == []
    assert store.get_sms_messages_meta("12") == ("", False)


def test_sms_local_unread_clear_and_remark_on_newer_timestamp():
    from phonelink.state.models import SmsThreadsResponse

    store = PhoneStateStore()
    store.apply_sms_threads(
        SmsThreadsResponse(
            permission_granted=True,
            sims=(_sim(),),
            threads=(_sms_thread("12", timestamp_ms=5000, unread_hint=True),),
            next_cursor="",
            has_more=False,
        )
    )
    assert store.sms_threads[0].unread_hint is True

    received: list[StoreEvents] = []
    store.subscribe(received.append)

    ev_read = store.mark_sms_thread_read("12")
    assert ev_read == StoreEvents(sms_threads_changed=True)
    assert store.sms_threads[0].unread_hint is False
    assert received == [ev_read]

    # Marking already-read or unknown thread emits no redundant change.
    assert store.mark_sms_thread_read("12") == StoreEvents()
    assert store.mark_sms_thread_read("does-not-exist") == StoreEvents()

    # Refresh with the same timestamp_ms keeps local read state cleared.
    store.apply_sms_threads(
        SmsThreadsResponse(
            permission_granted=True,
            sims=(_sim(),),
            threads=(_sms_thread("12", timestamp_ms=5000, unread_hint=True),),
            next_cursor="",
            has_more=False,
        )
    )
    assert store.sms_threads[0].unread_hint is False

    # Refresh with an older timestamp_ms also stays cleared.
    store.apply_sms_threads(
        SmsThreadsResponse(
            permission_granted=True,
            sims=(_sim(),),
            threads=(_sms_thread("12", timestamp_ms=4999, unread_hint=True),),
            next_cursor="",
            has_more=False,
        )
    )
    assert store.sms_threads[0].unread_hint is False

    # Refresh with a strictly newer timestamp_ms re-marks unread from server hint.
    store.apply_sms_threads(
        SmsThreadsResponse(
            permission_granted=True,
            sims=(_sim(),),
            threads=(_sms_thread("12", timestamp_ms=5001, unread_hint=True),),
            next_cursor="",
            has_more=False,
        )
    )
    assert store.sms_threads[0].unread_hint is True


def test_apply_sms_messages_ordering_pagination_dedup_and_meta():
    from phonelink.state.models import SmsMessagesResponse

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    page1 = SmsMessagesResponse(
        permission_granted=True,
        thread_id="12",
        messages=(
            _sms_msg("102", "12", body="Second", timestamp_ms=2000),
            _sms_msg("101", "12", body="First", timestamp_ms=1000),
        ),
        next_cursor="1000:101",
        has_more=True,
    )
    e1 = store.apply_sms_messages(page1, append=False)
    assert e1 == StoreEvents(sms_messages_changed="12")
    assert received == [e1]
    assert [m.msg_id for m in store.get_sms_messages("12")] == ["101", "102"]
    assert store.get_sms_messages_meta("12") == ("1000:101", True)

    # Older page appended deduplicates msg_id "101" and orders oldest -> newest.
    page2 = SmsMessagesResponse(
        permission_granted=True,
        thread_id="12",
        messages=(
            _sms_msg("101", "12", body="First-updated", timestamp_ms=1000),
            _sms_msg("9", "12", body="Zero", timestamp_ms=500),
            _sms_msg("10", "12", body="Zero-tie", timestamp_ms=500),
        ),
        next_cursor="",
        has_more=False,
    )
    e2 = store.apply_sms_messages(page2, append=True)
    assert e2 == StoreEvents(sms_messages_changed="12")
    msgs = store.get_sms_messages("12")
    assert [m.msg_id for m in msgs] == ["9", "10", "101", "102"]
    assert msgs[2].body == "First-updated"
    assert store.get_sms_messages_meta("12") == ("", False)


def test_optimistic_sms_lifecycle_and_out_of_order_delivery():
    from phonelink.state.models import SmsSendResult

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    e_add = store.add_pending_sms(
        request_id="req-1",
        thread_id="12",
        address="+15551234567",
        body="On my way",
        sub_id=1,
        timestamp_ms=10_000,
    )
    assert e_add == StoreEvents(sms_messages_changed="12")
    pending = store.get_sms_messages("12")
    assert len(pending) == 1
    assert pending[0].msg_id == "req-1"
    assert pending[0].direction == "outgoing"
    assert pending[0].status == "sending"
    assert pending[0].error == ""
    assert pending[0].sub_id == 1

    # sending -> sent
    e_sent = store.apply_sms_send_result(
        SmsSendResult(request_id="req-1", status="sent", error="", msg_id="201", thread_id="12")
    )
    assert e_sent == StoreEvents(sms_messages_changed="12")
    assert store.get_sms_messages("12")[0].status == "sent"

    # sent -> delivered
    e_deliv = store.apply_sms_send_result(
        SmsSendResult(request_id="req-1", status="delivered", error="", msg_id="201", thread_id="12")
    )
    assert e_deliv == StoreEvents(sms_messages_changed="12")
    assert store.get_sms_messages("12")[0].status == "delivered"

    # Out-of-order "sent" after "delivered" is ignored (no downgrade).
    received.clear()
    e_stale = store.apply_sms_send_result(
        SmsSendResult(request_id="req-1", status="sent", error="", msg_id="201", thread_id="12")
    )
    assert e_stale == StoreEvents()
    assert received == []
    assert store.get_sms_messages("12")[0].status == "delivered"

    # Out-of-order "failed" after "delivered" is also ignored.
    e_stale_fail = store.apply_sms_send_result(
        SmsSendResult(
            request_id="req-1",
            status="failed",
            error="send_error",
            msg_id="",
            thread_id="12",
        )
    )
    assert e_stale_fail == StoreEvents()
    assert store.get_sms_messages("12")[0].status == "delivered"
    assert store.get_sms_messages("12")[0].error == ""

    # Unknown request_id is ignored safely.
    assert (
        store.apply_sms_send_result(
            SmsSendResult(request_id="unknown-req", status="sent", error="", msg_id="", thread_id="12")
        )
        == StoreEvents()
    )


def test_optimistic_sms_new_thread_key_migration_on_send_result():
    from phonelink.state.models import SmsSendResult

    store = PhoneStateStore()
    e_add = store.add_pending_sms(
        request_id="req-new",
        thread_id="",
        address="+1 555-123-4567",
        body="First message!",
        sub_id=2,
        timestamp_ms=20_000,
    )
    assert e_add == StoreEvents(sms_messages_changed="new:+15551234567")
    assert len(store.get_sms_messages("new:+15551234567")) == 1
    assert store.get_sms_messages("42") == []

    # Resolved thread_id migrates the pending entry from synthetic key to "42".
    e_res = store.apply_sms_send_result(
        SmsSendResult(request_id="req-new", status="sent", error="", msg_id="500", thread_id="42")
    )
    assert e_res == StoreEvents(sms_messages_changed="42")
    assert store.get_sms_messages("new:+15551234567") == []
    migrated = store.get_sms_messages("42")
    assert len(migrated) == 1
    assert migrated[0].msg_id == "req-new"
    assert migrated[0].thread_id == "42"
    assert migrated[0].status == "sent"


def test_optimistic_sms_reconciliation_drops_match_and_keeps_unpersisted_and_failed():
    from phonelink.state.models import SmsMessagesResponse, SmsSendResult

    store = PhoneStateStore()
    # 1) Will match confirmed outgoing within ±120_000 ms (exact boundary +120_000).
    store.add_pending_sms("req-match", "12", "+15551234567", "Matched", 1, 100_000)
    store.apply_sms_send_result(SmsSendResult("req-match", "sent", "", "m1", "12"))

    # 2) Unpersisted OEM-omitted sent bubble -> must stay intact.
    store.add_pending_sms("req-oem", "12", "+15551234567", "OEM omitted", 1, 105_000)
    store.apply_sms_send_result(SmsSendResult("req-oem", "sent", "", "", "12"))

    # 3) Outside ±120_000 ms window -> must stay intact.
    store.add_pending_sms("req-far", "12", "+15551234567", "Same text far", 1, 100_000)
    store.apply_sms_send_result(SmsSendResult("req-far", "delivered", "", "", "12"))

    # 4) Failed optimistic bubble retains error and is NOT dropped even if body matches.
    store.add_pending_sms("req-fail", "12", "+15551234567", "Matched", 1, 100_000)
    store.apply_sms_send_result(
        SmsSendResult("req-fail", "failed", "no_service", "", "12")
    )

    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(
                # Matches req-match (exact +120_000 ms boundary)
                _sms_msg("301", "12", direction="outgoing", body="Matched", timestamp_ms=220_000, status="sent"),
                # Incoming with same body must NOT reconcile req-oem
                _sms_msg("302", "12", direction="incoming", body="OEM omitted", timestamp_ms=105_000, status="received"),
                # Outgoing outside window (+120_001 ms) must NOT reconcile req-far
                _sms_msg("303", "12", direction="outgoing", body="Same text far", timestamp_ms=220_001, status="sent"),
            ),
            next_cursor="",
            has_more=False,
        )
    )

    msgs = store.get_sms_messages("12")
    ids_and_status = [(m.msg_id, m.status, m.error) for m in msgs]
    assert ("req-match", "sent", "") not in ids_and_status
    assert ("301", "sent", "") in ids_and_status
    assert ("req-oem", "sent", "") in ids_and_status
    assert ("req-far", "delivered", "") in ids_and_status
    assert ("req-fail", "failed", "no_service") in ids_and_status


def test_optimistic_sms_reconciliation_one_to_one_for_duplicate_body():
    from phonelink.state.models import SmsMessagesResponse, SmsSendResult

    store = PhoneStateStore()
    store.add_pending_sms("req-dup-1", "12", "+15551234567", "ok", 1, 10_000)
    store.add_pending_sms("req-dup-2", "12", "+15551234567", "ok", 1, 12_000)
    store.apply_sms_send_result(SmsSendResult("req-dup-1", "sent", "", "", "12"))
    store.apply_sms_send_result(SmsSendResult("req-dup-2", "sent", "", "", "12"))

    # Only one confirmed "ok" persisted so far -> only one pending bubble is dropped.
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(
                _sms_msg("401", "12", direction="outgoing", body="ok", timestamp_ms=10_500, status="sent"),
            ),
            next_cursor="",
            has_more=False,
        )
    )

    msg_ids = [m.msg_id for m in store.get_sms_messages("12")]
    assert "401" in msg_ids
    assert "req-dup-1" not in msg_ids
    assert "req-dup-2" in msg_ids

    # Second refresh still omitting the second "ok" must NOT falsely drop req-dup-2
    # against already-consumed msg_id "401".
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(
                _sms_msg("401", "12", direction="outgoing", body="ok", timestamp_ms=10_500, status="sent"),
            ),
            next_cursor="",
            has_more=False,
        )
    )
    msg_ids_after_refresh = [m.msg_id for m in store.get_sms_messages("12")]
    assert "401" in msg_ids_after_refresh
    assert "req-dup-1" not in msg_ids_after_refresh
    assert "req-dup-2" in msg_ids_after_refresh

    # Once the second confirmed "ok" arrives, req-dup-2 reconciles cleanly.
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(
                _sms_msg("401", "12", direction="outgoing", body="ok", timestamp_ms=10_500, status="sent"),
                _sms_msg("402", "12", direction="outgoing", body="ok", timestamp_ms=12_500, status="sent"),
            ),
            next_cursor="",
            has_more=False,
        )
    )
    assert [m.msg_id for m in store.get_sms_messages("12")] == ["401", "402"]


def test_optimistic_sms_preexisting_confirmed_does_not_falsely_drop_new_send():
    from phonelink.state.models import SmsMessagesResponse, SmsSendResult

    store = PhoneStateStore()
    # Confirmed outgoing "ok" already exists in thread "12".
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(
                _sms_msg("501", "12", direction="outgoing", body="ok", timestamp_ms=10_000, status="sent"),
            ),
            next_cursor="",
            has_more=False,
        )
    )

    # User sends another "ok" within 2 minutes; OEM omits it on refresh.
    store.add_pending_sms("req-new-ok", "12", "+15551234567", "ok", 1, 15_000)
    store.apply_sms_send_result(SmsSendResult("req-new-ok", "sent", "", "", "12"))
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(
                _sms_msg("501", "12", direction="outgoing", body="ok", timestamp_ms=10_000, status="sent"),
            ),
            next_cursor="",
            has_more=False,
        )
    )
    msg_ids = [m.msg_id for m in store.get_sms_messages("12")]
    assert "501" in msg_ids
    assert "req-new-ok" in msg_ids


def test_optimistic_sms_migration_reconciles_against_already_loaded_thread():
    from phonelink.state.models import SmsMessagesResponse, SmsSendResult

    store = PhoneStateStore()
    store.add_pending_sms(
        request_id="req-race",
        thread_id="",
        address="+15551234567",
        body="First message!",
        sub_id=1,
        timestamp_ms=20_000,
    )
    # apply_sms_messages for resolved thread "42" arrives BEFORE sms_send_result.
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="42",
            messages=(
                _sms_msg(
                    "600",
                    "42",
                    direction="outgoing",
                    body="First message!",
                    timestamp_ms=20_500,
                    status="sent",
                ),
            ),
            next_cursor="",
            has_more=False,
        )
    )
    ev = store.apply_sms_send_result(
        SmsSendResult(request_id="req-race", status="sent", error="", msg_id="600", thread_id="42")
    )
    assert ev == StoreEvents(sms_messages_changed="42")
    assert store.get_sms_messages("new:+15551234567") == []
    assert [m.msg_id for m in store.get_sms_messages("42")] == ["600"]


def test_contacts_search_and_sms_changed_events():
    from phonelink.protocol.framing import ProtocolError
    from phonelink.state.models import ContactEntry, ContactsSearchResponse
    from phonelink.state.store import IncomingSmsAlert

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    e_contacts = store.apply_contacts_search(
        ContactsSearchResponse(
            permission_granted=True,
            contacts=(
                ContactEntry("c-1", "Alice", "+15551234567", "Mobile"),
            ),
        )
    )
    assert e_contacts == StoreEvents(contacts_changed=True)
    assert store.contacts_permission_granted is True
    assert len(store.contacts) == 1
    assert store.contacts[0].display_name == "Alice"

    # Snapshot copy must not mutate store.
    snap = store.contacts
    snap.clear()
    assert len(store.contacts) == 1

    # Permission denied clears contacts.
    e_denied = store.apply_contacts_search(
        ContactsSearchResponse(
            permission_granted=False,
            contacts=(ContactEntry("c-2", "Ignored", "+1", "Home"),),
        )
    )
    assert e_denied == StoreEvents(contacts_changed=True)
    assert store.contacts_permission_granted is False
    assert store.contacts == []

    # sms_changed(reason="sms_received") emits both sms_refresh_needed and incoming_sms.
    received.clear()
    e_in = store.apply_message(
        _msg(
            "sms_changed",
            {
                "reason": "sms_received",
                "thread_id": "12",
                "sender": "+15551234567",
                "display_name": "Alice",
                "body_preview": "Dinner at 7? 🍜",
            },
        )
    )
    expected_alert = IncomingSmsAlert(
        thread_id="12",
        sender="+15551234567",
        display_name="Alice",
        body_preview="Dinner at 7? 🍜",
    )
    assert e_in == StoreEvents(sms_refresh_needed=True, incoming_sms=expected_alert)
    assert received == [e_in]

    # sms_changed(reason="sms_store_changed") emits refresh only (no incoming alert).
    e_store = store.apply_message(
        _msg(
            "sms_changed",
            {
                "reason": "sms_store_changed",
                "thread_id": "12",
                "sender": "",
                "display_name": "",
                "body_preview": "",
            },
        )
    )
    assert e_store == StoreEvents(sms_refresh_needed=True, incoming_sms=None)

    # Invalid sms_changed payload raises ProtocolError.
    try:
        store.apply_message(_msg("sms_changed", {"reason": "invalid"}))
    except ProtocolError:
        pass
    else:
        raise AssertionError("Expected ProtocolError for invalid sms_changed reason")


def test_on_disconnected_clears_sms_contacts_unread_and_pending_state():
    from phonelink.state.models import (
        ContactEntry,
        ContactsSearchResponse,
        SmsMessagesResponse,
        SmsThreadsResponse,
    )

    store = PhoneStateStore()
    store.apply_sms_threads(
        SmsThreadsResponse(
            permission_granted=True,
            sims=(_sim(),),
            threads=(_sms_thread("12", timestamp_ms=5000, unread_hint=True),),
            next_cursor="5000:12",
            has_more=True,
        )
    )
    store.mark_sms_thread_read("12")
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(_sms_msg("101", "12"),),
            next_cursor="1000:101",
            has_more=True,
        )
    )
    store.add_pending_sms("req-1", "12", "+15551234567", "Pending", 1, 6000)
    store.apply_contacts_search(
        ContactsSearchResponse(
            permission_granted=True,
            contacts=(ContactEntry("c-1", "Alice", "+15551234567", "Mobile"),),
        )
    )

    ev = store.on_disconnected()
    assert ev.sms_threads_changed is True
    assert ev.contacts_changed is True
    assert store.sms_permission_granted is False
    assert store.sms_loaded is False
    assert store.sms_sims == []
    assert store.sms_threads == []
    assert store.sms_threads_next_cursor == ""
    assert store.sms_threads_has_more is False
    assert store.get_sms_messages("12") == []
    assert store.get_sms_messages_meta("12") == ("", False)
    assert store.contacts_permission_granted is False
    assert store.contacts == []

    # Second disconnect emits sms_threads_changed=False and contacts_changed=False.
    ev2 = store.on_disconnected()
    assert ev2.sms_threads_changed is False
    assert ev2.contacts_changed is False

    # Reconnecting and receiving the same thread with unread_hint=True must NOT
    # be suppressed by pre-disconnect read state.
    store.apply_sms_threads(
        SmsThreadsResponse(
            permission_granted=True,
            sims=(_sim(),),
            threads=(_sms_thread("12", timestamp_ms=5000, unread_hint=True),),
            next_cursor="",
            has_more=False,
        )
    )
    assert store.sms_threads[0].unread_hint is True


def test_find_pending_sms_thread_id():
    from phonelink.state.models import SmsSendResult

    store = PhoneStateStore()
    assert store.find_pending_sms_thread_id("missing") is None
    store.add_pending_sms("req-new", "", "+1 555-123-4567", "Hello", 1, 1000)
    assert store.find_pending_sms_thread_id("req-new") == "new:+15551234567"
    store.apply_sms_send_result(
        SmsSendResult(request_id="req-new", status="sent", error="", msg_id="", thread_id="42")
    )
    assert store.find_pending_sms_thread_id("req-new") == "42"
    store.on_disconnected()
    assert store.find_pending_sms_thread_id("req-new") is None


def test_sms_message_sort_key_bijective_tie_break_for_sms_and_mms():
    from phonelink.state.models import SmsMessagesResponse

    store = PhoneStateStore()
    store.apply_sms_messages(
        SmsMessagesResponse(
            permission_granted=True,
            thread_id="12",
            messages=(
                _sms_msg("mms:10", "12", timestamp_ms=5000),
                _sms_msg("sms:10", "12", timestamp_ms=5000),
                _sms_msg("sms:9", "12", timestamp_ms=5000),
            ),
            next_cursor="",
            has_more=False,
        )
    )
    assert [m.msg_id for m in store.get_sms_messages("12")] == ["sms:9", "sms:10", "mms:10"]


def test_optimistic_sms_migration_moves_sibling_new_thread_entries():
    from phonelink.state.models import SmsSendResult

    store = PhoneStateStore()
    store.add_pending_sms("req-1", "", "+1 555-123-4567", "First", 1, 10_000)
    store.add_pending_sms("req-2", "", "+1 555-123-4567", "Second", 1, 11_000)

    ev1 = store.apply_sms_send_result(
        SmsSendResult(request_id="req-1", status="sent", error="", msg_id="700", thread_id="42")
    )
    assert ev1 == StoreEvents(sms_messages_changed="42")
    assert store.get_sms_messages("new:+15551234567") == []

    ev2 = store.apply_sms_send_result(
        SmsSendResult(
            request_id="req-2",
            status="failed",
            error="no_service",
            msg_id="",
            thread_id="",
        )
    )
    assert ev2 == StoreEvents(sms_messages_changed="42")
    assert store.get_sms_messages("new:+15551234567") == []
    msgs = store.get_sms_messages("42")
    assert [(m.msg_id, m.status, m.error) for m in msgs] == [
        ("req-1", "sent", ""),
        ("req-2", "failed", "no_service"),
    ]


# --- Phase 3 Plan 2: Phone Calls & Bluetooth HFP ---


def _call_state_dict(
    state: str,
    *,
    call_id: str = "",
    number: str = "",
    display_name: str = "",
    direction: str = "",
    started_at_ms: int = 0,
    muted: bool = False,
    bt_hfp_active: bool = False,
) -> dict:
    return {
        "state": state,
        "call_id": call_id,
        "number": number,
        "display_name": display_name,
        "direction": direction,
        "started_at_ms": started_at_ms,
        "muted": muted,
        "bt_hfp_active": bt_hfp_active,
    }


def _call_log_entry(
    entry_id: str,
    *,
    number: str = "+15551234567",
    display_name: str = "Alice",
    call_type: str = "incoming",
    timestamp_ms: int = 1733068700000,
    duration_sec: int = 60,
    sub_id: int = 1,
):
    from phonelink.state.models import CallLogEntry

    return CallLogEntry(
        entry_id=entry_id,
        number=number,
        display_name=display_name,
        call_type=call_type,
        timestamp_ms=timestamp_ms,
        duration_sec=duration_sec,
        sub_id=sub_id,
    )


def test_calls_initial_defaults():
    from phonelink.calls import HfpAudioStatus
    from phonelink.state.models import CallState

    store = PhoneStateStore()
    assert store.call_state == CallState.idle()
    assert store.call_log_permission_granted is False
    assert store.call_log_loaded is False
    assert store.call_log_entries == []
    assert store.call_log_next_cursor == ""
    assert store.call_log_has_more is False
    assert store.bt_hfp_status == HfpAudioStatus()
    ev = StoreEvents()
    assert ev.call_state_changed is False
    assert ev.incoming_call_alert is None
    assert ev.withdraw_call_alert is False
    assert ev.call_log_changed is False
    assert ev.calls_refresh_needed is False
    assert ev.bt_hfp_changed is False


def test_call_state_ringing_alert_edge_trigger_dedup_and_withdraw():
    from phonelink.state.models import CallState

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    # Transition idle -> ringing emits incoming_call_alert.
    e1 = store.apply_message(
        _msg(
            "call_state",
            _call_state_dict(
                "ringing",
                call_id="c1",
                number="+15551234567",
                display_name="Alice",
                direction="incoming",
                started_at_ms=1000,
                muted=False,
                bt_hfp_active=False,
            ),
        )
    )
    assert e1.call_state_changed is True
    assert e1.incoming_call_alert == store.call_state
    assert e1.withdraw_call_alert is False
    assert len(received) == 1

    # Updating muted / bt_hfp_active on same ringing call_id MUST NOT re-emit alert.
    e2 = store.apply_message(
        _msg(
            "call_state",
            _call_state_dict(
                "ringing",
                call_id="c1",
                number="+15551234567",
                display_name="Alice",
                direction="incoming",
                started_at_ms=1000,
                muted=True,
                bt_hfp_active=True,
            ),
        )
    )
    assert e2 == StoreEvents(
        call_state_changed=True,
        incoming_call_alert=None,
        withdraw_call_alert=False,
    )
    assert len(received) == 2

    # Different ringing call_id DOES emit a new incoming_call_alert.
    e3 = store.apply_message(
        _msg(
            "call_state",
            _call_state_dict(
                "ringing",
                call_id="c2",
                number="+15559876543",
                display_name="Bob",
                direction="incoming",
                started_at_ms=2000,
            ),
        )
    )
    assert e3.call_state_changed is True
    assert e3.incoming_call_alert is not None
    assert e3.incoming_call_alert.call_id == "c2"
    assert e3.withdraw_call_alert is False

    # Answer (ringing -> active) withdraws alert.
    e4 = store.apply_call_state(
        CallState(
            state="active",
            call_id="c2",
            number="+15559876543",
            display_name="Bob",
            direction="incoming",
            started_at_ms=2500,
            muted=False,
            bt_hfp_active=True,
        )
    )
    assert e4 == StoreEvents(
        call_state_changed=True,
        incoming_call_alert=None,
        withdraw_call_alert=True,
    )

    # Identical state emits nothing.
    assert store.apply_call_state(store.call_state) == StoreEvents()

    # Returning ringing -> idle via disconnect also withdraws alert.
    store.apply_call_state(
        CallState(
            state="ringing",
            call_id="c3",
            number="+15550001111",
            display_name="Carol",
            direction="incoming",
            started_at_ms=3000,
            muted=False,
            bt_hfp_active=False,
        )
    )
    ev_disc = store.on_disconnected()
    assert ev_disc.call_state_changed is True
    assert ev_disc.withdraw_call_alert is True
    assert store.call_state == CallState.idle()


def test_transient_dialing_set_and_clear():
    from phonelink.calls import HfpAudioStatus
    from phonelink.state.models import CallState

    store = PhoneStateStore()
    store.set_bt_hfp_status(
        HfpAudioStatus(bt_connected=True, hfp_available=True, sco_active=True, dtmf_supported=True)
    )

    e1 = store.set_transient_dialing("+15551234567", "Alice")
    assert e1 == StoreEvents(call_state_changed=True)
    assert store.call_state == CallState(
        state="dialing",
        call_id="pending-dial",
        number="+15551234567",
        display_name="Alice",
        direction="outgoing",
        started_at_ms=0,
        muted=False,
        bt_hfp_active=True,
    )

    # No-op when not idle.
    assert store.set_transient_dialing("+15559999999", "Other") == StoreEvents()
    assert store.call_state.number == "+15551234567"

    # clear_transient_dialing reverts dialing -> idle.
    e2 = store.clear_transient_dialing()
    assert e2 == StoreEvents(call_state_changed=True)
    assert store.call_state == CallState.idle()

    # No-op when already idle or active.
    assert store.clear_transient_dialing() == StoreEvents()
    store.apply_call_state(
        CallState(
            state="active",
            call_id="c-live",
            number="+15551234567",
            display_name="Alice",
            direction="outgoing",
            started_at_ms=100,
            muted=False,
            bt_hfp_active=True,
        )
    )
    assert store.clear_transient_dialing() == StoreEvents()
    assert store.call_state.state == "active"


def test_call_log_pagination_dedup_permission_denied_and_calls_changed():
    from phonelink.state.models import CallLogResponse

    store = PhoneStateStore()
    received: list[StoreEvents] = []
    store.subscribe(received.append)

    e1 = store.apply_call_log(
        CallLogResponse(
            permission_granted=True,
            entries=(
                _call_log_entry("201", timestamp_ms=2000),
                _call_log_entry("200", timestamp_ms=1000),
            ),
            next_cursor="1000:200",
            has_more=True,
        )
    )
    assert e1 == StoreEvents(call_log_changed=True)
    assert store.call_log_permission_granted is True
    assert store.call_log_loaded is True
    assert store.call_log_next_cursor == "1000:200"
    assert store.call_log_has_more is True
    assert [e.entry_id for e in store.call_log_entries] == ["201", "200"]

    # Append page 2 with overlapping entry_id "200" updates in place without duplicating.
    store.apply_call_log(
        CallLogResponse(
            permission_granted=True,
            entries=(
                _call_log_entry("200", display_name="Alice Updated", timestamp_ms=1000),
                _call_log_entry("199", timestamp_ms=500),
            ),
            next_cursor="",
            has_more=False,
        ),
        append=True,
    )
    assert [e.entry_id for e in store.call_log_entries] == ["201", "200", "199"]
    assert store.call_log_entries[1].display_name == "Alice Updated"
    assert store.call_log_has_more is False
    assert store.call_log_next_cursor == ""

    # Snapshot copy must not mutate store.
    snap = store.call_log_entries
    snap.clear()
    assert len(store.call_log_entries) == 3

    # Permission denied clears entries and cursors while keeping loaded=True.
    store.apply_call_log(
        CallLogResponse(
            permission_granted=False,
            entries=(_call_log_entry("999"),),
            next_cursor="999:999",
            has_more=True,
        )
    )
    assert store.call_log_permission_granted is False
    assert store.call_log_loaded is True
    assert store.call_log_entries == []
    assert store.call_log_next_cursor == ""
    assert store.call_log_has_more is False

    # calls_changed emits calls_refresh_needed.
    received.clear()
    e_chg = store.apply_message(_msg("calls_changed", {"reason": "call_log_changed"}))
    assert e_chg == StoreEvents(calls_refresh_needed=True)
    assert received == [e_chg]


def test_bt_hfp_status_preserved_across_disconnect_while_call_log_clears():
    from phonelink.calls import HfpAudioStatus
    from phonelink.state.models import CallLogResponse

    store = PhoneStateStore()
    hfp = HfpAudioStatus(
        bt_connected=True,
        hfp_available=True,
        sco_active=True,
        dtmf_supported=True,
        device_address="FC:D9:08:74:6D:8C",
        device_name="Xiaomi 12",
        gateway_path="/org/pipewire/Telephony/ag1",
        transport_state="active",
        codec=2,
    )
    assert store.set_bt_hfp_status(hfp) == StoreEvents(bt_hfp_changed=True)
    assert store.set_bt_hfp_status(hfp) == StoreEvents()
    store.apply_call_log(
        CallLogResponse(
            permission_granted=True,
            entries=(_call_log_entry("201"),),
            next_cursor="100:201",
            has_more=True,
        )
    )

    ev = store.on_disconnected()
    assert ev.call_log_changed is True
    assert ev.bt_hfp_changed is False
    assert store.bt_hfp_status == hfp
    assert store.call_log_permission_granted is False
    assert store.call_log_loaded is False
    assert store.call_log_entries == []
    assert store.call_log_next_cursor == ""
    assert store.call_log_has_more is False

