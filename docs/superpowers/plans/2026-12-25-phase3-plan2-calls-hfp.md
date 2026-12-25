# Phase 3, Plan 2: Phone Calls + Bluetooth HFP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Wi-Fi call control (live call state, Recent Calls log, Contacts search + Dialpad, Answer/Decline/Hang Up/Mute/Dial, incoming call `GNotification`, and `CATEGORY_CALL` notification dedup) paired with Fedora 45 native PipeWire/WirePlumber `hfp_hf` Bluetooth audio status and native `org.pipewire.Telephony.AudioGateway1.SendTones` in-call DTMF (with graceful `"Audio on phone"` fallback), while adding `READ_PHONE_STATE` to unlock both Calls and Plan 1's dual-SIM/own-number SMS features.

**Architecture:** Extends the canonical PhoneLink v1 wire protocol (`docs/protocol.md` §3h) with 6 control messages (`call_state`, `call_action`, `call_action_result`, `call_log_request`, `call_log_response`, `calls_changed`), expanding `shared/test-vectors/control_frames.json` from `49` to `56` valid vectors and adding the `"calls"` capability on both platforms. On Desktop (Fedora Workstation 45), a pure-Python/lazy-`gi` `BluetoothHfpMonitor` watches `org.pipewire.Telephony` (session D-Bus: `AudioGateway1` + `AudioGatewayTransport1`) and `org.bluez.Device1` (system D-Bus: HFP AG UUID `0000111f-0000-1000-8000-00805f9b34fb`) asynchronously to drive the BT audio pill (`"BT Audio Active"` / `"BT Audio Connected"` / `"Audio on phone"`) and invoke native `AudioGateway1.SendTones(digit)` for in-call DTMF with zero `ofono`. On Android (Xiaomi 12 HyperOS 3), `CallController` (`TelephonyCallback.CallStateListener` + `ACTION_PHONE_STATE_CHANGED` + `TelecomManager` + `AudioManager`) and `CallLogRepository` (`CallLog.Calls` keyset pagination + debounced `ContentObserver`) run inside the existing `connectedDevice` foreground service (`ConnectionForegroundService`) without requesting `ROLE_DIALER`, suppressing only `Notification.CATEGORY_CALL` during ringing/active calls while preserving missed-call alerts.

**Tech Stack:**
- **Desktop (Fedora Workstation 45):** Pure Fedora 45 system RPMs only (`python3-gobject` GTK4 / Libadwaita / `Gio.DBus` / `Gio.Notification`, `python3-pytest`, `python3-pytest-asyncio`, stock PipeWire `1.6.12` + WirePlumber `0.5.19` + BlueZ `5.88`). Zero `pip`/virtualenv, zero `ofono`, zero Pillow, zero Chromium/WebKit.
- **Android (Xiaomi 12 / HyperOS 3):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `TelephonyCallback.CallStateListener`, `TelecomManager`, `AudioManager`, `CallLog.Calls`, `SubscriptionManager`, `ContentObserver`, `kotlinx.serialization`, JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-25-phase3-design.md` (informed by Pre-Plan-2 Host `hfp_hf` Spike recorded in `PROGRESS.md`, commit `a87be51`)

---

## Global Constraints

- **Prerequisites:** Phase 1, Phase 2, and Phase 3 Plan 1 merged on `main` (`control_frames.json` = `49` vectors; `hello.capabilities` includes `"notifications"`, `"device_status"`, `"quick_toggles"`, `"media"`, `"screen"`, `"files"`, `"clipboard"`, `"photos"`, `"sms"`; Pre-Plan-2 spike `a87be51` confirmed Fedora 45 WirePlumber `0.5.19` `hfp_hf` + PipeWire `1.6.12` native `org.pipewire.Telephony` on session D-Bus).
- **Non-Default Dialer Boundary:** Do **not** request `ROLE_DIALER` or declare default-dialer intent filters; never delete or mutate Android system `CallLog.Calls` entries.
- **Native PipeWire HFP & Zero `ofono`:** Use Fedora 45's native WirePlumber `hfp_hf` drop-in (`~/.config/wireplumber/wireplumber.conf.d/51-phonelink-hfp.conf`) and session D-Bus `org.pipewire.Telephony` (`AudioGateway1` / `AudioGatewayTransport1`) + system D-Bus `org.bluez.Device1`. Zero `ofono`, zero `pip`/virtualenv, zero Pillow, zero `wl-clipboard`, zero BouncyCastle, zero Chromium/WebKit, zero runtime ADB.
- **Decoupled Fallback (`"Audio on phone"`):** Wi-Fi call history, caller ID, incoming `GNotification`, and `TelecomManager` / `AudioManager` controls MUST remain 100% functional when Bluetooth is off or `org.pipewire.Telephony` / `org.bluez` is absent, falling back cleanly to `"Audio on phone"` and disabling in-call DTMF keypad tones.
- **Native In-Call DTMF (`SendTones`):** Desktop sends in-call DTMF tones natively via session D-Bus `org.pipewire.Telephony.AudioGateway1.SendTones(digit)` when an `AudioGateway1` object is present; non-default Android returns `call_action_result(action="dtmf", accepted=false, reason="unsupported")` if `call_action("dtmf")` is ever sent over Wi-Fi.
- **`READ_PHONE_STATE` Dual-Unlock:** Granting `READ_PHONE_STATE` unlocks both Plan 2 Calls (`TelephonyCallback` / `CallController`) AND Plan 1's dual-SIM `SmsRepository.listActiveSims()` and `collectOwnPhoneNumbers()`; `MainActivity` permission transitions emit both `calls_changed("permission_changed")` and `sms_changed("permission_changed")` when `READ_PHONE_STATE` changes.
- **Call Notification Dedup Preserving Missed Calls:** Suppress forwarded Android notifications tagged `Notification.CATEGORY_CALL` ONLY while `"calls"` sync is active, Phone permission is granted, and a call is ringing/active — run *after* `NotificationMapper.shouldInclude()` and NEVER suppress `Notification.CATEGORY_MISSED_CALL`.
- **Android & HyperOS 3 Rules:** Reuse `connectedDevice` foreground service (`ConnectionForegroundService`; never `dataSync`). Register `TelephonyManager.ACTION_PHONE_STATE_CHANGED` with `ContextCompat.RECEIVER_EXPORTED`. Keep `OnboardingStatus.missingSteps()` unchanged so existing `PermissionCheckerTest` assertions stay green.
- **GNOME Wayland Safety:** Keep `use_markup=False` on all dynamic caller names, phone numbers, BT device names, and call-log rows; set `Gtk.SearchEntry` max-length via `get_delegate()` (never `set_max_length()` on `SearchEntry`); `GLib.idle_add` wrappers returning `False`; lazy `__getattr__` in `desktop/phonelink/ui/__init__.py`; lazy `gi` imports in `desktop/phonelink/calls/bluetooth_hfp.py`; never block the GTK4 main loop on D-Bus or network I/O.
- **Host Fedora 45 GTK4 Test Safety:** In ANY unit test calling `PhoneLinkApp.do_startup()`, stub `app_mod.Adw` (`do_startup`/`do_shutdown`) and `app.hold` (and stub `BluetoothHfpMonitor.start`/`stop`) so real host GTK4 does not segfault on an unregistered `Adw.Application`.

## Review Focus

1. **`READ_PHONE_STATE` late-grant & dual-SIM SMS unlock:** `CallController.start()` catches `SecurityException` before `READ_PHONE_STATE` is granted and re-registers via `ensureRegistered()` once granted; granting `READ_PHONE_STATE` triggers both `calls_changed("permission_changed")` and `sms_changed("permission_changed")` so Plan 1's dual-SIM dropdown unlocks immediately (pinned in Tasks 4 and 5).
2. **`CATEGORY_CALL` dedup preserving missed calls:** A `Notification.CATEGORY_CALL` dialer notification during ringing/active calls is suppressed *after* `NotificationMapper.shouldInclude()`, whereas `Notification.CATEGORY_MISSED_CALL` and any notification while idle still forward normally (pinned in Tasks 4 and 5).
3. **Dual-broadcast incoming caller ID & hidden Android 12+ outgoing number:** `CallStateTracker` merges `ACTION_PHONE_STATE_CHANGED`'s null-then-populated `EXTRA_INCOMING_NUMBER` broadcasts without wiping an already-captured number, and maps phone-initiated `OFFHOOK` with empty number to `"active"` so Desktop displays `"Ongoing Call"` honestly (pinned in Tasks 3 and 4).
4. **Bluetooth HFP disconnected / D-Bus absent graceful fallback:** When `org.pipewire.Telephony` and `org.bluez` are missing or the phone is disconnected over Bluetooth, `BluetoothHfpMonitor` reports `"Audio on phone"` (`dtmf_supported=False`), `CallsView` disables in-call DTMF keypad tones with a clear hint, and Wi-Fi call control + call log keep working cleanly (pinned in Tasks 2, 3, and 5).
5. **Equal-timestamp call-log pagination, `use_markup=False`, & host GTK4 `do_startup()` safety:** Strict ASCII cursor `"<timestamp_ms>:<entry_id>"` (`^[0-9]+:[0-9]+\z`) paginates burst entries without skipping/duplicating; caller names with `&`/`<` render with `use_markup=False`; and `test_app_phase3_plan2.py` stubs `app_mod.Adw` + `app.hold` in `do_startup()` tests (pinned in Tasks 1, 3, 4, and 5).

---

## File Structure

```text
PhoneLink/
├── docs/
│   ├── protocol.md                                           # Modify: add §3h, update §7 & §8
│   └── superpowers/plans/
│       └── 2026-12-25-phase3-plan2-calls-hfp.md              # This plan
├── shared/test-vectors/
│   └── control_frames.json                                   # Modify: 49 -> 56 valid vectors (+7 calls)
├── desktop/
│   ├── phonelink/
│   │   ├── app.py                                            # Modify: wire Calls, BT HFP monitor, DTMF, actions
│   │   ├── net/server.py                                     # Modify: add "calls" to DEFAULT_CAPABILITIES
│   │   ├── calls/
│   │   │   ├── __init__.py                                   # Create: lazy/pure exports
│   │   │   └── bluetooth_hfp.py                              # Create: pure HFP status resolver + async Gio.DBus monitor & SendTones
│   │   ├── state/
│   │   │   ├── models.py                                     # Modify: Phase 3 Plan 2 models/parsers/builders
│   │   │   └── store.py                                      # Modify: call state, call log, BT HFP status, call alert triggers
│   │   ├── desktop_integration/
│   │   │   └── notifications.py                              # Modify: send_incoming_call() / withdraw_incoming_call()
│   │   └── ui/
│   │       ├── __init__.py                                   # Modify: lazy export CallsView
│   │       ├── calls_view.py                                 # Create: GTK4 CallsView (banner, Recent Calls, Contacts, Dialpad/DTMF)
│   │       └── main_window.py                                # Modify: add 6th Calls tab, global call banner, Device BT audio row
│   └── tests/
│       ├── test_vectors.py                                   # Modify: 56 vectors + 6 calls message types
│       ├── test_phase3_plan2_protocol.py                     # Create
│       ├── test_bluetooth_hfp.py                             # Create (with subprocess gi-isolation test)
│       ├── test_state_store.py                               # Modify: call state, call log, BT HFP, incoming alert tests
│       ├── test_desktop_integration.py                       # Modify: send_incoming_call() / withdraw_incoming_call() tests
│       ├── test_ui_widgets.py                                # Modify: CallsView & 6-tab MainWindow tests
│       ├── test_app_plan2.py                                 # Modify: "calls" capability + FakeMainWindow
│       ├── test_app_plan3.py                                 # Modify: _FakeMainWindow calls stubs
│       ├── test_app_phase2_plan1.py                          # Modify: _FakeMainWindow calls stubs
│       ├── test_app_phase2_plan2.py                          # Modify: _FakeMainWindow calls stubs
│       ├── test_app_phase2_plan3.py                          # Modify: _FakeMainWindow calls stubs
│       ├── test_app_phase3_plan1.py                          # Modify: _FakeMainWindow calls stubs
│       └── test_app_phase3_plan2.py                          # Create: app wiring tests (stub app_mod.Adw + app.hold)
└── android/app/src/
    ├── main/
    │   ├── AndroidManifest.xml                               # Modify: READ_PHONE_STATE, READ_CALL_LOG, CALL_PHONE, ANSWER_PHONE_CALLS
    │   └── java/dev/phonelink/companion/
    │       ├── MainActivity.kt                               # Modify: Calls permission launcher + onResume dual Calls/SMS sync
    │       ├── protocol/
    │       │   ├── Messages.kt                               # Modify: 6 MessageTypes + "calls" capability
    │       │   └── Phase3Plan2Messages.kt                    # Create
    │       ├── calls/
    │       │   ├── CallCursor.kt                             # Create: pure ASCII keyset cursor parser/formatter
    │       │   ├── CallStateTracker.kt                       # Create: pure TelephonyCallback/broadcast/dial state machine
    │       │   ├── CallLogRepository.kt                      # Create: CallLog.Calls keyset pagination + 750ms ContentObserver
    │       │   └── CallController.kt                         # Create: TelephonyCallback, ACTION_PHONE_STATE_CHANGED, TelecomManager, AudioManager
    │       ├── notifications/
    │       │   ├── NotificationMapper.kt                     # Modify: add category field to RawNotificationData
    │       │   └── PhoneLinkNotificationListener.kt          # Modify: CATEGORY_CALL dedup preserving missed calls
    │       ├── ui/
    │       │   ├── PermissionChecker.kt                      # Modify: Phone/Call Log permission checks & transition helpers
    │       │   └── OnboardingScreen.kt                       # Modify: live Phone & Call Log Access card
    │       └── service/ConnectionForegroundService.kt        # Modify: wire CallController, CallLogRepository, CATEGORY_CALL state
    └── test/java/dev/phonelink/companion/
        ├── FrameCodecTest.kt                                 # Modify: 56 control vectors
        ├── Plan2MessagesTest.kt                              # Modify: include "calls" in hello capabilities
        ├── Phase3Plan2MessagesTest.kt                        # Create
        ├── CallStateTrackerAndLogTest.kt                     # Create
        ├── NotificationFilterAndMapperTest.kt                # Modify: CATEGORY_CALL vs CATEGORY_MISSED_CALL dedup tests
        └── PermissionCheckerTest.kt                          # Modify: Calls/PhoneState transition helper tests
```

---

## Tasks

### Task 1: Wire Protocol v1 §3h (6 Calls Messages), Shared Vectors & Typed Models

**Files:**
- Modify: `docs/protocol.md`
- Modify: `shared/test-vectors/control_frames.json`
- Modify: `desktop/phonelink/state/models.py`
- Modify: `desktop/phonelink/net/server.py`
- Modify: `desktop/tests/test_vectors.py`
- Modify: `desktop/tests/test_app_plan2.py` (capabilities assertion)
- Create: `desktop/tests/test_phase3_plan2_protocol.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Phase3Plan2Messages.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/Plan2MessagesTest.kt` (capabilities assertion)
- Create: `android/app/src/test/java/dev/phonelink/companion/Phase3Plan2MessagesTest.kt`

**Interfaces:**
- Produces:
  - Protocol §3h status `Active (Phase 3, Plan 2)` and exact canonical key orders:
    1. `call_state` (Android → Desktop): `state, call_id, number, display_name, direction, started_at_ms, muted, bt_hfp_active`
       - `state`: `"idle" | "ringing" | "dialing" | "active"`
       - `call_id`: string (`""` when `state == "idle"`, `<= 128` chars)
       - `number`, `display_name`: string (UTF-8 non-ASCII allowed)
       - `direction`: `"" | "incoming" | "outgoing"` (MUST be `""` when `state == "idle"`)
       - `started_at_ms`: integer `>= 0`
       - `muted`, `bt_hfp_active`: boolean
    2. `call_action` (Desktop → Android): `action, number, digit, sub_id`
       - `action`: `"answer" | "decline" | "hangup" | "mute" | "unmute" | "dial" | "dtmf"`
       - `number`: non-blank string (`<= 64` chars) iff `action == "dial"`, MUST be `""` otherwise
       - `digit`: single char in `"0123456789*#"` iff `action == "dtmf"`, MUST be `""` otherwise
       - `sub_id`: integer `>= -1` (default `-1`)
    3. `call_action_result` (Android → Desktop): `action, accepted, reason`
       - `action`: `"answer" | "decline" | "hangup" | "mute" | "unmute" | "dial" | "dtmf"`
       - `accepted`: boolean
       - `reason`: `"ok" | "permission_denied" | "no_active_call" | "unsupported" | "error"` (`"ok"` iff `accepted == true`)
    4. `call_log_request` (Desktop → Android): `limit, cursor`
       - `limit`: integer `1..100`
       - `cursor`: `""` or strict ASCII `<timestamp_ms>:<entry_id>` (`^[0-9]+:[0-9]+\z`, non-negative signed 64-bit ints)
    5. `call_log_response` (Android → Desktop): `permission_granted, entries, next_cursor, has_more`
       - `permission_granted`, `has_more`: boolean
       - `entries` (`<= 100` items): `entry_id, number, display_name, call_type, timestamp_ms, duration_sec, sub_id`
         - `entry_id`: non-blank string
         - `call_type`: `"incoming" | "outgoing" | "missed" | "rejected" | "blocked" | "voicemail" | "unknown"`
         - `timestamp_ms`, `duration_sec`: integer `>= 0`
         - `sub_id`: integer `>= -1`
       - `next_cursor`: `""` or strict ASCII `<timestamp_ms>:<entry_id>`
    6. `calls_changed` (Android → Desktop): `reason`
       - `reason`: `"call_log_changed" | "permission_changed"`
  - `"calls"` appended to `DEFAULT_CAPABILITIES` in `server.py` and `makeHello` in `Messages.kt`.
  - Shared constants, cursor validator (`is_valid_call_cursor` / `isValidCallCursor`), dataclasses, parsers, and builders in `models.py` (`PHASE3_PLAN2_MESSAGE_TYPES`, `CallState`, `CallAction`, `CallActionResult`, `CallLogRequest`, `CallLogEntry`, `CallLogResponse`, `CallsChangedNotice`, `CALL_DTMF_DIGITS = frozenset("0123456789*#")`) and `Phase3Plan2Messages.kt` (`Phase3Plan2Limits`, `CallStatePayload`, `CallActionPayload`, `CallActionResultPayload`, `CallLogRequestPayload`, `CallLogEntryPayload`, `CallLogResponsePayload`, `CallsChangedPayload`).

- [ ] **Step 1: Update `docs/protocol.md` (§3h, §7, §8) and append 7 canonical vectors to `shared/test-vectors/control_frames.json` (`49` → `56`)**: `call_state` (ringing with UTF-8 `"Alice · 小明"` and `bt_hfp_active: true`), `call_action` (`dial` with `sub_id: 1`), `call_action` (`dtmf` with `digit: "#"`), `call_action_result` (`dial`, `accepted: true, reason: "ok"`), `call_log_request`, `call_log_response` (incoming + missed with UTF-8 `"Alice · 小明"`), and `calls_changed`, each with exact `frame_hex`.
- [ ] **Step 2: Write failing tests** in `test_vectors.py`, `test_phase3_plan2_protocol.py`, `FrameCodecTest.kt`, and `Phase3Plan2MessagesTest.kt` verifying exact byte parity across all 56 vectors, `call_state` idle/direction validation, `call_action` `dial` vs `dtmf` vs other field exclusivity (`number`/`digit`), `call_action_result` `accepted`/`reason` pairing, `call_log` `limit` (`1..100`) & `<= 100` entry cap, strict ASCII cursor rejection (`"-1:2"`, `"1:2\n"`, `"١:٢"`, `> 2^63-1`), and `"calls"` capability presence. Update hardcoded capability lists in `test_app_plan2.py` and `Plan2MessagesTest.kt` to include `"calls"`.
- [ ] **Step 3: Run tests to verify failure** (Python tests + `./gradlew testDebugUnitTest`).
- [ ] **Step 4: Implement** models, parsers, builders, `MessageTypes`, and `"calls"` capability on both platforms.
- [ ] **Step 5: Verify pass**, then commit: `feat(protocol): add Phase 3 Plan 2 calls messages and test vectors`.

---

### Task 2: Desktop `BluetoothHfpMonitor` (PipeWire `org.pipewire.Telephony` + BlueZ `Device1`) & `PhoneStateStore` Calls State

**Files:**
- Create: `desktop/phonelink/calls/__init__.py`
- Create: `desktop/phonelink/calls/bluetooth_hfp.py`
- Modify: `desktop/phonelink/state/store.py`
- Create: `desktop/tests/test_bluetooth_hfp.py`
- Modify: `desktop/tests/test_state_store.py`

**Interfaces:**
- Consumes: Task 1 `models.py` (`CallState`, `CallLogEntry`, `CallLogResponse`, `CallsChangedNotice`, `CALL_DTMF_DIGITS`, `parse_call_state`, `parse_calls_changed`).
- Produces:
  - `desktop/phonelink/calls/bluetooth_hfp.py` (pure Python with lazy `gi` imports inside D-Bus adapter methods — zero top-level `gi` import):
    - Constants from Pre-Plan-2 spike (`a87be51`): `HFP_AG_UUID = "0000111f-0000-1000-8000-00805f9b34fb"`, `BLUEZ_BUS_NAME = "org.bluez"`, `BLUEZ_DEVICE_IFACE = "org.bluez.Device1"`, `PIPEWIRE_TELEPHONY_BUS_NAME = "org.pipewire.Telephony"`, `PIPEWIRE_TELEPHONY_OBJECT_MANAGER_PATH = "/org/pipewire/Telephony"`, `PIPEWIRE_AG_IFACE = "org.pipewire.Telephony.AudioGateway1"`, `PIPEWIRE_AG_TRANSPORT_IFACE = "org.pipewire.Telephony.AudioGatewayTransport1"`, `WIREPLUMBER_HFP_DROPIN_CONTENT`.
    - `HfpAudioStatus` frozen dataclass: `bt_connected: bool = False`, `hfp_available: bool = False`, `sco_active: bool = False`, `dtmf_supported: bool = False`, `device_address: str = ""`, `device_name: str = ""`, `gateway_path: str = ""`, `transport_state: str = "disconnected"`, `codec: int = 0`, plus `status_label` property returning `"BT Audio Active"` (when `sco_active`), `"BT Audio Connected"` (when `hfp_available or bt_connected`), or `"Audio on phone"` (otherwise).
    - `resolve_hfp_status(telephony_objects: dict, bluez_objects: dict, preferred_device_name: str = "") -> HfpAudioStatus`: correlates `org.pipewire.Telephony.AudioGateway1` + `AudioGatewayTransport1` with `org.bluez.Device1` (`Connected=True` & `HFP_AG_UUID` in `UUIDs`), preferring `preferred_device_name` when multiple phones are connected, returning disconnected `"Audio on phone"` when neither is present.
    - `BluetoothHfpMonitor(on_status_changed=None, preferred_device_name="", session_bus=None, system_bus=None)`:
      - `status` property -> `HfpAudioStatus`
      - `start() -> None` (non-blocking async `Gio.DBus` `GetManagedObjects` + `InterfacesAdded` / `InterfacesRemoved` / `PropertiesChanged` subscriptions; silently degrades to `"Audio on phone"` when `org.pipewire.Telephony` or `org.bluez` is unavailable)
      - `stop() -> None` (unsubscribes all D-Bus signals)
      - `set_preferred_device_name(name: str) -> None`
      - `send_dtmf(digit: str, on_result: Callable[[bool, str], None] | None = None) -> bool` (validates `digit in CALL_DTMF_DIGITS`, checks `dtmf_supported` & `gateway_path`, invokes `org.pipewire.Telephony.AudioGateway1.SendTones` asynchronously on session D-Bus with `(s)` signature, reports `(True, "ok")` or `(False, reason)` via `on_result` without blocking or throwing).
  - `desktop/phonelink/state/store.py`:
    - `StoreEvents` additions: `call_state_changed: bool = False`, `incoming_call_alert: CallState | None = None`, `withdraw_call_alert: bool = False`, `call_log_changed: bool = False`, `calls_refresh_needed: bool = False`, `bt_hfp_changed: bool = False`.
    - `PhoneStateStore` properties: `call_state`, `call_log_permission_granted`, `call_log_loaded`, `call_log_entries`, `call_log_next_cursor`, `call_log_has_more`, `bt_hfp_status`.
    - `PhoneStateStore` methods:
      - `apply_call_state(state: CallState) -> StoreEvents` (emits `incoming_call_alert` on transition into `"ringing"` or new ringing `call_id`; emits `withdraw_call_alert=True` on leaving `"ringing"`).
      - `set_transient_dialing(number: str, display_name: str = "") -> StoreEvents` (no-op unless currently `"idle"`).
      - `clear_transient_dialing() -> StoreEvents` (reverts `"dialing"` back to `"idle"` on rejected dial).
      - `apply_call_log(resp: CallLogResponse, *, append: bool = False) -> StoreEvents` (deduplicates by `entry_id`, clears entries when `not permission_granted`).
      - `set_bt_hfp_status(status: HfpAudioStatus) -> StoreEvents`.
      - `apply_message(message)` handles `"call_state"` and `"calls_changed"`.
      - `on_disconnected()` resets `call_state` to idle (emitting `withdraw_call_alert=True` if previously ringing), clears call log & cursors, and preserves `bt_hfp_status`.

- [ ] **Step 1: Write failing tests** in `test_bluetooth_hfp.py` (subprocess `gi`-isolation check; `resolve_hfp_status` with PipeWire `AudioGateway1` + `AudioGatewayTransport1` idle/active + BlueZ `Device1` HFP AG UUID correlation; preferred device selection; BlueZ-only connected fallback with `dtmf_supported=False`; BT off / empty objects → `"Audio on phone"`; `BluetoothHfpMonitor.send_dtmf` invoking `SendTones` on fake session bus, rejecting invalid digit, returning `False` when disconnected, handling D-Bus error gracefully; `PropertiesChanged` / `InterfacesRemoved` live updates) and `test_state_store.py` (ringing alert edge trigger + no duplicate alert on mute update + withdraw on answer/idle/disconnect; transient dialing set/clear; call log pagination dedup & permission-denied clearing; `calls_changed` → `calls_refresh_needed`; `bt_hfp_status` preserved across Wi-Fi disconnect).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `desktop/phonelink/calls/__init__.py`, `desktop/phonelink/calls/bluetooth_hfp.py`, and `PhoneStateStore` additions in `desktop/phonelink/state/store.py`.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add BluetoothHfpMonitor with PipeWire SendTones and PhoneStateStore call state`.

---

### Task 3: Desktop GTK4 `CallsView`, Incoming Call `GNotification` & `MainWindow` 6th Tab

**Files:**
- Create: `desktop/phonelink/ui/calls_view.py`
- Modify: `desktop/phonelink/ui/__init__.py`
- Modify: `desktop/phonelink/desktop_integration/notifications.py`
- Modify: `desktop/phonelink/ui/main_window.py`
- Modify: `desktop/tests/test_ui_widgets.py`
- Modify: `desktop/tests/test_desktop_integration.py`

**Interfaces:**
- Consumes: Task 1 `models.py` (`CallState`, `CallLogEntry`, `ContactEntry`, `SmsSimInfo`, `CALL_DTMF_DIGITS`), Task 2 `HfpAudioStatus`.
- Produces:
  - `GnomeNotificationBridge` additions (`desktop/phonelink/desktop_integration/notifications.py`):
    - `INCOMING_CALL_NOTIF_ID = "phonelink-incoming-call"`
    - `send_incoming_call(call: CallState) -> str`: title `"Incoming Call"`, body formatted from `display_name`/`number` (fallback `"Unknown Caller"`), icon `"call-start-symbolic"`, priority `Gio.NotificationPriority.URGENT`, default action `"app.focus-calls"`, buttons `"Answer"` (`"app.call-answer"`) and `"Decline"` (`"app.call-decline"`).
    - `withdraw_incoming_call() -> None`.
  - `CallsView(Gtk.Box)` (`desktop/phonelink/ui/calls_view.py`, lazy-exported in `ui/__init__.py`, strictly `use_markup=False` on all dynamic text):
    - Callbacks: `on_refresh`, `on_load_more_call_log`, `on_call_action(action, number, digit, sub_id)`, `on_send_dtmf(digit)`, `on_search_contacts(query)`.
    - `Gtk.Stack` pages: `"disconnected"` (`Adw.StatusPage`), `"calls"` (master-detail `Gtk.Paned` with top active/incoming call banner, left pane Recent Calls + BT Audio pill + `Gtk.SearchEntry` with `get_delegate()` max-length `128` + contacts results + permission-denied inner status page mentioning HyperOS 3 Restricted Settings + **Load More**, right pane Dialpad `0-9*#` + number entry + adaptive SIM dropdown hidden iff `len(sims) <= 1` + **Call** button).
    - Honest active call display: when `state == "active"` and both `display_name` and `number` are blank, displays `"Ongoing Call"`.
    - In-call DTMF keypad gating: while `state == "active"`, if `bt_hfp_status.dtmf_supported` is `True`, keypad buttons stay sensitive and invoke `on_send_dtmf(digit)` with hint `"Keypad sends in-call DTMF via Bluetooth HFP"`; if `False`, keypad buttons disable during active call with hint `"In-call keypad tones require Bluetooth HFP audio"`.
    - Methods: `set_connection_status(connected, device_label=None)`, `set_call_state(call_state)`, `set_bt_hfp_status(status)`, `set_call_log(entries, *, permission_granted, has_more)`, `set_sims(sims)`, `set_contacts(contacts, *, permission_granted)`, `stop_timers()`.
  - `MainWindow` (`desktop/phonelink/ui/main_window.py`):
    - Inserts `"calls"` (`"Calls"`, icon `"call-start-symbolic"`) between `"messages"` and `"files"` → 6 tabs `["screen", "photos", "messages", "calls", "files", "device"]` with `Adw.ViewSwitcherPolicy.NARROW`.
    - Adds compact global active/incoming call bar above `_split_view` (visible whenever `call_state.state != "idle"` across all tabs, showing caller name/state, BT audio pill, **Answer/Decline** or **Mute/Hang Up**, and **Open Calls** button).
    - Adds **Bluetooth Call Audio** `Adw.ActionRow` (`use_markup=False`) to Device tab Phone Summary group.
    - Exposes `set_call_state(...)`, `set_bt_hfp_status(...)`, `set_call_log(...)`, `set_calls_sims(...)`, `set_calls_contacts(...)`, `focus_calls_tab()`, `stop_timers()`.

- [ ] **Step 1: Write failing tests** in `test_desktop_integration.py` (`send_incoming_call` title/body/urgent priority/actions/buttons + fallback `"Unknown Caller"` + `withdraw_incoming_call`, using recording spy + real `Gio.Notification` smoke check) and `test_ui_widgets.py` (update tab order to `["screen", "photos", "messages", "calls", "files", "device"]`; cover `CallsView` disconnected/permission/call-log states, `use_markup=False` for `"Alice & <Bob>"`, `"Ongoing Call"` when active number hidden, BT Audio pill switching `"Audio on phone"` ↔ `"BT Audio Connected"` ↔ `"BT Audio Active"`, DTMF keypad enabled + `on_send_dtmf` firing when active + `dtmf_supported=True` vs disabled when `dtmf_supported=False`, adaptive SIM dropdown hidden with `<= 1` SIM and visible with `2` SIMs, `search_entry.get_delegate().get_max_length() == 128`, and `MainWindow` global call banner visibility).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `notifications.py`, `calls_view.py`, `ui/__init__.py`, and `main_window.py`.
- [ ] **Step 4: Run tests to verify pass** (plus subprocess `gi`-isolation check on `phonelink.ui`), then commit: `feat(desktop): add CallsView, incoming call GNotification, and MainWindow Calls tab`.

---

### Task 4: Android `CallCursor`, `CallStateTracker`, `CallLogRepository`, `CallController`, `CATEGORY_CALL` Dedup & Permissions/Onboarding

**Files:**
- Modify: `android/app/src/main/AndroidManifest.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/calls/CallCursor.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/calls/CallStateTracker.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/calls/CallLogRepository.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/calls/CallController.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/notifications/NotificationMapper.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/notifications/PhoneLinkNotificationListener.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/PermissionChecker.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/OnboardingScreen.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/CallStateTrackerAndLogTest.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/NotificationFilterAndMapperTest.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/PermissionCheckerTest.kt`

**Interfaces:**
- Consumes: Task 1 `Phase3Plan2Messages.kt`, Plan 1 `SmsRepository.lookupDisplayName(...)`.
- Produces:
  - `AndroidManifest.xml`: declares `READ_PHONE_STATE`, `READ_CALL_LOG`, `CALL_PHONE`, `ANSWER_PHONE_CALLS` (no `ROLE_DIALER`).
  - `CallCursor`: `format(timestampMs: Long, id: Long): String`, `parse(raw: String): ParsedCallCursor?` (strict ASCII `^[0-9]+:[0-9]+\z`, non-negative `Long`s).
  - `CallStateTracker(clock: () -> Long = System::currentTimeMillis)`:
    - `onTelephonyStateChanged(telephonyState: Int, incomingNumber: String? = null, displayNameLookup: (String) -> String = { "" }): CallStatePayload` (merges null-then-number `ACTION_PHONE_STATE_CHANGED` broadcasts without wiping captured number; maps `RINGING` → `"ringing"`, `OFFHOOK` → `"active"`, `IDLE` → `"idle"`; attaches recent Desktop-initiated dial number within `15_000 ms`, else empty number for honest `"Ongoing Call"`).
    - `recordDesktopDial(number: String, displayName: String = ""): CallStatePayload`
    - `updateMuteAndBt(muted: Boolean, btHfpActive: Boolean): CallStatePayload`
    - `currentState(): CallStatePayload`, `isRingingOrActive(): Boolean`, `reset(): CallStatePayload`.
  - `CallLogRepository(context, displayNameLookup)`:
    - Pure helpers `mapAndroidCallType(type: Int): String`, `paginateCallLogRows(rows, limit, cursor)`.
    - `listCallLog(limit: Int, cursor: String): CallLogResponsePayload` (`CallLog.Calls.CONTENT_URI`, keyset pagination `(DATE < ?) OR (DATE = ? AND _ID < ?)`, catches `SecurityException` cleanly → `permissionGranted=false`).
    - `startObserving(onChanged: (reason: String) -> Unit)` / `stopObserving()` (`750 ms` debounced `ContentObserver` with identity guard).
  - `CallController(context, displayNameLookup)`:
    - `callState: StateFlow<CallStatePayload>`
    - `start()`, `ensureRegistered()` (safely catches `SecurityException` when `READ_PHONE_STATE` not yet granted and retries cleanly when called after permission grant; registers `TelephonyCallback.CallStateListener` + `ContextCompat.RECEIVER_EXPORTED` `ACTION_PHONE_STATE_CHANGED` receiver), `stop()`, `refreshAudioFlags()`.
    - `handleAction(req: CallActionPayload): CallActionResultPayload` (`answer` → `TelecomManager.acceptRingingCall()`, `decline`/`hangup` → `TelecomManager.endCall()`, `mute`/`unmute` → `AudioManager.isMicrophoneMute`, `dial` → `TelecomManager.placeCall(...)` with optional dual-SIM `PhoneAccountHandle` lookup when `subId >= 0`, `dtmf` → `accepted=false, reason="unsupported"`).
  - `NotificationMapper` & `PhoneLinkNotificationListener`:
    - Adds `val category: String = ""` to `RawNotificationData` (populated from `notification.category.orEmpty()`).
    - Pure `shouldSuppressCallNotification(raw, policy, callsSyncActive, hasPhonePermission, isCallRingingOrActive): Boolean`: checks `NotificationMapper.shouldInclude(raw, policy)` first, suppresses ONLY `Notification.CATEGORY_CALL` when `callsSyncActive && hasPhonePermission && isCallRingingOrActive`, never suppresses `Notification.CATEGORY_MISSED_CALL`.
    - `NotificationBridge.setCallsSyncActive(Boolean)` and `NotificationBridge.setCallRingingOrActive(Boolean)`.
  - `PermissionChecker`: adds `callsPermissionGranted: Boolean = false` and `phoneStatePermissionGranted: Boolean = false` to `OnboardingStatus` (unchanged `missingSteps()`), `checkPhoneStatePermission(context)`, `checkCallLogPermission(context)`, `checkCallsPermission(context)`, `shouldNotifyCallsPermissionChange(previous, current)`.
  - `OnboardingScreen` & `MainActivity`: live **Phone & Call Log Access** card (noting HyperOS 3 Restricted Settings and that granting Phone access also enables dual-SIM SMS selection); `RequestMultiplePermissions` launcher for `READ_PHONE_STATE`, `READ_CALL_LOG`, `CALL_PHONE`, `ANSWER_PHONE_CALLS`; `onResume()` `syncCallsPermissionState` that notifies BOTH Calls permission change AND SMS permission change whenever `READ_PHONE_STATE` flips!

- [ ] **Step 1: Write failing JVM tests** in `CallStateTrackerAndLogTest.kt` (`CallCursor` round-trip/malformed/overflow, `paginateCallLogRows` equal-timestamp burst pagination, `mapAndroidCallType`, `CallStateTracker` null-then-number ringing merge, ringing→active→idle lifecycle, Desktop-initiated dial→active correlation vs phone-initiated hidden-number `"active"`, mute/BT update), `NotificationFilterAndMapperTest.kt` (`CATEGORY_CALL` suppressed while ringing/active, NOT suppressed while idle or permission denied, `CATEGORY_MISSED_CALL` NEVER suppressed, `FLAG_GROUP_SUMMARY` excluded by `shouldInclude`), and `PermissionCheckerTest.kt` (`shouldNotifyCallsPermissionChange`, `missingSteps()` unchanged).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** manifest permissions, `CallCursor.kt`, `CallStateTracker.kt`, `CallLogRepository.kt`, `CallController.kt`, `NotificationMapper.kt`, `PhoneLinkNotificationListener.kt`, `PermissionChecker.kt`, `OnboardingScreen.kt`, and `MainActivity.kt`.
- [ ] **Step 4: Run `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug --offline`**, verify pass, then commit: `feat(android): add CallController, CallLogRepository, CATEGORY_CALL dedup, and Phone onboarding`.

---

### Task 5: End-to-End Plan 2 Wiring (Desktop `PhoneLinkApp` & Android `ConnectionForegroundService`)

**Files:**
- Modify: `desktop/phonelink/app.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt` (invoke `ConnectionForegroundService.notifyCallsPermissionChanged(context)` and, when `READ_PHONE_STATE` changed, `notifySmsPermissionChanged(context)`)
- Modify: `desktop/tests/test_app_plan2.py`, `desktop/tests/test_app_plan3.py`, `desktop/tests/test_app_phase2_plan1.py`, `desktop/tests/test_app_phase2_plan2.py`, `desktop/tests/test_app_phase2_plan3.py`, `desktop/tests/test_app_phase3_plan1.py` (update `FakeMainWindow` / `_FakeMainWindow` doubles)
- Create: `desktop/tests/test_app_phase3_plan2.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - Desktop `PhoneLinkApp`:
    - Hosts `BluetoothHfpMonitor(on_status_changed=...)`, starts in `do_startup()`, stops in `do_shutdown()`, updates `preferred_device_name` on connect.
    - Registers `app.focus-calls`, `app.call-answer`, and `app.call-decline` in `_register_actions()`.
    - Routes `PHASE3_PLAN2_MESSAGE_TYPES` (`call_state`, `call_action_result`, `call_log_response`, `calls_changed`) on main loop via `GLib.idle_add` wrappers returning `False`.
    - Lazily sends `call_log_request(limit=30, cursor="")` on first switch to `"calls"` tab (and auto-reloads on reconnect when `"calls"` is the visible tab, matching `90b7600`); debounces `calls_changed` refresh (`400 ms`).
    - Forwards `contacts_search_response` and `sms_sims` to `CallsView` as well as `MessagesView`.
    - Raises/withdraws incoming call `GNotification` via `GnomeNotificationBridge.send_incoming_call` / `withdraw_incoming_call` on store alert/withdraw events.
    - Handles `on_call_action` (`dial` sets transient dialing state, reverts & toasts on `send_control_safe=False` or rejected `call_action_result`) and `on_send_dtmf` (dispatches directly to `BluetoothHfpMonitor.send_dtmf(digit)` with error toast fallback).
    - Cancels pending calls timers and resets call state/log on disconnect/shutdown (preserving local `bt_hfp_status`).
  - Android `ConnectionForegroundService`:
    - Hosts `CallLogRepository` and `CallController`; starts observing in `onCreate()`, stops in `onDestroy()`.
    - On `startActiveSession()`: calls `callController.ensureRegistered()`, sets `NotificationBridge.setCallsSyncActive(true)`, pushes initial `call_state`, streams `callController.callState.drop(1)` to Desktop while keeping `NotificationBridge.setCallRingingOrActive(...)` in sync.
    - On `stopActiveSession()`: resets `NotificationBridge.setCallsSyncActive(false)` and `setCallRingingOrActive(false)`, cancels `activeCallJobs`.
    - Handles `CALL_ACTION` (dispatches to `callController.handleAction` → emits `call_action_result`) and `CALL_LOG_REQUEST` (tracked cancellable IO job).
    - Adds `ACTION_CALLS_PERMISSION_CHANGED` / `notifyCallsPermissionChanged(context)` calling `callController.ensureRegistered()` and emitting `calls_changed("permission_changed")`.
  - **Host GTK4 Test Safety:** `desktop/tests/test_app_phase3_plan2.py` stubs `app_mod.Adw` (`do_startup`/`do_shutdown`) and `app.hold` (plus `BluetoothHfpMonitor.start`/`stop`) in ANY test calling `PhoneLinkApp.do_startup()`.

- [ ] **Step 1: Write failing tests** in `test_app_phase3_plan2.py` covering: `do_startup()` wiring & action registration (`app.focus-calls`, `app.call-answer`, `app.call-decline`) with stubbed `app_mod.Adw` + `app.hold`; lazy `"calls"` tab fetch + reconnect auto-reload; incoming `call_state("ringing")` raising `GNotification` and `"active"`/`"idle"`/disconnect withdrawing it; `app.call-answer` / `app.call-decline` sending `call_action`; `on_call_action("dial")` transient dialing + failure revert on rejected `call_action_result`; `on_send_dtmf` calling `BluetoothHfpMonitor.send_dtmf` (and toasting when disconnected); `calls_changed` debounced refresh & disconnect cleanup preserving `bt_hfp_status`.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** wiring in `desktop/phonelink/app.py`, `ConnectionForegroundService.kt`, `MainActivity.kt`, and update all 6 existing `FakeMainWindow` / `_FakeMainWindow` test doubles.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat: wire Phase 3 Plan 2 phone calls and Bluetooth HFP end to end`.

---

### Task 6: Host Verification, Live Hardware Verification (incl. SCO Audio & `SendTones` DTMF) & `PROGRESS.md` Update

**Files:**
- Modify: `PROGRESS.md`

- [ ] **Step 1: Run full Fedora 45 host automated suites:**
  - `cd desktop && python3 -m pytest -v`
  - `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop`
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest --rerun-tasks assembleDebug`
  - `~/Android/Sdk/platform-tools/adb -s c8c4e99c install -r android/app/build/outputs/apk/debug/app-debug.apk`
- [ ] **Step 2: Live-verify on Fedora Workstation 45 + Xiaomi 12 HyperOS 3:**
  - Confirm WirePlumber drop-in `~/.config/wireplumber/wireplumber.conf.d/51-phonelink-hfp.conf` active (`systemctl --user status wireplumber`) and Xiaomi 12 paired over Bluetooth (`audio-gateway` profile + `/org/pipewire/Telephony/ag1`).
  - Verify **Denied** → grant Phone & Call Log permissions (`READ_PHONE_STATE`, `READ_CALL_LOG`, `CALL_PHONE`, `ANSWER_PHONE_CALLS`, including HyperOS 3 Restricted Settings) → confirm `calls_changed("permission_changed")` auto-loads Recent Calls AND `sms_changed("permission_changed")` unlocks Plan 1's live dual-SIM dropdown (`Telkomsel`, `by.U`) in `MessagesView` and `CallsView`.
  - Verify 6-tab Wayland layout (`Screen | Photos | Messages | Calls | Files | Device`) at `980px`, `Load More` call-log pagination, Contacts search dialer, and `use_markup=False` on caller names containing `&`/`<`.
  - Verify **Bluetooth connected** (`"BT Audio Connected"` → `"BT Audio Active"` during call) AND **Bluetooth disconnected** (`"Audio on phone"`, keypad DTMF disabled, Wi-Fi call control & call log still functional).
  - Verify live incoming call: single PhoneLink `GNotification` with **Answer / Decline** (dialer `CATEGORY_CALL` notification suppressed while ringing/active, missed-call notification still forwarded on decline/miss), global in-app banner, **Answer / Mute / Unmute / Hang Up**, bidirectional laptop mic/speaker SCO audio, `Codec` (mSBC vs CVSD), live in-call `SendTones` DTMF on an IVR (e.g., carrier menu), and clean return to normal Fedora desktop audio after hang-up.
  - Verify zero desktop GTK/Pango/Python warnings and zero crashes in `adb -s c8c4e99c logcat -b crash -d`.
- [ ] **Step 3: Update `PROGRESS.md` and commit.**
