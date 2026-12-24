# Phase 3, Plan 1: SMS Messages & Contacts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Wi-Fi SMS thread browsing, read-only MMS/group-MMS placeholders, Contacts lookup & search, live incoming SMS notifications (with selective dedup that preserves RCS/rich MMS), and outgoing SMS sending with adaptive dual-SIM support between Fedora Workstation 45 and Xiaomi 12 HyperOS 3.

**Architecture:** Extends the canonical PhoneLink v1 wire protocol (`docs/protocol.md` §3g) with 9 control messages (`sms_threads_request`, `sms_threads_response`, `sms_messages_request`, `sms_messages_response`, `sms_send_request`, `sms_send_result`, `contacts_search_request`, `contacts_search_response`, `sms_changed`), expanding `shared/test-vectors/control_frames.json` from `40` to `49` vectors and adding the `"sms"` capability on both platforms. Android stays a non-default companion app (`Telephony.Sms` + metadata-only `Telephony.Mms` + `ContactsContract` + `SubscriptionManager` + `SmsManager`), pairs a `10s` selective `SmsNotificationDeduper` with `PhoneLinkNotificationListener` to suppress only duplicate SMS banners without blacking out RCS/rich MMS, and reports `SENT` / optional `DELIVERED` results. Desktop adds SMS/Contacts/optimistic-send state in `PhoneStateStore`, a master-detail GTK4 `MessagesView` tab (`Screen | Photos | Messages | Files | Device`), and `GnomeNotificationBridge.send_sms()` raising `MainWindow` directly on the thread composer.

**Tech Stack:**
- **Desktop (Fedora Workstation 45):** Pure Fedora 45 system RPMs only (`python3-gobject` GTK4 / Libadwaita / `Gio.Notification`, `python3-pytest`, `python3-pytest-asyncio`). Zero `pip`/virtualenv, zero Pillow, zero Chromium/WebKit.
- **Android (Xiaomi 12 / HyperOS 3):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `Telephony.Sms` / `Telephony.Mms`, `ContactsContract`, `SubscriptionManager`, `SmsManager`, `ContentObserver`, `kotlinx.serialization`, JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-25-phase3-design.md`

---

## Global Constraints

- **Prerequisites:** Phase 1 and Phase 2 (`v0.2.0` on `main`, `control_frames.json` = `40` vectors, `hello.capabilities` includes `"notifications"`, `"device_status"`, `"quick_toggles"`, `"media"`, `"screen"`, `"files"`, `"clipboard"`, `"photos"`).
- **Non-Default SMS App Boundary:** Do **not** request `ROLE_SMS`; never attempt to toggle Android system `read` flags or delete system SMS/MMS threads.
- **Selective SMS Notification Dedup:** Never blanket-suppress `Telephony.Sms.getDefaultSmsPackage(context)`. Suppress only default-SMS-package notifications matching a recent `SMS_RECEIVED` event (`~10s` window) so RCS and rich MMS notifications continue forwarding normally.
- **Zero Cost (\$0) & Pure Dependencies:** Zero `pip`/virtualenv, zero `ofono`, zero Pillow, zero `wl-clipboard`, zero Chromium/WebKit, zero BouncyCastle, zero runtime ADB.
- **Android & HyperOS 3 Rules:** Reuse `connectedDevice` foreground service (`ConnectionForegroundService`; never `dataSync`). Dynamic `BroadcastReceiver`s register with `ContextCompat.RECEIVER_NOT_EXPORTED` where applicable (`SENT`/`DELIVERED`). Pure JVM-tested helpers use `java.util.Base64` / stdlib only (no `android.*` static stubs). Keep `OnboardingStatus.missingSteps()` unchanged so existing `PermissionCheckerTest` assertions stay green.
- **GNOME Wayland Safety:** Keep `use_markup=False` on all dynamic contact names, phone numbers, snippets, and SMS bodies; `GLib.idle_add` wrappers returning `False`; lazy `__getattr__` in `desktop/phonelink/ui/__init__.py`; and never block the GTK4 main loop on network or disk I/O.
- **Host Fedora 45 GTK4 Test Safety:** In ANY unit test calling `PhoneLinkApp.do_startup()`, stub `app_mod.Adw` (`do_startup`/`do_shutdown`) and `app.hold` so real host GTK4 does not segfault on an unregistered `Adw.Application`.

## Review Focus

1. **Selective SMS dedup without blacking out RCS/rich MMS:** A default-SMS-app notification matching a recent `SMS_RECEIVED` (normalized sender digits + body within `10_000 ms`) is suppressed, while an unmatched RCS or rich MMS notification from the exact same package still forwards normally (pinned in Tasks 4 and 5).
2. **Group MMS read-only safety:** Threads with multiple recipients in `Mms.Addr` serialize `is_group = true` with comma-joined participant names; `MessagesView` disables the reply composer and displays `"Group MMS is read-only — reply on phone"` so replying never silently forks a 1:1 SMS (pinned in Tasks 1, 3, and 4).
3. **Optimistic outgoing SMS reconciliation & non-blocking delivery reports:** `sms_send_result` emits `"sent"` immediately on `SENT` (optional follow-up `"delivered"`, never blocking) and explicit error reasons on HyperOS/carrier denial (`permission_denied`, `invalid_address`, `no_service`, `radio_off`, `send_error`); Desktop displays an optimistic bubble keyed by `request_id` and deduplicates it against subsequent `sms_messages_response` refreshes without losing it if HyperOS omits it from `Telephony.Sms` (pinned in Tasks 2, 3, 4, and 5).
4. **Adaptive dual-SIM & multipart SMS:** Wire `sub_id` defaults to `-1` (default SIM); `MessagesView` hides the SIM selector when `len(sims) <= 1` and reveals it when `len(sims) >= 2`. Long messages split via `SmsManager.divideMessage` + `sendMultipartTextMessage` aggregate per-part `SENT`/`DELIVERED` callbacks cleanly (pinned in Tasks 1, 3, and 4).
5. **Equal-timestamp keyset pagination & `use_markup=False` safety:** Keyset cursor `"<timestamp_ms>:<id>"` (`re.ASCII` / `[0-9]` strictly non-negative digits, rejecting negative/whitespace/overflow/extra colons) handles burst messages sharing the same millisecond without skipping or duplicating rows, and dynamic contact names/bodies containing `&`/`<` render safely with `use_markup=False` (pinned in Tasks 1, 2, 3, and 4).

---

## File Structure

```text
PhoneLink/
├── docs/
│   ├── protocol.md                                           # Modify: add §3g, update §7 & §8
│   └── superpowers/plans/
│       └── 2026-12-25-phase3-plan1-sms-contacts.md           # This plan
├── shared/test-vectors/
│   └── control_frames.json                                   # Modify: 40 -> 49 valid vectors (+9 SMS/contacts)
├── desktop/
│   ├── phonelink/
│   │   ├── app.py                                            # Modify: wire SMS/contacts, actions, dedup/debounce
│   │   ├── net/server.py                                     # Modify: add "sms" to DEFAULT_CAPABILITIES
│   │   ├── state/
│   │   │   ├── models.py                                     # Modify: Phase 3 Plan 1 models/parsers/builders
│   │   │   └── store.py                                      # Modify: SMS threads/msgs/contacts/unread/optimistic
│   │   ├── desktop_integration/
│   │   │   └── notifications.py                              # Modify: send_sms() / withdraw_sms()
│   │   └── ui/
│   │       ├── __init__.py                                   # Modify: lazy export MessagesView
│   │       ├── messages_view.py                              # Create: master-detail GTK4 MessagesView
│   │       └── main_window.py                                # Modify: add Messages tab & responsive switcher
│   └── tests/
│       ├── test_vectors.py                                   # Modify: 49 vectors + 9 SMS/contacts types
│       ├── test_phase3_plan1_protocol.py                     # Create
│       ├── test_state_store.py                               # Modify: SMS/contacts/optimistic/unread tests
│       ├── test_desktop_integration.py                       # Modify: send_sms() / withdraw_sms() tests
│       ├── test_ui_widgets.py                                # Modify: MessagesView & 5-tab MainWindow tests
│       ├── test_app_plan2.py                                 # Modify: "sms" capability + FakeMainWindow
│       ├── test_app_plan3.py                                 # Modify: _FakeMainWindow photo/sms stubs
│       ├── test_app_phase2_plan1.py                          # Modify: _FakeMainWindow stubs
│       ├── test_app_phase2_plan2.py                          # Modify: _FakeMainWindow stubs
│       ├── test_app_phase2_plan3.py                          # Modify: _FakeMainWindow stubs
│       └── test_app_phase3_plan1.py                          # Create: app wiring tests (stub Adw + hold)
└── android/app/src/
    ├── main/
    │   ├── AndroidManifest.xml                               # Modify: READ_SMS, RECEIVE_SMS, SEND_SMS, READ_CONTACTS
    │   └── java/dev/phonelink/companion/
    │       ├── MainActivity.kt                               # Modify: SMS/Contacts launchers + onResume sync
    │       ├── protocol/
    │       │   ├── Messages.kt                               # Modify: 9 MessageTypes + "sms" capability
    │       │   └── Phase3Plan1Messages.kt                    # Create
    │       ├── sms/
    │       │   ├── SmsCursor.kt                              # Create: pure ASCII keyset cursor parser/formatter
    │       │   ├── SmsNotificationDeduper.kt                 # Create: pure 10s selective SMS dedup cache
    │       │   ├── SmsRepository.kt                          # Create: SMS/MMS/Contacts/SIM queries + observer
    │       │   └── SmsSender.kt                              # Create: multipart SmsManager + SENT/DELIVERED
    │       ├── notifications/
    │       │   └── PhoneLinkNotificationListener.kt          # Modify: consult SmsNotificationDeduper
    │       ├── ui/
    │       │   ├── PermissionChecker.kt                      # Modify: SMS/Contacts state & transition helper
    │       │   └── OnboardingScreen.kt                       # Modify: live SMS & Contacts cards + MIUI hint
    │       └── service/ConnectionForegroundService.kt        # Modify: wire SmsRepository/SmsSender/SmsReceiver
    └── test/java/dev/phonelink/companion/
        ├── FrameCodecTest.kt                                 # Modify: 49 control vectors
        ├── Plan2MessagesTest.kt                              # Modify: include "sms" in hello capabilities
        ├── Phase3Plan1MessagesTest.kt                        # Create
        ├── SmsNotificationDeduperTest.kt                     # Create
        ├── SmsRepositoryTest.kt                              # Create
        └── PermissionCheckerTest.kt                          # Modify: SMS/Contacts transition helper tests
```

---

## Tasks

### Task 1: Wire Protocol v1 §3g (9 SMS/Contacts Messages), Shared Vectors & Typed Models

**Files:**
- Modify: `docs/protocol.md`
- Modify: `shared/test-vectors/control_frames.json`
- Modify: `desktop/phonelink/state/models.py`
- Modify: `desktop/phonelink/net/server.py`
- Modify: `desktop/tests/test_vectors.py`
- Modify: `desktop/tests/test_app_plan2.py` (capabilities assertion)
- Create: `desktop/tests/test_phase3_plan1_protocol.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Phase3Plan1Messages.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/Plan2MessagesTest.kt` (capabilities assertion)
- Create: `android/app/src/test/java/dev/phonelink/companion/Phase3Plan1MessagesTest.kt`

**Interfaces:**
- Produces:
  - Protocol §3g status `Active (Phase 3, Plan 1)` and exact canonical key orders:
    1. `sms_threads_request`: `limit, cursor` (`limit: 1..100`, `cursor: "" | "<timestamp_ms>:<thread_id>"`)
    2. `sms_threads_response`: `permission_granted, sims, threads, next_cursor, has_more`
       - `sims` item (`<= 8`): `sub_id, display_name, slot_index, is_default` (`sub_id >= -1`, `slot_index >= -1`)
       - `threads` item (`<= 100`): `thread_id, address, display_name, snippet, timestamp_ms, is_mms, is_group, unread_hint, sub_id`
    3. `sms_messages_request`: `thread_id, limit, cursor` (`thread_id` non-blank, `limit: 1..100`, `cursor: "" | "<timestamp_ms>:<msg_id>"`)
    4. `sms_messages_response`: `permission_granted, thread_id, messages, next_cursor, has_more`
       - `messages` item (`<= 100`): `msg_id, thread_id, direction, body, timestamp_ms, is_mms, status, sub_id` (`direction`: `"incoming" | "outgoing"`; `status`: `"received" | "sending" | "sent" | "delivered" | "failed"`; MMS placeholder body constant: `"[MMS attachment — view on phone]"`)
    5. `sms_send_request`: `request_id, address, body, sub_id` (`request_id`: `^[A-Za-z0-9_-]{1,128}$`, `address` non-blank, `body`: non-empty & `<= 2_000` chars, `sub_id >= -1`, default `-1`)
    6. `sms_send_result`: `request_id, status, error, msg_id, thread_id` (`status`: `"sent" | "delivered" | "failed"`; `error`: `"" | "permission_denied" | "invalid_address" | "no_service" | "radio_off" | "send_error"`; `error` non-empty when `status == "failed"`, `""` otherwise)
    7. `contacts_search_request`: `query, limit` (`query <= 128` chars, `limit: 1..50`)
    8. `contacts_search_response`: `permission_granted, contacts` (`<= 50` items: `contact_id, display_name, phone_number, phone_label`)
    9. `sms_changed`: `reason, thread_id, sender, display_name, body_preview` (`reason`: `"sms_received" | "sms_store_changed" | "permission_changed"`; `body_preview <= 512` chars)
  - `"sms"` appended to `DEFAULT_CAPABILITIES` in `server.py` and `makeHello` in `Messages.kt`.
  - Shared constants, ASCII-only cursor validator (`is_valid_sms_cursor` / `isValidSmsCursor` matching `^[0-9]+:[0-9]+$`, `\Z` / `\z`, non-negative longs), dataclasses, parsers, and builders in `models.py` (`PHASE3_PLAN1_MESSAGE_TYPES`) and `Phase3Plan1Messages.kt`.

- [ ] **Step 1: Update `docs/protocol.md` (§3g, §7, §8) and append 9 canonical vectors to `shared/test-vectors/control_frames.json` (`40` → `49`).** Include non-ASCII UTF-8 text (e.g., `"晚餐 7 点见 🍜"`), a group MMS thread (`is_group: true`, `is_mms: true`), and exact `frame_hex`.
- [ ] **Step 2: Write failing tests** in `test_vectors.py`, `test_phase3_plan1_protocol.py`, `FrameCodecTest.kt`, and `Phase3Plan1MessagesTest.kt` verifying exact byte parity across all 49 vectors, `limit` bounds, `<= 100` thread/message caps, `<= 50` contacts cap, `body <= 2_000` chars, `request_id` pattern, `status`/`error` pairing, `is_group` field, and ASCII-only cursor rejection (`"-1:2"`, `"1:2\n"`, `"١:٢"`). Update hardcoded capability lists in `test_app_plan2.py` and `Plan2MessagesTest.kt` to include `"sms"`.
- [ ] **Step 3: Run tests to verify failure** (`pytest` / pure-stdlib runner and `./gradlew testDebugUnitTest`).
- [ ] **Step 4: Implement** models, parsers, builders, `MessageTypes`, and `"sms"` capability on both platforms.
- [ ] **Step 5: Verify pass**, then commit: `feat(protocol): add Phase 3 Plan 1 SMS and contacts messages and test vectors`.

---

### Task 2: Desktop `PhoneStateStore` SMS, Contacts, Unread & Optimistic Send State

**Files:**
- Modify: `desktop/phonelink/state/store.py`
- Modify: `desktop/tests/test_state_store.py`

**Interfaces:**
- Consumes: Task 1 `models.py` (`SmsSimInfo`, `SmsThread`, `SmsThreadsResponse`, `SmsMessage`, `SmsMessagesResponse`, `SmsSendResult`, `ContactEntry`, `ContactsSearchResponse`, `SmsChangedNotice`, `parse_sms_changed`).
- Produces:
  - `IncomingSmsAlert` dataclass (`thread_id`, `sender`, `display_name`, `body_preview`).
  - `StoreEvents` additions: `sms_threads_changed: bool = False`, `sms_messages_changed: str | None = None`, `contacts_changed: bool = False`, `sms_refresh_needed: bool = False`, `incoming_sms: IncomingSmsAlert | None = None`.
  - `PhoneStateStore` properties: `sms_permission_granted`, `sms_loaded`, `sms_sims`, `sms_threads`, `sms_threads_next_cursor`, `sms_threads_has_more`, `contacts_permission_granted`, `contacts`.
  - `PhoneStateStore` methods:
    - `apply_sms_threads(resp: SmsThreadsResponse, *, append: bool = False) -> StoreEvents` (preserves locally cleared unread state on refresh unless a newer `timestamp_ms` arrives; deduplicates by `thread_id`; clears threads/messages/SIMs if `not permission_granted`).
    - `get_sms_messages(thread_id: str) -> list[SmsMessage]` (merges confirmed messages ordered oldest→newest plus any unresolved optimistic outgoing messages keyed by `request_id`).
    - `get_sms_messages_meta(thread_id: str) -> tuple[str, bool]` (`next_cursor, has_more`).
    - `apply_sms_messages(resp: SmsMessagesResponse, *, append: bool = False) -> StoreEvents` (deduplicates by `msg_id`, reconciles/drops optimistic `sending`/`sent`/`delivered` entries matching an outgoing message in the same thread with the same `body` and `timestamp_ms` within `±120_000 ms`, while keeping unpersisted optimistic entries intact).
    - `mark_sms_thread_read(thread_id: str) -> StoreEvents` (clears local unread flag and emits `sms_threads_changed=True`).
    - `add_pending_sms(request_id: str, thread_id: str, address: str, body: str, sub_id: int, timestamp_ms: int) -> StoreEvents` (adds optimistic outgoing `status="sending"` message keyed by `request_id`).
    - `apply_sms_send_result(result: SmsSendResult) -> StoreEvents` (updates matching optimistic message `status`/`error` — never downgrades `"delivered"` back to `"sent"` — and associates `thread_id` if resolved).
    - `apply_contacts_search(resp: ContactsSearchResponse) -> StoreEvents`.
    - `apply_message(message)` handles `"sms_changed"`: emits `sms_refresh_needed=True` and, when `reason == "sms_received"`, populates `incoming_sms=IncomingSmsAlert(...)`.
    - `on_disconnected()` clears transient SMS/contacts/unread/optimistic state and emits `sms_threads_changed=had_sms`.

- [ ] **Step 1: Write failing tests** in `test_state_store.py` covering: pagination dedup for threads and messages, local unread clear + re-mark on newer `timestamp_ms`, `permission_granted=False` clearing, optimistic send `"sending"` → `"sent"` → `"delivered"` (and ignoring out-of-order `"sent"` after `"delivered"`), reconciliation dropping matched optimistic bubble while keeping unpersisted OEM-omitted bubble, `"failed"` error retention, `sms_changed(reason="sms_received")` emitting `incoming_sms` + `sms_refresh_needed`, and `on_disconnected()` reset.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** SMS/contacts state methods in `desktop/phonelink/state/store.py`.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add SMS, contacts, and optimistic send state to PhoneStateStore`.

---

### Task 3: Desktop GTK4 `MessagesView`, `GnomeNotificationBridge` SMS Alerts & `MainWindow` Tab

**Files:**
- Create: `desktop/phonelink/ui/messages_view.py`
- Modify: `desktop/phonelink/ui/__init__.py`
- Modify: `desktop/phonelink/desktop_integration/notifications.py`
- Modify: `desktop/phonelink/ui/main_window.py`
- Modify: `desktop/tests/test_ui_widgets.py`
- Modify: `desktop/tests/test_desktop_integration.py`

**Interfaces:**
- Consumes: Task 1 `models.py` (`SmsSimInfo`, `SmsThread`, `SmsMessage`, `ContactEntry`, `MMS_PLACEHOLDER_TEXT`), Task 2 `IncomingSmsAlert`.
- Produces:
  - `GnomeNotificationBridge.send_sms(alert: IncomingSmsAlert) -> str` and `withdraw_sms(thread_id: str) -> None`: deterministic ID `phonelink-sms-<sha256[:16]>`, default action + `"Reply"` button both targeting `app.focus-sms-thread` with `GLib.Variant.new_string(alert.thread_id)` (no inline banner entry — raises `MainWindow` on that thread's composer).
  - `MessagesView(Gtk.Box)` (all dynamic text widgets strictly `use_markup=False`):
    - Optional callbacks: `on_refresh`, `on_load_more_threads`, `on_select_thread(thread_id: str)`, `on_load_more_messages(thread_id: str)`, `on_send_sms(address: str, body: str, sub_id: int)`, `on_search_contacts(query: str)`.
    - `Gtk.Stack` states: `"disconnected"` (`Adw.StatusPage`), `"permission"` (`Adw.StatusPage` referencing HyperOS 3 Restricted Settings + `"Send SMS"` permission), `"empty"` (`Adw.StatusPage`), `"messages"` (master-detail `Gtk.Paned` / split box: left pane **New Message** button + contact search `Gtk.SearchEntry` + contacts popover/results + thread `Gtk.ListBox` with unread dot, MMS indicator, timestamp, plain-text snippet, and **Load More**; right pane header showing contact/number, scrollable message bubbles with `sending`/`sent`/`delivered`/`failed` indicators and MMS placeholder styling, composer `Gtk.Entry`/`Gtk.TextView`, adaptive `Gtk.DropDown` SIM selector hidden iff `len(sims) <= 1`, and **Send** button).
    - **Group MMS lock:** When the selected thread has `is_group=True`, disable composer & **Send** button and reveal inline label `"Group MMS is read-only — reply on phone"`.
    - Methods: `set_connection_status(connected, device_label=None)`, `set_threads(threads, *, sims, permission_granted, has_more)`, `set_messages(thread_id, messages, *, has_more)`, `set_contacts(contacts, *, permission_granted)`, `select_and_focus_thread(thread_id: str)`, `start_new_message(address: str, display_name: str = "")`, `active_thread_id` property.
  - `ui/__init__.py`: lazy `__getattr__` export for `MessagesView` (zero eager `gi` import).
  - `MainWindow`: inserts `"messages"` (`"Messages"`, icon `mail-unread-symbolic`) between `"photos"` and `"files"` (`["screen", "photos", "messages", "files", "device"]`); switches `Adw.ViewSwitcher` policy cleanly (`Adw.ViewSwitcherPolicy.NARROW` or compact width check so 5 tabs fit `980px` comfortably without clipping); exposes `set_sms_threads(...)`, `set_sms_messages(...)`, `set_contacts(...)`, `select_and_focus_sms_thread(thread_id)`, `active_sms_thread_id` property, and forwards `set_connection_status`.

- [ ] **Step 1: Write failing tests** in `test_desktop_integration.py` (`send_sms` action target/ID, `withdraw_sms`, empty sender/body fallback) and `test_ui_widgets.py` (update tab order to `["screen", "photos", "messages", "files", "device"]`; cover disconnected/permission/empty/messages states, `use_markup=False` for `"Alice & <Bob>"` snippets & bodies, adaptive SIM dropdown hidden with 0/1 SIM and visible with 2 SIMs, `is_group=True` disabling composer with exact read-only text, `Load More` visibility, and `on_send_sms` callback carrying selected `sub_id`).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `notifications.py`, `messages_view.py`, `ui/__init__.py`, and `main_window.py`.
- [ ] **Step 4: Run tests to verify pass** (plus `python3 -c "import phonelink.ui; assert 'gi' not in __import__('sys').modules"`), then commit: `feat(desktop): add MessagesView, SMS notifications, and MainWindow tab`.

---

### Task 4: Android `SmsCursor`, `SmsNotificationDeduper`, `SmsRepository`, `SmsSender`, Permissions & Onboarding

**Files:**
- Modify: `android/app/src/main/AndroidManifest.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/sms/SmsCursor.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/sms/SmsNotificationDeduper.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/sms/SmsRepository.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/sms/SmsSender.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/PermissionChecker.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/OnboardingScreen.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/SmsNotificationDeduperTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/SmsRepositoryTest.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/PermissionCheckerTest.kt`

**Interfaces:**
- Consumes: Task 1 `Phase3Plan1Messages.kt`.
- Produces:
  - `AndroidManifest.xml`: declares `READ_SMS`, `RECEIVE_SMS`, `SEND_SMS`, `READ_CONTACTS` (plus `<uses-feature android:name="android.hardware.telephony" android:required="false" />`).
  - `SmsCursor`: `format(timestampMs: Long, id: Long): String`, `parse(raw: String): ParsedSmsCursor?` (ASCII `^[0-9]+:[0-9]+\z`, non-negative longs).
  - `SmsNotificationDeduper(windowMs: Long = 10_000L, clock: () -> Long = System::currentTimeMillis)`:
    - `recordIncomingSms(sender: String, body: String)` (normalizes sender to trailing digits for matching).
    - `shouldSuppressNotification(packageName: String, defaultSmsPackage: String?, title: String, body: String): Boolean` (returns `false` unless `packageName == defaultSmsPackage` AND an unexpired recorded SMS matches body/sender; consumes match once; **never** blanket-suppresses RCS or unmatched MMS notifications).
    - `clear()`.
  - `SmsRepository(context, permissionChecker)`:
    - `listActiveSims(): List<SmsSimInfoPayload>` (`SubscriptionManager.activeSubscriptionInfoList`, marks default SMS subscription).
    - `listThreads(limit: Int, cursor: String): SmsThreadsResponsePayload` (merges latest SMS from `Telephony.Sms` + metadata-only MMS from `Telephony.Mms` per `thread_id`, resolves `Mms.Addr` recipients to set `isGroup = recipients.size > 1` with comma-joined names, resolves `displayName` via `ContactsContract.PhoneLookup`, uses `MMS_PLACEHOLDER_TEXT` for MMS, strict keyset pagination `(dateMs < ?) OR (dateMs = ? AND id < ?)`).
    - `listMessages(threadId: String, limit: Int, cursor: String): SmsMessagesResponsePayload` (merges `Telephony.Sms` + metadata-only `Telephony.Mms` with `MMS_PLACEHOLDER_TEXT`, keyset paginated newest→oldest then returned oldest→newest).
    - `searchContacts(query: String, limit: Int): ContactsSearchResponsePayload` (`ContactsContract.CommonDataKinds.Phone.CONTENT_URI`, case-insensitive filter, deduplicated by `(contactId, normalizedNumber)`).
    - `lookupDisplayName(address: String): String`.
    - `startObserving(onChanged: (reason: String, threadId: String) -> Unit)` / `stopObserving()` (`750 ms` debounced `ContentObserver` on `Telephony.MmsSms.CONTENT_URI` with identity guard in runnable).
  - `SmsSender(context, permissionChecker)`:
    - `send(req: SmsSendRequestPayload, onResult: (SmsSendResultPayload) -> Unit)` (validates permission & address, selects `SmsManager` via `createForSubscriptionId(subId)` when `subId >= 0`, splits multipart via `divideMessage` + `sendMultipartTextMessage`, tracks per-part `SENT` and `DELIVERED` counts using `RECEIVER_NOT_EXPORTED` dynamic receivers, emits `"sent"` immediately once all parts report `RESULT_OK`, optional follow-up `"delivered"` once all parts deliver, maps `RESULT_ERROR_NO_SERVICE` / `RESULT_ERROR_RADIO_OFF` / `SecurityException` cleanly to protocol error codes).
    - `unregisterAll()` (cleanly releases pending receivers on service destroy).
  - `PermissionChecker`: adds `smsPermissionGranted: Boolean = false` and `contactsPermissionGranted: Boolean = false` to `OnboardingStatus` (unchanged `missingSteps()`), `checkSmsPermission(context)`, `checkContactsPermission(context)`, `shouldNotifySmsPermissionChange(previous, current)`.
  - `OnboardingScreen`: adds live **SMS Access** card (with HyperOS 3 `"Allow restricted settings & Enable Send SMS in Other Permissions"` guidance) and **Contacts Access** card.
  - `MainActivity`: adds `RequestMultiplePermissions` launchers for SMS & Contacts and `syncSmsPermissionState` in `onResume()` (matching the Phase 2 Plan 3 `syncPhotoPermissionState` pattern).

- [ ] **Step 1: Write failing JVM tests** in `SmsNotificationDeduperTest.kt` (matching SMS suppressed within 10s, expired SMS not suppressed, unmatched RCS message from same default-SMS package NOT suppressed, non-default app NOT suppressed, consumed match doesn't suppress second identical alert), `SmsRepositoryTest.kt` (`SmsCursor` round-trip/malformed/overflow, equal-timestamp keyset helper, group-MMS detection helper, multipart `SENT`/`DELIVERED` aggregation helper), and `PermissionCheckerTest.kt` (`shouldNotifySmsPermissionChange`).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** manifest permissions, `SmsCursor.kt`, `SmsNotificationDeduper.kt`, `SmsRepository.kt`, `SmsSender.kt`, `PermissionChecker.kt`, `OnboardingScreen.kt`, and `MainActivity.kt`.
- [ ] **Step 4: Run `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug --offline`**, verify pass, then commit: `feat(android): add SmsRepository, SmsSender, selective deduper, and SMS/Contacts onboarding`.

---

### Task 5: End-to-End Plan 1 Wiring (Desktop `PhoneLinkApp` & Android `ConnectionForegroundService` / `PhoneLinkNotificationListener`)

**Files:**
- Modify: `desktop/phonelink/app.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/notifications/PhoneLinkNotificationListener.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt` (invoke `ConnectionForegroundService.notifySmsPermissionChanged(context)`)
- Modify: `desktop/tests/test_app_plan2.py`, `desktop/tests/test_app_plan3.py`, `desktop/tests/test_app_phase2_plan1.py`, `desktop/tests/test_app_phase2_plan2.py`, `desktop/tests/test_app_phase2_plan3.py` (update `FakeMainWindow` / `_FakeMainWindow` doubles)
- Create: `desktop/tests/test_app_phase3_plan1.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - Desktop `PhoneLinkApp`:
    - Registers `app.focus-sms-thread` (`GLib.VariantType.new("s")`) raising `MainWindow`, switching to `"messages"`, selecting thread, clearing local unread, withdrawing SMS `GNotification`, and focusing composer.
    - Lazily sends `sms_threads_request(limit=30, cursor="")` on first switch to `"messages"` tab; refreshes on `sms_changed` (debounced `400 ms`).
    - Handles `on_load_more_threads`, `on_select_thread` (requests `sms_messages_request(limit=50, cursor="")` + marks read locally + withdraws SMS notification), `on_load_more_messages`, `on_search_contacts` (debounced `250 ms`), and `on_send_sms` (generates `request_id = f"sms-{uuid.uuid4().hex[:16]}"`, adds optimistic bubble via `store.add_pending_sms`, sends `sms_send_request`, fails optimistic bubble immediately if `send_control_safe` returns `False`).
    - Suppresses `GnomeNotificationBridge.send_sms()` when `MainWindow` is active, visible on `"messages"`, and viewing that exact `thread_id`.
    - Cancels pending SMS/contacts timers and resets store SMS state on disconnect/shutdown.
  - Android `PhoneLinkNotificationListener` & `ConnectionForegroundService`:
    - Exposes shared `SmsNotificationDeduper` (in `NotificationBridge` or passed via companion) consulted in `handleNotificationPosted(...)` only when `"sms"` is active and SMS permission is granted, using `Telephony.Sms.getDefaultSmsPackage(context)`.
    - Registers `SMS_RECEIVED` receiver in `ConnectionForegroundService` (records into `SmsNotificationDeduper`, looks up display name via `SmsRepository`, emits `sms_changed("sms_received", threadId, sender, displayName, bodyPreview)`).
    - Starts `SmsRepository.startObserving(...)` and calls `stopObserving()` + `smsSender.unregisterAll()` in `onDestroy()`.
    - Adds `ACTION_SMS_PERMISSION_CHANGED` / `notifySmsPermissionChanged(context)` emitting `sms_changed("permission_changed", ...)`.
    - Handles `SMS_THREADS_REQUEST`, `SMS_MESSAGES_REQUEST`, `SMS_SEND_REQUEST`, and `CONTACTS_SEARCH_REQUEST` on tracked cancellable IO jobs (cancelled on disconnect/destroy).
  - **Host GTK4 Test Safety:** `desktop/tests/test_app_phase3_plan1.py` stubs `app_mod.Adw` (`do_startup`/`do_shutdown`) and `app.hold` in ANY test calling `PhoneLinkApp.do_startup()`.

- [ ] **Step 1: Write failing tests** in `test_app_phase3_plan1.py` covering lazy fetch on `"messages"` tab switch, `app.focus-sms-thread` action, optimistic `on_send_sms` + `send_control_safe=False` failure marking + `sms_send_result` (`sent`→`delivered`), incoming `sms_changed` popup suppression when viewing that active thread vs firing when hidden/other thread, debounced refresh & disconnect cleanup, and `do_startup()` action registration (with stubbed `Adw`/`hold`).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** wiring in `app.py`, `PhoneLinkNotificationListener.kt`, `ConnectionForegroundService.kt`, `MainActivity.kt`, and update existing `FakeMainWindow` doubles.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat: wire Phase 3 Plan 1 SMS and contacts end to end`.

---

### Task 6: Host Verification, Live Hardware Verification & `PROGRESS.md` Update

**Files:**
- Modify: `PROGRESS.md`

- [ ] **Step 1: Run full Fedora 45 host automated suites:**
  - `cd desktop && python3 -m pytest -v`
  - `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop`
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest --rerun-tasks assembleDebug`
  - `~/Android/Sdk/platform-tools/adb -s c8c4e99c install -r android/app/build/outputs/apk/debug/app-debug.apk`
- [ ] **Step 2: Live-verify on Fedora Workstation 45 + Xiaomi 12 HyperOS 3:**
  - Verify **Denied** → grant SMS & Contacts (including HyperOS 3 `"Send SMS"` permission + Settings `onResume()` transition emitting `sms_changed("permission_changed")`).
  - Verify lazy `"messages"` tab fetch, keyset **Load More** pagination, `Adw.ViewSwitcher` readability across 5 tabs at `980px`, and `use_markup=False` on contact names/bodies with `&`/`<`.
  - Verify MMS placeholder (`"[MMS attachment — view on phone]"`) and Group MMS read-only composer lock (`"Group MMS is read-only — reply on phone"`).
  - Verify Contacts search + New Message + adaptive SIM selector visibility (hidden on 1 SIM / visible on 2 SIMs).
  - Verify sending standard and multipart SMS (`sending` → `sent` → optional `delivered` reconciliation, checking Xiaomi 12 Messages persistence).
  - Verify incoming SMS raises exactly **one** PhoneLink `GNotification` (default action + **Reply** focuses thread composer), while an RCS notification from the Messages app still forwards normally.
  - Verify zero desktop GTK/Pango/Python warnings and zero crashes in `adb -s c8c4e99c logcat -b crash -d`.
- [ ] **Step 3: Update `PROGRESS.md` and commit.**
  - Record Phase 3 Plan 1 verification results, gotchas (HyperOS 3 SMS permissions, SIM count observed, `Telephony.Sms` persistence behavior), and note the next gate: **Pre-Plan-2 Host BlueZ/PipeWire/WirePlumber `hfp_hf` Spike**.
