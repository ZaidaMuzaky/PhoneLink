"""In-memory desktop state store, LRU PNG icon cache, and subscriber dispatch for Plan 2."""

from __future__ import annotations

import base64
import binascii
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace

from phonelink.calls.bluetooth_hfp import HfpAudioStatus
from phonelink.state.models import (
    MAX_ICON_PNG_BYTES,
    PHOTO_THUMB_MAX_B64_CHARS,
    PHOTO_THUMB_MAX_BYTES,
    AppFilterEntry,
    CallLogEntry,
    CallLogResponse,
    CallState,
    ContactEntry,
    ContactsSearchResponse,
    DeviceStatus,
    LockState,
    MediaMetadata,
    NotificationFilterState,
    NotificationItem,
    PhotoItem,
    PhotosListResponse,
    PhotoThumbnailResponse,
    ScreenConfig,
    SmsMessage,
    SmsMessagesResponse,
    SmsSendResult,
    SmsSimInfo,
    SmsThread,
    SmsThreadsResponse,
    parse_call_state,
    parse_calls_changed,
    parse_device_status,
    parse_lock_state,
    parse_media_metadata,
    parse_notification_apps,
    parse_notification_dismiss,
    parse_notification_filter_update,
    parse_notification_post,
    parse_notification_sync,
    parse_photos_changed,
    parse_quick_toggle_state,
    parse_screen_config,
    parse_screen_stop,
    parse_sms_changed,
)
from phonelink.transfer.manager import TERMINAL_STATES, TransferRecord

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
MAX_ICON_CACHE_ENTRIES = 256
MAX_PHOTO_THUMBS = 240
SMS_RECONCILE_WINDOW_MS = 120_000
_RECONCILABLE_SMS_STATUSES = frozenset({"sending", "sent", "delivered"})


def _normalize_sms_address(address: str) -> str:
    """Normalize an SMS address for synthetic `new:<address>` thread keys."""
    stripped = address.strip()
    if not stripped:
        return ""
    cleaned = "".join(ch for ch in stripped if ch not in " \t-().")
    return cleaned or stripped


def _sms_message_sort_key(msg: SmsMessage, *, is_pending: bool = False) -> tuple[int, int, int, str]:
    """Order messages oldest -> newest with confirmed before pending and numeric ID tie-break."""
    msg_id = msg.msg_id
    numeric_id = -1
    if msg_id.startswith("sms:") or msg_id.startswith("mms:"):
        prefix, raw_digits = msg_id.split(":", 1)
        if raw_digits and raw_digits.isascii() and raw_digits.isdigit():
            norm = raw_digits.lstrip("0") or "0"
            if len(norm) <= 19:
                numeric_id = int(norm) * 2 + (1 if prefix == "mms" else 0)
    elif msg_id and msg_id.isascii() and msg_id.isdigit():
        norm = msg_id.lstrip("0") or "0"
        if len(norm) <= 19:
            numeric_id = int(norm)
    return (msg.timestamp_ms, 1 if is_pending else 0, numeric_id, msg_id)


def _default_device_status() -> DeviceStatus:
    return DeviceStatus(
        battery_pct=-1,
        charging=False,
        wifi_connected=False,
        wifi_ssid="",
        wifi_signal=0,
        dnd_enabled=False,
        ringer_mode="normal",
        dnd_access=False,
    )


def _decode_valid_png(b64_text: str) -> bytes | None:
    """Decode base64 into bounded PNG bytes, returning None for any corrupt or oversized input."""
    if not isinstance(b64_text, str):
        return None
    cleaned = "".join(b64_text.split())
    if not cleaned:
        return None
    # Bound decoded input size generously before allocating base64 decode output.
    if len(cleaned) > MAX_ICON_PNG_BYTES * 2:
        return None
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw or len(raw) > MAX_ICON_PNG_BYTES:
        return None
    if not raw.startswith(PNG_MAGIC):
        return None
    return raw


def _decode_valid_thumbnail(b64_text: str) -> bytes | None:
    """Decode strict base64 into bounded JPEG or PNG thumbnail bytes, else None."""
    if not isinstance(b64_text, str):
        return None
    if not b64_text or len(b64_text) > PHOTO_THUMB_MAX_B64_CHARS:
        return None
    if not b64_text.isascii():
        return None
    try:
        raw = base64.b64decode(b64_text, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw or len(raw) > PHOTO_THUMB_MAX_BYTES:
        return None
    if not (raw.startswith(JPEG_MAGIC) or raw.startswith(PNG_MAGIC)):
        return None
    return raw


@dataclass(frozen=True)
class ClipboardState:
    """Latest synchronized clipboard content held by the desktop app."""

    content_type: str
    text: str
    mime_type: str
    image_bytes: bytes | None
    content_hash: str
    source: str
    applied_to_local: bool


@dataclass(frozen=True)
class IncomingSmsAlert:
    """Alert payload emitted when Android reports an incoming SMS."""

    thread_id: str
    sender: str
    display_name: str
    body_preview: str


@dataclass(frozen=True)
class StoreEvents:
    """Change summary emitted by `PhoneStateStore` after processing an event."""

    popup_notification: NotificationItem | None = None
    withdrawn_keys: tuple[str, ...] = ()
    toggle_error: str | None = None
    notifications_changed: bool = False
    status_changed: bool = False
    lock_changed: bool = False
    media_changed: bool = False
    apps_changed: bool = False
    screen_changed: bool = False
    transfers_changed: bool = False
    clipboard_changed: bool = False
    photos_changed: bool = False
    photo_thumbnail_ready: str | None = None
    photos_refresh_needed: bool = False
    sms_threads_changed: bool = False
    sms_messages_changed: str | None = None
    contacts_changed: bool = False
    sms_refresh_needed: bool = False
    incoming_sms: IncomingSmsAlert | None = None
    call_state_changed: bool = False
    incoming_call_alert: CallState | None = None
    withdraw_call_alert: bool = False
    call_log_changed: bool = False
    calls_refresh_needed: bool = False
    bt_hfp_changed: bool = False


class PhoneStateStore:
    """Authoritative desktop view of phone status, media, notifications, and filter state."""

    def __init__(
        self,
        *,
        max_icon_entries: int = MAX_ICON_CACHE_ENTRIES,
        max_photo_thumbs: int = MAX_PHOTO_THUMBS,
    ) -> None:
        self._max_icon_entries = max(1, int(max_icon_entries))
        self._max_photo_thumbs = max(1, int(max_photo_thumbs))
        self._device_status: DeviceStatus = _default_device_status()
        self._lock_state: LockState = LockState(locked=False, screen_on=True)
        self._media_metadata: MediaMetadata = MediaMetadata.inactive()
        self._notifications: dict[str, NotificationItem] = {}
        self._sorted_notifications: list[NotificationItem] = []
        self._filter_state: NotificationFilterState = NotificationFilterState()
        self._screen_config: ScreenConfig = ScreenConfig.idle()
        self._transfers: OrderedDict[str, TransferRecord] = OrderedDict()
        self._clipboard_state: ClipboardState | None = None
        self._auto_clipboard_sync: bool = True
        self._icon_cache: OrderedDict[str, bytes] = OrderedDict()
        self._photos: list[PhotoItem] = []
        self._photos_permission_granted: bool = False
        self._photos_partial_access: bool = False
        self._photos_next_cursor: str = ""
        self._photos_has_more: bool = False
        self._photos_loaded: bool = False
        self._photo_thumbs: OrderedDict[str, bytes] = OrderedDict()
        self._sms_permission_granted: bool = False
        self._sms_loaded: bool = False
        self._sms_sims: list[SmsSimInfo] = []
        self._sms_threads: list[SmsThread] = []
        self._sms_threads_next_cursor: str = ""
        self._sms_threads_has_more: bool = False
        self._sms_read_timestamps: dict[str, int] = {}
        self._sms_messages: dict[str, list[SmsMessage]] = {}
        self._sms_messages_meta: dict[str, tuple[str, bool]] = {}
        self._pending_sms: OrderedDict[str, SmsMessage] = OrderedDict()
        self._reconciled_sms_ids: dict[str, set[str]] = {}
        self._pending_sms_excluded_ids: dict[str, frozenset[str]] = {}
        self._contacts_permission_granted: bool = False
        self._contacts: list[ContactEntry] = []
        self._call_state: CallState = CallState.idle()
        self._call_log_permission_granted: bool = False
        self._call_log_loaded: bool = False
        self._call_log_entries: list[CallLogEntry] = []
        self._call_log_next_cursor: str = ""
        self._call_log_has_more: bool = False
        self._bt_hfp_status: HfpAudioStatus = HfpAudioStatus()
        self._subscribers: list[Callable[[StoreEvents], None]] = []

    @property
    def device_status(self) -> DeviceStatus:
        """Current phone battery, Wi-Fi, DND, and ringer status."""
        return self._device_status

    @property
    def lock_state(self) -> LockState:
        """Current phone keyguard lock and screen-on state."""
        return self._lock_state

    @property
    def media_metadata(self) -> MediaMetadata:
        """Current Now Playing media session metadata."""
        return self._media_metadata

    @property
    def notifications(self) -> list[NotificationItem]:
        """Active notifications sorted by `post_time` descending, tie-broken by `key`."""
        return list(self._sorted_notifications)

    @property
    def filter_state(self) -> NotificationFilterState:
        """Current per-app notification filter state."""
        return self._filter_state

    @property
    def screen_config(self) -> ScreenConfig:
        """Current screen mirroring state and stream geometry."""
        return self._screen_config

    @property
    def transfers(self) -> list[TransferRecord]:
        """Tracked file transfers ordered most recent first (snapshot copies)."""
        return [replace(record) for record in self._transfers.values()]

    @property
    def clipboard_state(self) -> ClipboardState | None:
        """Latest synchronized clipboard state, or None if no clip has been synced."""
        return self._clipboard_state

    @property
    def auto_clipboard_sync(self) -> bool:
        """Whether automatic clipboard synchronization is enabled."""
        return self._auto_clipboard_sync

    @property
    def photos(self) -> list[PhotoItem]:
        """Snapshot copy of loaded phone photo metadata items."""
        return list(self._photos)

    @property
    def photos_permission_granted(self) -> bool:
        """Whether Android has granted photo library read permission."""
        return self._photos_permission_granted

    @property
    def photos_partial_access(self) -> bool:
        """Whether Android granted partial (selected photos) access only."""
        return self._photos_partial_access

    @property
    def photos_next_cursor(self) -> str:
        """Pagination cursor for the next page of photos, or empty string."""
        return self._photos_next_cursor

    @property
    def photos_has_more(self) -> bool:
        """Whether more photo pages are available from Android."""
        return self._photos_has_more

    @property
    def photos_loaded(self) -> bool:
        """Whether at least one `photos_list_response` has been applied since connect/reset."""
        return self._photos_loaded

    @property
    def sms_permission_granted(self) -> bool:
        """Whether Android has granted SMS read permission."""
        return self._sms_permission_granted

    @property
    def sms_loaded(self) -> bool:
        """Whether at least one `sms_threads_response` has been applied since connect/reset."""
        return self._sms_loaded

    @property
    def sms_sims(self) -> list[SmsSimInfo]:
        """Snapshot copy of active SIM subscription descriptors reported by Android."""
        return list(self._sms_sims)

    @property
    def sms_threads(self) -> list[SmsThread]:
        """Snapshot copy of loaded SMS/MMS thread summary rows."""
        return list(self._sms_threads)

    @property
    def sms_threads_next_cursor(self) -> str:
        """Pagination cursor for the next page of SMS threads, or empty string."""
        return self._sms_threads_next_cursor

    @property
    def sms_threads_has_more(self) -> bool:
        """Whether more SMS thread pages are available from Android."""
        return self._sms_threads_has_more

    @property
    def contacts_permission_granted(self) -> bool:
        """Whether Android has granted contacts read permission."""
        return self._contacts_permission_granted

    @property
    def contacts(self) -> list[ContactEntry]:
        """Snapshot copy of the latest contacts search results."""
        return list(self._contacts)

    @property
    def call_state(self) -> CallState:
        """Current live phone call state."""
        return self._call_state

    @property
    def call_log_permission_granted(self) -> bool:
        """Whether Android has granted call log read permission."""
        return self._call_log_permission_granted

    @property
    def call_log_loaded(self) -> bool:
        """Whether at least one `call_log_response` has been applied since connect/reset."""
        return self._call_log_loaded

    @property
    def call_log_entries(self) -> list[CallLogEntry]:
        """Snapshot copy of loaded recent call log entries."""
        return list(self._call_log_entries)

    @property
    def call_log_next_cursor(self) -> str:
        """Pagination cursor for the next page of call log entries, or empty string."""
        return self._call_log_next_cursor

    @property
    def call_log_has_more(self) -> bool:
        """Whether more call log pages are available from Android."""
        return self._call_log_has_more

    @property
    def bt_hfp_status(self) -> HfpAudioStatus:
        """Current desktop Bluetooth HFP / PipeWire Telephony audio status."""
        return self._bt_hfp_status

    def apply_call_state(self, state: CallState) -> StoreEvents:
        """Update live call state, emitting edge-triggered incoming alert / withdraw flags."""
        prev = self._call_state
        if state == prev:
            return StoreEvents()
        self._call_state = state
        incoming_alert: CallState | None = None
        withdraw_alert = False
        if state.state == "ringing":
            if prev.state != "ringing" or state.call_id != prev.call_id:
                incoming_alert = state
        elif prev.state == "ringing":
            withdraw_alert = True
        events = StoreEvents(
            call_state_changed=True,
            incoming_call_alert=incoming_alert,
            withdraw_call_alert=withdraw_alert,
        )
        self._notify(events)
        return events

    def set_transient_dialing(self, number: str, display_name: str = "") -> StoreEvents:
        """Set an optimistic `dialing` call state if currently idle."""
        if self._call_state.state != "idle":
            return StoreEvents()
        return self.apply_call_state(
            CallState(
                state="dialing",
                call_id="pending-dial",
                number=number,
                display_name=display_name,
                direction="outgoing",
                started_at_ms=0,
                muted=False,
                bt_hfp_active=self._bt_hfp_status.sco_active,
            )
        )

    def clear_transient_dialing(self) -> StoreEvents:
        """Revert a transient `dialing` call state back to `idle`."""
        if self._call_state.state != "dialing":
            return StoreEvents()
        return self.apply_call_state(CallState.idle())

    def apply_call_log(self, resp: CallLogResponse, *, append: bool = False) -> StoreEvents:
        """Apply a `CallLogResponse`, deduplicating by `entry_id` on pagination."""
        if not resp.permission_granted:
            self._call_log_permission_granted = False
            self._call_log_entries = []
            self._call_log_next_cursor = ""
            self._call_log_has_more = False
            self._call_log_loaded = True
        else:
            merged: list[CallLogEntry] = list(self._call_log_entries) if append else []
            index_by_id: dict[str, int] = {entry.entry_id: idx for idx, entry in enumerate(merged)}
            for entry in resp.entries:
                existing_idx = index_by_id.get(entry.entry_id)
                if existing_idx is None:
                    index_by_id[entry.entry_id] = len(merged)
                    merged.append(entry)
                else:
                    merged[existing_idx] = entry
            self._call_log_permission_granted = True
            self._call_log_entries = merged
            self._call_log_next_cursor = resp.next_cursor
            self._call_log_has_more = bool(resp.has_more)
            self._call_log_loaded = True
        events = StoreEvents(call_log_changed=True)
        self._notify(events)
        return events

    def set_bt_hfp_status(self, status: HfpAudioStatus) -> StoreEvents:
        """Update desktop Bluetooth HFP audio routing status and notify if changed."""
        if status == self._bt_hfp_status:
            return StoreEvents()
        self._bt_hfp_status = status
        events = StoreEvents(bt_hfp_changed=True)
        self._notify(events)
        return events

    def _clear_sms_state(self) -> None:
        self._sms_permission_granted = False
        self._sms_sims = []
        self._sms_threads = []
        self._sms_threads_next_cursor = ""
        self._sms_threads_has_more = False
        self._sms_read_timestamps.clear()
        self._sms_messages.clear()
        self._sms_messages_meta.clear()
        self._pending_sms.clear()
        self._reconciled_sms_ids.clear()
        self._pending_sms_excluded_ids.clear()

    def _reconcile_pending_sms(self, thread_id: str) -> None:
        """Drop optimistic outgoing SMS entries matching confirmed messages within ±120s (1-to-1)."""
        confirmed = self._sms_messages.get(thread_id)
        if not confirmed:
            return
        eligible_pending = [
            (req_id, msg)
            for req_id, msg in self._pending_sms.items()
            if msg.thread_id == thread_id and msg.status in _RECONCILABLE_SMS_STATUSES
        ]
        if not eligible_pending:
            return
        consumed = self._reconciled_sms_ids.setdefault(thread_id, set())
        candidates: list[tuple[int, str, str]] = []
        for req_id, pending in eligible_pending:
            excluded = self._pending_sms_excluded_ids.get(req_id, frozenset())
            for msg in confirmed:
                if msg.direction != "outgoing" or msg.body != pending.body:
                    continue
                if msg.msg_id in consumed or msg.msg_id in excluded:
                    continue
                delta = abs(msg.timestamp_ms - pending.timestamp_ms)
                if delta <= SMS_RECONCILE_WINDOW_MS:
                    candidates.append((delta, req_id, msg.msg_id))
        candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        matched_reqs: set[str] = set()
        matched_msg_ids: set[str] = set()
        for _delta, req_id, msg_id in candidates:
            if req_id in matched_reqs or msg_id in matched_msg_ids:
                continue
            matched_reqs.add(req_id)
            matched_msg_ids.add(msg_id)
        for req_id in matched_reqs:
            self._pending_sms.pop(req_id, None)
            self._pending_sms_excluded_ids.pop(req_id, None)
        if matched_msg_ids:
            consumed.update(matched_msg_ids)

    def apply_sms_threads(self, resp: SmsThreadsResponse, *, append: bool = False) -> StoreEvents:
        """Apply an `SmsThreadsResponse`, preserving local unread clears and deduplicating."""
        if not resp.permission_granted:
            self._clear_sms_state()
            self._sms_loaded = True
        else:
            if not append or resp.sims:
                self._sms_sims = list(resp.sims)
            merged: list[SmsThread] = list(self._sms_threads) if append else []
            index_by_id: dict[str, int] = {t.thread_id: idx for idx, t in enumerate(merged)}
            for thread in resp.threads:
                read_ts = self._sms_read_timestamps.get(thread.thread_id)
                if read_ts is not None:
                    if thread.timestamp_ms <= read_ts:
                        if thread.unread_hint:
                            thread = replace(thread, unread_hint=False)
                    else:
                        del self._sms_read_timestamps[thread.thread_id]
                existing_idx = index_by_id.get(thread.thread_id)
                if existing_idx is None:
                    index_by_id[thread.thread_id] = len(merged)
                    merged.append(thread)
                else:
                    merged[existing_idx] = thread
            self._sms_permission_granted = True
            self._sms_threads = merged
            self._sms_threads_next_cursor = resp.next_cursor
            self._sms_threads_has_more = bool(resp.has_more)
            self._sms_loaded = True
        events = StoreEvents(sms_threads_changed=True)
        self._notify(events)
        return events

    def get_sms_messages(self, thread_id: str) -> list[SmsMessage]:
        """Return confirmed + unresolved optimistic outgoing messages ordered oldest -> newest."""
        confirmed = self._sms_messages.get(thread_id, [])
        pending = [msg for msg in self._pending_sms.values() if msg.thread_id == thread_id]
        tagged = [(msg, False) for msg in confirmed] + [(msg, True) for msg in pending]
        tagged.sort(key=lambda pair: _sms_message_sort_key(pair[0], is_pending=pair[1]))
        return [msg for msg, _ in tagged]

    def get_sms_messages_meta(self, thread_id: str) -> tuple[str, bool]:
        """Return `(next_cursor, has_more)` pagination metadata for `thread_id`."""
        return self._sms_messages_meta.get(thread_id, ("", False))

    def apply_sms_messages(self, resp: SmsMessagesResponse, *, append: bool = False) -> StoreEvents:
        """Apply an `SmsMessagesResponse`, deduplicating by `msg_id` and reconciling optimistics."""
        if not resp.permission_granted:
            self._sms_messages.pop(resp.thread_id, None)
            self._sms_messages_meta.pop(resp.thread_id, None)
            self._reconciled_sms_ids.pop(resp.thread_id, None)
            for req_id in [
                rid for rid, msg in self._pending_sms.items() if msg.thread_id == resp.thread_id
            ]:
                del self._pending_sms[req_id]
                self._pending_sms_excluded_ids.pop(req_id, None)
            events = StoreEvents(sms_messages_changed=resp.thread_id)
            self._notify(events)
            return events

        by_id: dict[str, SmsMessage] = {}
        if append:
            for existing in self._sms_messages.get(resp.thread_id, []):
                by_id[existing.msg_id] = existing
        for item in resp.messages:
            by_id[item.msg_id] = item
        merged = sorted(by_id.values(), key=_sms_message_sort_key)
        self._sms_messages[resp.thread_id] = merged
        self._sms_messages_meta[resp.thread_id] = (resp.next_cursor, bool(resp.has_more))
        self._reconcile_pending_sms(resp.thread_id)
        events = StoreEvents(sms_messages_changed=resp.thread_id)
        self._notify(events)
        return events

    def mark_sms_thread_read(self, thread_id: str) -> StoreEvents:
        """Clear the local unread indicator for `thread_id` until a newer `timestamp_ms` arrives."""
        for idx, thread in enumerate(self._sms_threads):
            if thread.thread_id != thread_id:
                continue
            prev_ts = self._sms_read_timestamps.get(thread_id, 0)
            self._sms_read_timestamps[thread_id] = max(prev_ts, thread.timestamp_ms)
            if not thread.unread_hint:
                return StoreEvents()
            self._sms_threads[idx] = replace(thread, unread_hint=False)
            events = StoreEvents(sms_threads_changed=True)
            self._notify(events)
            return events
        return StoreEvents()

    def add_pending_sms(
        self,
        request_id: str,
        thread_id: str,
        address: str,
        body: str,
        sub_id: int,
        timestamp_ms: int,
    ) -> StoreEvents:
        """Insert an optimistic outgoing SMS bubble (`status="sending"`) keyed by `request_id`."""
        target_thread_id = thread_id if thread_id else f"new:{_normalize_sms_address(address)}"
        existing_outgoing = frozenset(
            msg.msg_id
            for msg in self._sms_messages.get(target_thread_id, [])
            if msg.direction == "outgoing"
        )
        self._pending_sms_excluded_ids[request_id] = existing_outgoing
        self._pending_sms[request_id] = SmsMessage(
            msg_id=request_id,
            thread_id=target_thread_id,
            direction="outgoing",
            body=body,
            timestamp_ms=timestamp_ms,
            is_mms=False,
            status="sending",
            sub_id=sub_id,
            error="",
        )
        events = StoreEvents(sms_messages_changed=target_thread_id)
        self._notify(events)
        return events

    def find_pending_sms_thread_id(self, request_id: str) -> str | None:
        """Return the current thread_id of a pending optimistic outgoing SMS, or None."""
        pending = self._pending_sms.get(request_id)
        return pending.thread_id if pending is not None else None

    def apply_sms_send_result(self, result: SmsSendResult) -> StoreEvents:
        """Update an optimistic outgoing SMS status/error and migrate its `thread_id` if resolved."""
        pending = self._pending_sms.get(result.request_id)
        if pending is None:
            return StoreEvents()
        new_status = pending.status
        new_error = pending.error
        if result.status == "delivered":
            new_status = "delivered"
            new_error = ""
        elif result.status == "sent":
            if pending.status != "delivered":
                new_status = "sent"
                new_error = ""
        elif result.status == "failed":
            if pending.status != "delivered":
                new_status = "failed"
                new_error = result.error
        new_thread_id = result.thread_id if result.thread_id else pending.thread_id
        if (
            new_status == pending.status
            and new_error == pending.error
            and new_thread_id == pending.thread_id
        ):
            return StoreEvents()
        old_thread_id = pending.thread_id
        migrated = new_thread_id != old_thread_id
        self._pending_sms[result.request_id] = replace(
            pending,
            thread_id=new_thread_id,
            status=new_status,
            error=new_error,
        )
        if migrated and old_thread_id.startswith("new:"):
            for req_id, msg in list(self._pending_sms.items()):
                if req_id != result.request_id and msg.thread_id == old_thread_id:
                    self._pending_sms[req_id] = replace(msg, thread_id=new_thread_id)
        if migrated and new_status in _RECONCILABLE_SMS_STATUSES:
            self._reconcile_pending_sms(new_thread_id)
        events = StoreEvents(sms_messages_changed=new_thread_id)
        self._notify(events)
        return events

    def apply_contacts_search(self, resp: ContactsSearchResponse) -> StoreEvents:
        """Apply a `ContactsSearchResponse`, clearing results if permission is not granted."""
        if not resp.permission_granted:
            self._contacts_permission_granted = False
            self._contacts = []
        else:
            self._contacts_permission_granted = True
            self._contacts = list(resp.contacts)
        events = StoreEvents(contacts_changed=True)
        self._notify(events)
        return events

    def apply_photos_list(self, resp: PhotosListResponse, *, append: bool = False) -> StoreEvents:
        """Apply a `PhotosListResponse`, deduplicating by `photo_id` on pagination."""
        if not resp.permission_granted:
            self._photos = []
            self._photo_thumbs.clear()
            self._photos_permission_granted = False
            self._photos_partial_access = False
            self._photos_next_cursor = ""
            self._photos_has_more = False
            self._photos_loaded = True
        else:
            merged: list[PhotoItem] = list(self._photos) if append else []
            index_by_id: dict[str, int] = {item.photo_id: idx for idx, item in enumerate(merged)}
            for item in resp.photos:
                existing_idx = index_by_id.get(item.photo_id)
                if existing_idx is None:
                    index_by_id[item.photo_id] = len(merged)
                    merged.append(item)
                else:
                    merged[existing_idx] = item
            self._photos = merged
            self._photos_permission_granted = True
            self._photos_partial_access = bool(resp.partial_access)
            self._photos_next_cursor = resp.next_cursor
            self._photos_has_more = bool(resp.has_more)
            self._photos_loaded = True
        events = StoreEvents(photos_changed=True)
        self._notify(events)
        return events

    def apply_photo_thumbnail(self, resp: PhotoThumbnailResponse) -> StoreEvents:
        """Validate and cache a JPEG/PNG thumbnail in the bounded LRU cache."""
        if resp.error != "" or not resp.photo_id or not resp.photo_id.strip():
            return StoreEvents()
        raw = _decode_valid_thumbnail(resp.data_b64)
        if raw is None:
            return StoreEvents()
        if resp.photo_id in self._photo_thumbs:
            self._photo_thumbs.move_to_end(resp.photo_id)
        self._photo_thumbs[resp.photo_id] = raw
        while len(self._photo_thumbs) > self._max_photo_thumbs:
            self._photo_thumbs.popitem(last=False)
        events = StoreEvents(photo_thumbnail_ready=resp.photo_id)
        self._notify(events)
        return events

    def get_photo_thumbnail(self, photo_id: str) -> bytes | None:
        """Return cached thumbnail bytes for `photo_id` (refreshing LRU recency), or None."""
        thumb = self._photo_thumbs.get(photo_id)
        if thumb is not None:
            self._photo_thumbs.move_to_end(photo_id)
        return thumb

    def reset_photos(self) -> StoreEvents:
        """Clear loaded photos, pagination state, flags, and cached thumbnails."""
        changed = bool(
            self._photos
            or self._photo_thumbs
            or self._photos_permission_granted
            or self._photos_partial_access
            or self._photos_next_cursor
            or self._photos_has_more
            or self._photos_loaded
        )
        self._photos = []
        self._photos_permission_granted = False
        self._photos_partial_access = False
        self._photos_next_cursor = ""
        self._photos_has_more = False
        self._photos_loaded = False
        self._photo_thumbs.clear()
        if not changed:
            return StoreEvents()
        events = StoreEvents(photos_changed=True)
        self._notify(events)
        return events

    def set_clipboard_state(self, state: ClipboardState | None) -> StoreEvents:
        """Update the latest synchronized clipboard state and notify if changed."""
        if self._clipboard_state == state:
            return StoreEvents()
        self._clipboard_state = state
        events = StoreEvents(clipboard_changed=True)
        self._notify(events)
        return events

    def set_auto_clipboard_sync(self, enabled: bool) -> StoreEvents:
        """Toggle automatic clipboard synchronization and notify if changed."""
        value = bool(enabled)
        if self._auto_clipboard_sync == value:
            return StoreEvents()
        self._auto_clipboard_sync = value
        events = StoreEvents(clipboard_changed=True)
        self._notify(events)
        return events

    def upsert_transfer(self, record: TransferRecord) -> StoreEvents:
        """Insert or update a transfer record, keeping newly added transfers first."""
        snapshot = replace(record)
        tid = snapshot.transfer_id
        existing = self._transfers.get(tid)
        if existing is not None and existing == snapshot:
            return StoreEvents()
        self._transfers[tid] = snapshot
        if existing is None:
            self._transfers.move_to_end(tid, last=False)
        events = StoreEvents(transfers_changed=True)
        self._notify(events)
        return events

    def clear_finished_transfers(self) -> StoreEvents:
        """Remove completed, failed, and cancelled transfers while keeping active ones."""
        to_remove = [
            tid for tid, rec in self._transfers.items() if rec.state in TERMINAL_STATES
        ]
        if not to_remove:
            return StoreEvents()
        for tid in to_remove:
            del self._transfers[tid]
        events = StoreEvents(transfers_changed=True)
        self._notify(events)
        return events

    def get_icon_png(self, package_name: str) -> bytes | None:
        """Return cached PNG bytes for `package_name` (refreshing LRU recency), or None."""
        png = self._icon_cache.get(package_name)
        if png is not None:
            self._icon_cache.move_to_end(package_name)
        return png

    def subscribe(self, callback: Callable[[StoreEvents], None]) -> Callable[[], None]:
        """Register a state-change subscriber and return an idempotent unsubscribe handle."""
        self._subscribers.append(callback)

        def _unsubscribe() -> None:
            try:
                self._subscribers.remove(callback)
            except ValueError:
                pass

        return _unsubscribe

    def _notify(self, events: StoreEvents) -> None:
        for callback in list(self._subscribers):
            callback(events)

    def _cache_icon(self, package_name: str, b64_text: str) -> None:
        if not package_name:
            return
        png = _decode_valid_png(b64_text)
        if png is None:
            return
        if package_name in self._icon_cache:
            self._icon_cache.move_to_end(package_name)
        self._icon_cache[package_name] = png
        while len(self._icon_cache) > self._max_icon_entries:
            self._icon_cache.popitem(last=False)

    def _rebuild_sorted_notifications(self) -> None:
        self._sorted_notifications = sorted(
            self._notifications.values(),
            key=lambda item: (-item.post_time, item.key),
        )

    def _update_filter_state(self, default_allow: bool, overrides: dict[str, bool]) -> None:
        sorted_overrides = {pkg: bool(overrides[pkg]) for pkg in sorted(overrides)}
        updated_apps = tuple(
            replace(app, allowed=sorted_overrides.get(app.package_name, default_allow))
            for app in self._filter_state.apps
        )
        self._filter_state = NotificationFilterState(
            default_allow=default_allow,
            apps=updated_apps,
            overrides=sorted_overrides,
        )

    def apply_message(self, message: dict) -> StoreEvents:
        """Apply an inbound Plan 2 control message and notify subscribers if state changed."""
        if not isinstance(message, dict):
            return StoreEvents()

        msg_type = message.get("type")
        payload = message.get("payload")
        events = StoreEvents()

        if msg_type == "device_status":
            self._device_status = parse_device_status(payload)
            events = StoreEvents(status_changed=True)
        elif msg_type == "lock_state":
            self._lock_state = parse_lock_state(payload)
            events = StoreEvents(lock_changed=True)
        elif msg_type == "quick_toggle_state":
            res = parse_quick_toggle_state(payload)
            self._device_status = replace(
                self._device_status,
                dnd_enabled=res.dnd_enabled,
                ringer_mode=res.ringer_mode,
                dnd_access=res.dnd_access,
            )
            toggle_error: str | None = None
            if not res.applied:
                if res.reason == "missing_dnd_access":
                    toggle_error = (
                        "Do Not Disturb Access is required to change this setting. "
                        "Grant Do Not Disturb Access in PhoneLink Android setup/settings."
                    )
                elif res.reason == "unsupported":
                    toggle_error = f"Phone reported the {res.target} toggle is unsupported."
                else:
                    toggle_error = f"Phone could not apply the {res.target} toggle ({res.reason})."
            events = StoreEvents(status_changed=True, toggle_error=toggle_error)
        elif msg_type == "media_metadata":
            self._media_metadata = parse_media_metadata(payload)
            events = StoreEvents(media_changed=True)
        elif msg_type == "notification_sync":
            items = parse_notification_sync(payload)
            prev_keys = [n.key for n in self._sorted_notifications]
            new_map: dict[str, NotificationItem] = {}
            for item in items:
                self._cache_icon(item.package_name, item.icon_png_b64)
                new_map[item.key] = item
            withdrawn = tuple(k for k in prev_keys if k not in new_map)
            self._notifications = new_map
            self._rebuild_sorted_notifications()
            events = StoreEvents(
                popup_notification=None,
                withdrawn_keys=withdrawn,
                notifications_changed=True,
            )
        elif msg_type == "notification_post":
            item = parse_notification_post(payload)
            self._cache_icon(item.package_name, item.icon_png_b64)
            existing = self._notifications.get(item.key)
            if existing is not None and (
                existing.title,
                existing.body,
                existing.post_time,
            ) == (item.title, item.body, item.post_time):
                return StoreEvents()
            self._notifications[item.key] = item
            self._rebuild_sorted_notifications()
            events = StoreEvents(
                popup_notification=item,
                notifications_changed=True,
            )
        elif msg_type == "notification_dismiss":
            key, _source = parse_notification_dismiss(payload)
            if key not in self._notifications:
                return StoreEvents()
            del self._notifications[key]
            self._rebuild_sorted_notifications()
            events = StoreEvents(
                withdrawn_keys=(key,),
                notifications_changed=True,
            )
        elif msg_type == "notification_apps":
            filter_state = parse_notification_apps(payload)
            for app in filter_state.apps:
                self._cache_icon(app.package_name, app.icon_png_b64)
            self._filter_state = filter_state
            events = StoreEvents(apps_changed=True)
        elif msg_type == "notification_filter_update":
            default_allow, overrides = parse_notification_filter_update(payload)
            self._update_filter_state(default_allow, overrides)
            events = StoreEvents(apps_changed=True)
        elif msg_type == "screen_config":
            self._screen_config = parse_screen_config(payload)
            events = StoreEvents(screen_changed=True)
        elif msg_type == "screen_stop":
            stop = parse_screen_stop(payload)
            self._screen_config = replace(
                self._screen_config,
                active=False,
                width=0,
                height=0,
                rotation=0,
                state="stopped",
                reason=stop.reason,
            )
            events = StoreEvents(screen_changed=True)
        elif msg_type == "photos_changed":
            parse_photos_changed(payload)
            events = StoreEvents(photos_refresh_needed=True)
        elif msg_type == "sms_changed":
            notice = parse_sms_changed(payload)
            alert = (
                IncomingSmsAlert(
                    thread_id=notice.thread_id,
                    sender=notice.sender,
                    display_name=notice.display_name,
                    body_preview=notice.body_preview,
                )
                if notice.reason == "sms_received"
                else None
            )
            events = StoreEvents(sms_refresh_needed=True, incoming_sms=alert)
        elif msg_type == "call_state":
            return self.apply_call_state(parse_call_state(payload))
        elif msg_type == "calls_changed":
            parse_calls_changed(payload)
            events = StoreEvents(calls_refresh_needed=True)
        else:
            return StoreEvents()

        if events != StoreEvents():
            self._notify(events)
        return events

    def dismiss_local(self, key: str) -> bool:
        """Remove `key` from active notifications locally, returning whether it existed."""
        if key not in self._notifications:
            return False
        del self._notifications[key]
        self._rebuild_sorted_notifications()
        return True

    def clear_all_local(self) -> list[str]:
        """Remove all clearable notifications locally and return the removed keys."""
        removed = [item.key for item in self._sorted_notifications if item.clearable]
        if not removed:
            return []
        for key in removed:
            self._notifications.pop(key, None)
        self._rebuild_sorted_notifications()
        return removed

    def set_filter_local(self, default_allow: bool, overrides: dict[str, bool]) -> None:
        """Apply a local per-app filter update immediately."""
        self._update_filter_state(default_allow, overrides)

    def set_screen_state_local(self, state: str, reason: str = "") -> ScreenConfig:
        """Update local screen mirroring state while preserving `accessibility_enabled`."""
        self._screen_config = replace(
            self._screen_config,
            active=False,
            width=0,
            height=0,
            rotation=0,
            state=state,
            reason=reason,
        )
        return self._screen_config

    def on_disconnected(self) -> StoreEvents:
        """Clear transient notifications and reset phone status, lock, media, screen, and photos."""
        cleared_keys = tuple(item.key for item in self._sorted_notifications)
        self._notifications.clear()
        self._sorted_notifications = []
        self._media_metadata = MediaMetadata.inactive()
        self._device_status = _default_device_status()
        self._lock_state = LockState(locked=False, screen_on=True)
        self._screen_config = ScreenConfig.idle()
        had_photos = bool(
            self._photos
            or self._photo_thumbs
            or self._photos_permission_granted
            or self._photos_partial_access
            or self._photos_next_cursor
            or self._photos_has_more
            or self._photos_loaded
        )
        self._photos = []
        self._photos_permission_granted = False
        self._photos_partial_access = False
        self._photos_next_cursor = ""
        self._photos_has_more = False
        self._photos_loaded = False
        self._photo_thumbs.clear()
        had_sms = bool(
            self._sms_permission_granted
            or self._sms_loaded
            or self._sms_sims
            or self._sms_threads
            or self._sms_threads_next_cursor
            or self._sms_threads_has_more
            or self._sms_read_timestamps
            or self._sms_messages
            or self._sms_messages_meta
            or self._pending_sms
        )
        self._clear_sms_state()
        self._sms_loaded = False
        had_contacts = bool(self._contacts_permission_granted or self._contacts)
        self._contacts_permission_granted = False
        self._contacts = []
        was_ringing = self._call_state.state == "ringing"
        had_call_state = self._call_state != CallState.idle()
        self._call_state = CallState.idle()
        had_call_log = bool(
            self._call_log_permission_granted
            or self._call_log_loaded
            or self._call_log_entries
            or self._call_log_next_cursor
            or self._call_log_has_more
        )
        self._call_log_permission_granted = False
        self._call_log_loaded = False
        self._call_log_entries = []
        self._call_log_next_cursor = ""
        self._call_log_has_more = False
        events = StoreEvents(
            withdrawn_keys=cleared_keys,
            notifications_changed=bool(cleared_keys),
            status_changed=True,
            lock_changed=True,
            media_changed=True,
            screen_changed=True,
            photos_changed=had_photos,
            sms_threads_changed=had_sms,
            contacts_changed=had_contacts,
            call_state_changed=had_call_state,
            withdraw_call_alert=was_ringing,
            call_log_changed=had_call_log,
        )
        self._notify(events)
        return events
