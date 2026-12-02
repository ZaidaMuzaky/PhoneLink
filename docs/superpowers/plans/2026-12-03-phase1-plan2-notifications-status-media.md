# Phase 1, Plan 2: Notifications, Per-App Filter, Quick Toggles & Now Playing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement real-time phone notifications (sync, live posts, two-way dismiss, inline RemoteInput reply, native GNOME `GNotification` popups + Login Autostart), bi-directional per-app notification filtering, phone device status + DND/Ringer quick toggles, and Now Playing media controls between Fedora Workstation 45 and Xiaomi 12 HyperOS 3.

**Architecture:** Extends the Plan 1 canonical TLS 1.3 control channel (`docs/protocol.md` + `shared/test-vectors/control_frames.json`) with 12 typed Plan 2 control messages (`device_status`, `lock_state`, `quick_toggle`, `quick_toggle_state`, `media_metadata`, `media_action`, `notification_sync`, `notification_post`, `notification_dismiss`, `notification_reply`, `notification_apps`, `notification_filter_update`). On Fedora, `PhoneStateStore` manages validated state and icon caching (`<= 32 KiB` PNG decoded directly via `Gdk.Texture.new_from_bytes` without Pillow), feeding a new Libadwaita `MainWindow` (`OverlaySplitView` sidebar with `NowPlayingBar` + `NotificationList`, header quick toggles/status, `NotificationFilterDialog`, and clean Plan 3 `Screen` slot) plus `GnomeNotificationBridge` and `AutostartManager`. On Xiaomi 12, `ConnectionForegroundService` (`connectedDevice`) aggregates `DeviceStatusMonitor`, `QuickToggleController`, `MediaSessionBridge`, `NotificationFilterStore`, `AppCatalogProvider`, and `PhoneLinkNotificationListener` (`NotificationListenerService`).

**Tech Stack:**
- **Desktop (Fedora Workstation 45, Python 3.15+):** System RPMs only (`python3-gobject` GTK4 4.24 / Libadwaita 1.10 / `Gio.DBus`, `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`, `avahi-tools`). Zero `pip`/virtualenv, zero `dbus-next`, zero Pillow, zero Chromium/WebKit.
- **Android (Xiaomi 12 / HyperOS 3):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `AndroidKeyStore` ECDSA P-256 (zero BouncyCastle), `connectedDevice` foreground service (never `dataSync`), JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-01-phonelink-design.md`

---

## Global Constraints

- **Target Platforms:** Fedora Workstation 45 (GNOME / Wayland, `firewalld`, PipeWire) and Xiaomi 12 running HyperOS 3 (Android 15–16).
- **Zero Cost (\$0):** Pure open-source dependencies, system RPMs, and sideloaded `.apk`.
- **No Runtime ADB / Developer Options:** Temporary `adb install` and `adb logcat` are permitted strictly during development/testing; runtime apps have zero ADB dependency.
- **Desktop Dependencies:** Pure Fedora 45 system RPMs only. Zero `pip`/virtualenv, zero `dbus-next`, zero Pillow, zero Chromium/WebKit.
- **Android Background Rules:** `connectedDevice` foreground service only (never `dataSync`, which has Android 15's 6-hour daily cap). Dynamic `BroadcastReceiver`s must pass `ContextCompat.RECEIVER_NOT_EXPORTED`.
- **GNOME Wayland App Lifecycle:** Keep `application_id = "dev.phonelink.Desktop"`, `DBusActivatable=true`, `PairingWindow.set_hide_on_close(True)`, `MainWindow.set_hide_on_close(True)`, `self.hold()` in `do_startup()`, and `Ctrl+Q` to quit.
- **Protocol Single Source of Truth:** Every wire message and key must match `docs/protocol.md` and `shared/test-vectors/control_frames.json`, validated by both `desktop/` pytest and `android/` JUnit 4. Canonical wire JSON uses `separators=(",", ":")`, `ensure_ascii=False`, integers only, and envelope key order `v, id, type, ts, payload` (`MAX_FRAME_BYTES = 1_048_576`).
- **TDD Discipline:** Write failing tests first, verify failure, implement minimal passing code, verify pass, and commit.

## Review Focus

1. **Frame size budget (`<= 768_000` bytes, strictly under `MAX_FRAME_BYTES = 1_048_576`):** `notification_apps` enforces a per-icon cap (`<= 8_192` raw PNG bytes at 32×32) and total serialized frame budget (`<= 768_000` bytes — dropping icons on overflow entries while preserving all app entries); `notification_sync` caps at 100 items with `icon_png_b64 = ""`; `title <= 512` chars and `body <= 2048` chars.
2. **Zero GNOME `GNotification` storm on reconnect/filter-sync + safe D-Bus IDs:** `notification_sync` replaces the sidebar feed silently and withdraws vanished keys (zero popups); `notification_post` deduplicates identical `(key, title, body, post_time)` and emits a popup only for new/updated notifications; GNOME notification IDs use deterministic `phonelink-notif-<sha256(key)[:16]>`.
3. **Missing DND Access (`ACCESS_NOTIFICATION_POLICY`) safety:** Android `QuickToggleController` checks `isNotificationPolicyAccessGranted` and catches `SecurityException` for DND and silent ringer transitions, returning `quick_toggle_state(applied=false, reason="missing_dnd_access", ...)` with actual state; Desktop reverts toggle state and surfaces an actionable error banner without echo loops.
4. **No self-mirroring, group-summary noise, or dismiss echo loops:** Android unconditionally blocks `dev.phonelink.companion` in `NotificationFilterPolicy`; `NotificationMapper` skips `FLAG_GROUP_SUMMARY`, non-clearable ongoing items (`ongoing && !clearable`), and blank title+body; dismissing an absent key is an idempotent no-op on both sides; `NotificationBridge` tracks `forwardedKeys` so filtered or desktop-dismissed notifications never bounce `notification_dismiss`.
5. **Corrupt icon PNG safety & disconnected send resilience:** Invalid base64, non-PNG bytes, or `> 32_768` byte icons are rejected safely in `PhoneStateStore`; sending controls while disconnected never crashes or leaves unhandled `Future` exceptions.

---

## File Structure

```text
PhoneLink/
├── docs/
│   ├── protocol.md                                  # Modify: add Section 3b (12 Plan 2 schemas)
│   └── superpowers/plans/
│       └── 2026-12-03-phase1-plan2-notifications-status-media.md
├── shared/test-vectors/control_frames.json          # Modify: 7 Plan 1 + 12 Plan 2 vectors (19 total)
├── desktop/
│   ├── phonelink/
│   │   ├── app.py                                   # Modify: MainWindow, actions, Plan 2 dispatch
│   │   ├── net/server.py                            # Modify: Plan 2 DEFAULT_CAPABILITIES
│   │   ├── state/
│   │   │   ├── __init__.py                          # Create
│   │   │   ├── models.py                            # Create: dataclasses, parsers, builders
│   │   │   └── store.py                             # Create: PhoneStateStore + icon cache
│   │   ├── desktop_integration/
│   │   │   ├── __init__.py                          # Create
│   │   │   ├── notifications.py                     # Create: GnomeNotificationBridge
│   │   │   └── autostart.py                         # Create: AutostartManager
│   │   └── ui/
│   │       ├── helpers.py                           # Create: icon/time helpers + PNG->Gdk.Texture
│   │       ├── now_playing.py                       # Create: NowPlayingBar(Gtk.Revealer)
│   │       ├── notification_list.py                 # Create: NotificationList(Gtk.Box)
│   │       ├── filter_dialog.py                     # Create: NotificationFilterDialog(Adw.Dialog)
│   │       └── main_window.py                       # Create: MainWindow(Adw.ApplicationWindow)
│   └── tests/
│       ├── test_vectors.py                          # Modify: assert 19 valid vectors
│       ├── test_plan2_models.py                     # Create
│       ├── test_state_store.py                      # Create
│       ├── test_desktop_integration.py              # Create
│       ├── test_ui_widgets.py                       # Create
│       └── test_app_plan2.py                        # Create
└── android/app/src/
    ├── main/
    │   ├── AndroidManifest.xml                      # Modify: ACCESS_WIFI_STATE + Listener service
    │   └── java/dev/phonelink/companion/
    │       ├── MainActivity.kt                      # Modify: NotificationFilterScreen navigation
    │       ├── protocol/
    │       │   ├── Messages.kt                      # Modify: 12 MessageTypes + capabilities
    │       │   └── Plan2Messages.kt                 # Create: Plan 2 payloads + canonical JSON
    │       ├── device/
    │       │   ├── DeviceStatusMonitor.kt           # Create: battery, Wi-Fi, DND, ringer, lock
    │       │   └── QuickToggleController.kt         # Create: DND/ringer handler + access check
    │       ├── media/
    │       │   └── MediaSessionBridge.kt            # Create: MediaSessionManager + transportControls
    │       ├── notifications/
    │       │   ├── NotificationFilterStore.kt       # Create: SharedPrefs filter + policy
    │       │   ├── AppCatalogProvider.kt            # Create: launcher apps + 32x32 PNG budget
    │       │   ├── NotificationMapper.kt            # Create: filter/truncation/dedup/sync cap
    │       │   └── PhoneLinkNotificationListener.kt # Create: NotificationListenerService + bridge
    │       ├── service/
    │       │   └── ConnectionForegroundService.kt   # Modify: full Plan 2 reactive wiring
    │       └── ui/
    │           ├── PermissionChecker.kt             # Modify: Notification Access check/settings
    │           ├── OnboardingScreen.kt              # Modify: Live Notification Access card
    │           └── NotificationFilterScreen.kt      # Create: Compose per-app filter screen
    └── test/java/dev/phonelink/companion/
        ├── FrameCodecTest.kt                        # Modify: assert 19 valid vectors
        ├── Plan2MessagesTest.kt                     # Create
        ├── DeviceStatusAndToggleTest.kt             # Create
        ├── MediaStateMapperTest.kt                  # Create
        ├── NotificationFilterAndMapperTest.kt       # Create
        └── PermissionCheckerTest.kt                 # Modify: NOTIFICATION_ACCESS coverage
```

---

## Tasks

### Task 1: Wire Protocol v1 Plan 2 Extensions, Shared Test Vectors & Typed Models (Desktop + Android)

**Files:**
- Modify: `docs/protocol.md`
- Modify: `shared/test-vectors/control_frames.json`
- Modify: `desktop/tests/test_vectors.py`
- Create: `desktop/phonelink/state/__init__.py`
- Create: `desktop/phonelink/state/models.py`
- Create: `desktop/tests/test_plan2_models.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Plan2Messages.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/Plan2MessagesTest.kt`

**Interfaces:**
- Produces (Desktop): `DeviceStatus`, `LockState`, `QuickToggleResult`, `MediaMetadata`, `NotificationItem`, `AppFilterEntry`, `NotificationFilterState`; constants `MAX_TITLE_CHARS = 512`, `MAX_BODY_CHARS = 2048`, `MAX_ICON_PNG_BYTES = 32_768`, `PLAN2_MESSAGE_TYPES`, `RINGER_MODES`, `PLAYBACK_STATES`, `MEDIA_ACTIONS`, `TOGGLE_TARGETS`, `TOGGLE_REASONS`; parsers `parse_*`; builders `build_quick_toggle(target, value)`, `build_media_action(action, package_name="")`, `build_notification_dismiss(key, source="desktop")`, `build_notification_reply(key, text)`, `build_notification_filter_update(default_allow, overrides)`.
- Produces (Android): `MessageTypes` constants for all 12 Plan 2 types; `makeHello` default capabilities `["notifications", "device_status", "quick_toggles", "media", "screen"]`; `DeviceStatusPayload`, `LockStatePayload`, `QuickTogglePayload`, `QuickToggleStatePayload`, `MediaMetadataPayload` (`INACTIVE`), `MediaActionPayload`, `NotificationItemPayload`, `NotificationSyncPayload`, `NotificationPostPayload`, `NotificationDismissPayload`, `NotificationReplyPayload`, `AppFilterEntryPayload`, `NotificationAppsPayload`, `NotificationFilterUpdatePayload` with `toJsonObject()`, `toEnvelope()`, and `fromJsonObject()`.

- [ ] **Step 1: Update `docs/protocol.md` and `shared/test-vectors/control_frames.json`**
  - Update `docs/protocol.md` status to `Active (Phase 1, Plan 2)` and add Section 3b documenting all 12 Plan 2 message payloads (`device_status`, `lock_state`, `quick_toggle`, `quick_toggle_state`, `media_metadata`, `media_action`, `notification_sync`, `notification_post`, `notification_dismiss`, `notification_reply`, `notification_apps`, `notification_filter_update`), enums, size caps, and echo/DND-access rules; leave only Plan 3 Screen Mirroring messages in Section 7.
  - Append 12 Plan 2 valid test vectors (preserving all 7 Plan 1 vectors untouched, total 19) with non-ASCII UTF-8 strings (`Home · 5GHz`, `夜に駆ける`, `🍜`) and exact canonical `frame_hex`.
- [ ] **Step 2: Write failing tests first**
  - Update `desktop/tests/test_vectors.py` (expect 19 vectors + all 12 Plan 2 types) and write `desktop/tests/test_plan2_models.py`.
  - Update `FrameCodecTest.kt` (expect 19 vectors) and write `Plan2MessagesTest.kt`.
  - Run `cd desktop && python3 -m pytest tests/test_vectors.py tests/test_plan2_models.py -v` and verify FAIL (`ModuleNotFoundError` / count mismatch).
- [ ] **Step 3: Implement `desktop/phonelink/state/models.py`, `Messages.kt`, and `Plan2Messages.kt`**
  - Implement all dataclasses, parsers, builders (alphabetically sorted `overrides` keys in `notification_filter_update`), and Kotlin payload serialization/deserialization matching exact key order and canonical JSON.
- [ ] **Step 4: Run full desktop + Android unit test suites**
  - Run: `cd desktop && python3 -m pytest -v` → Expected: PASS.
  - Run: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat: define Plan 2 wire protocol, shared vectors, and Desktop/Android models`

---

### Task 2: Desktop `PhoneStateStore`, GNOME `GNotification` Bridge & Login Autostart

**Files:**
- Create: `desktop/phonelink/state/store.py`
- Create: `desktop/phonelink/desktop_integration/__init__.py`
- Create: `desktop/phonelink/desktop_integration/notifications.py`
- Create: `desktop/phonelink/desktop_integration/autostart.py`
- Create: `desktop/tests/test_state_store.py`
- Create: `desktop/tests/test_desktop_integration.py`

**Interfaces:**
- Consumes: Task 1 `desktop/phonelink/state/models.py`.
- Produces:
  - `StoreEvents` and `PhoneStateStore` (`apply_message`, `get_icon_png`, `dismiss_local`, `clear_all_local`, `set_filter_local`, `on_disconnected`, `subscribe`).
  - `notification_dbus_id(key: str) -> str` and `GnomeNotificationBridge(app: Gio.Application)` (`send`, `withdraw`, `withdraw_many`).
  - `AutostartManager(autostart_dir: Path | None = None, exec_path: str | None = None)` (`entry_path`, `is_enabled`, `set_enabled`).

- [ ] **Step 1: Write failing tests in `test_state_store.py` and `test_desktop_integration.py`**
  - Assert `notification_sync` produces `popup_notification is None` and withdraws vanished keys; `notification_post` deduplicates identical `(key, title, body, post_time)`; `quick_toggle_state(applied=False)` sets `toggle_error` and reverts state to actual phone values; `notification_dismiss` is idempotent; invalid base64 / non-PNG / `> 32_768`-byte icons are ignored safely; `notification_dbus_id` hashes keys deterministically to `phonelink-notif-<hex16>`; `AutostartManager` creates a `.desktop` file validated by `desktop-file-validate`.
- [ ] **Step 2: Run tests to verify failure**
  - Run: `cd desktop && python3 -m pytest tests/test_state_store.py tests/test_desktop_integration.py -v` → Expected: FAIL.
- [ ] **Step 3: Implement `store.py`, `notifications.py`, and `autostart.py`**
- [ ] **Step 4: Run tests to verify pass**
  - Run: `cd desktop && python3 -m pytest -v` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(desktop): add PhoneStateStore, GNOME GNotification bridge, and autostart manager`

---

### Task 3: Desktop GTK4 / Libadwaita `MainWindow`, `NowPlayingBar`, `NotificationList` & `NotificationFilterDialog`

**Files:**
- Create: `desktop/phonelink/ui/helpers.py`
- Create: `desktop/phonelink/ui/now_playing.py`
- Create: `desktop/phonelink/ui/notification_list.py`
- Create: `desktop/phonelink/ui/filter_dialog.py`
- Create: `desktop/phonelink/ui/main_window.py`
- Create: `desktop/tests/test_ui_widgets.py`

**Interfaces:**
- Consumes: Task 1 `models.py` types.
- Produces: `helpers.py` (`battery_icon_name`, `wifi_icon_name`, `ringer_icon_name`, `ringer_label`, `next_ringer_mode`, `format_timestamp_ms`, `png_bytes_to_texture`), `NowPlayingBar`, `NotificationList` (with `focus_reply(key)` and draft preservation across sync refreshes), `NotificationFilterDialog` (with `_updating` guard and search filter), `MainWindow(Adw.ApplicationWindow)` (with `set_hide_on_close(True)`, header bar status/DND/Ringer controls, `_updating` guard against signal echo, inline error `Adw.Banner`, `Adw.ToastOverlay`, `Adw.OverlaySplitView` + `Adw.ViewStack` `Screen` & `Device` tabs).

- [ ] **Step 1: Write failing tests in `desktop/tests/test_ui_widgets.py`**
  - Test pure helpers unconditionally (`battery_icon_name`, `wifi_icon_name`, `next_ringer_mode`, `format_timestamp_ms`, `png_bytes_to_texture` returning `None` on invalid PNG bytes).
  - Under `Gtk.init_check()`, test `NowPlayingBar`, `NotificationList` (including draft text preservation and `focus_reply`), `NotificationFilterDialog` (programmatic `update_filter_state` does not emit `on_update`), and `MainWindow` (`get_hide_on_close() == True`, DND toggle `_updating` guard does not emit `on_quick_toggle`, lock-state label updates).
- [ ] **Step 2: Run tests to verify failure**
  - Run: `cd desktop && python3 -m pytest tests/test_ui_widgets.py -v` → Expected: FAIL.
- [ ] **Step 3: Implement `helpers.py`, `now_playing.py`, `notification_list.py`, `filter_dialog.py`, and `main_window.py`**
- [ ] **Step 4: Run tests to verify pass**
  - Run: `cd desktop && python3 -m pytest -v` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(desktop): add Libadwaita MainWindow, NowPlayingBar, NotificationList, and FilterDialog`

---

### Task 4: Android `DeviceStatusMonitor`, `QuickToggleController` & `MediaSessionBridge`

**Files:**
- Create: `android/app/src/main/java/dev/phonelink/companion/device/DeviceStatusMonitor.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/device/QuickToggleController.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/media/MediaSessionBridge.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/DeviceStatusAndToggleTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/MediaStateMapperTest.kt`

**Interfaces:**
- Consumes: Task 1 `Plan2Messages.kt` payloads.
- Produces: `DeviceStatusMapper`, `DeviceStatusMonitor(context)`, `SystemToggleAdapter`, `AndroidSystemToggleAdapter(context)`, `QuickToggleController(adapter)`, `MediaSessionCandidate`, `MediaStateMapper`, `MediaSessionBridge(context, listenerComponent)`.

- [ ] **Step 1: Write failing unit tests in `DeviceStatusAndToggleTest.kt` and `MediaStateMapperTest.kt`**
  - Test `DeviceStatusMapper` battery/RSSI/SSID sanitization/ringer/DND mappings.
  - Test `QuickToggleController` missing DND access handling for both `target="dnd"` and `target="ringer", value="silent"` / leaving silent (`applied=false, reason="missing_dnd_access"`), plus `SecurityException` safety and unsupported values.
  - Test `MediaStateMapper` priority selection (playing > buffering > paused > first non-blank), `INACTIVE` fallback, capability bitmasks, and `play_pause` resolution.
- [ ] **Step 2: Run unit tests to verify failure**
  - Run: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest` → Expected: FAIL (compile error).
- [ ] **Step 3: Implement `DeviceStatusMonitor.kt`, `QuickToggleController.kt`, and `MediaSessionBridge.kt`**
  - Use `ContextCompat.registerReceiver(..., ContextCompat.RECEIVER_NOT_EXPORTED)` for dynamic receivers; wrap unregister/callback calls cleanly.
- [ ] **Step 4: Run unit tests to verify pass**
  - Run: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(android): add DeviceStatusMonitor, QuickToggleController, and MediaSessionBridge`

---

### Task 5: Android `NotificationFilterStore`, `AppCatalogProvider`, `NotificationMapper` & `PhoneLinkNotificationListener`

**Files:**
- Create: `android/app/src/main/java/dev/phonelink/companion/notifications/NotificationFilterStore.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/notifications/AppCatalogProvider.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/notifications/NotificationMapper.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/notifications/PhoneLinkNotificationListener.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/NotificationFilterAndMapperTest.kt`

**Interfaces:**
- Consumes: Task 1 `Plan2Messages.kt` + `FrameCodec`.
- Produces: `NotificationFilterPolicy`, `NotificationFilterStore(context)`, `buildBoundedNotificationAppsPayload(...)`, `AppCatalogProvider(context)`, `RawNotificationData`, `NotificationMapper`, `NotificationBridgeEvent`, `NotificationBridge`, `PhoneLinkNotificationListener`.

- [ ] **Step 1: Write failing unit tests in `NotificationFilterAndMapperTest.kt`**
  - Verify `dev.phonelink.companion` is unconditionally blocked even when `defaultAllow=true` or listed in `overrides`.
  - Verify group summaries, non-clearable ongoing items, and empty title+body notifications are excluded; `title <= 512` and `body <= 2048` truncation; duplicate `(key, title, body, postTime)` check; `buildSyncList` cap at 100 with `iconPngB64 == ""`.
  - Verify `buildBoundedNotificationAppsPayload` with 250 synthetic apps each carrying a 6 KiB icon keeps serialized `FrameCodec.encode(...)` `<= 768_000` bytes (`< 1_048_576`) while keeping all 250 entries.
- [ ] **Step 2: Run unit tests to verify failure**
  - Run: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest` → Expected: FAIL.
- [ ] **Step 3: Implement `NotificationFilterStore.kt`, `AppCatalogProvider.kt`, `NotificationMapper.kt`, and `PhoneLinkNotificationListener.kt`**
- [ ] **Step 4: Run unit tests to verify pass**
  - Run: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(android): add notification filter store, bounded app catalog, mapper, and listener`

---

### Task 6: Desktop End-to-End Plan 2 Application Wiring (`PhoneLinkApp` + `ControlServer` Capabilities)

**Files:**
- Modify: `desktop/phonelink/net/server.py`
- Modify: `desktop/phonelink/app.py`
- Create: `desktop/tests/test_app_plan2.py`

**Interfaces:**
- Consumes: Tasks 1–3 (`models.py`, `store.py`, `notifications.py`, `autostart.py`, `main_window.py`).
- Produces: Wired `PhoneLinkApp` (`MainWindow` primary window, lazy `PairingWindow`, `Gio.SimpleAction`s `pair`/`notification-filter`/`autostart`/`dismiss-notification`/`reply-notification`/`focus-notification`/`quit`, thread-safe `GLib.idle_add` Plan 2 dispatch, `send_control_safe` swallowing disconnected errors cleanly) and updated `DEFAULT_CAPABILITIES` in `server.py`.

- [ ] **Step 1: Write failing tests in `desktop/tests/test_app_plan2.py`**
  - Test `PhoneLinkApp` handling of `device_status`, `lock_state`, `media_metadata`, `notification_sync` (no popup), `notification_post` (popup + dedup), `notification_dismiss`, `quick_toggle_state` failure banner, `send_control_safe` when disconnected, `AutostartManager` action toggle, and real local TLS 1.3 `ControlServer` Plan 2 message round-trip.
- [ ] **Step 2: Run tests to verify failure**
  - Run: `cd desktop && python3 -m pytest tests/test_app_plan2.py -v` → Expected: FAIL.
- [ ] **Step 3: Update `desktop/phonelink/net/server.py` and `desktop/phonelink/app.py`**
- [ ] **Step 4: Run full desktop pytest suite + `.desktop` validation**
  - Run: `cd desktop && python3 -m pytest -v && desktop-file-validate data/dev.phonelink.Desktop.desktop` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(desktop): wire PhoneLinkApp to MainWindow, PhoneStateStore, GNOME notifications, and autostart`

---

### Task 7: Android Manifest, `ConnectionForegroundService`, Onboarding Notification Access & `NotificationFilterScreen` Wiring

**Files:**
- Modify: `android/app/src/main/AndroidManifest.xml`
- Modify: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/PermissionChecker.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/OnboardingScreen.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/NotificationFilterScreen.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/PermissionCheckerTest.kt`

**Interfaces:**
- Consumes: Tasks 1, 4, 5.
- Produces: Live Notification Access onboarding step, `PhoneLinkNotificationListener` manifest binding + `ACCESS_WIFI_STATE`, `ConnectionForegroundService` reactive Plan 2 sync & command execution, and `NotificationFilterScreen` reachable from `DashboardScreen`.

- [ ] **Step 1: Update `PermissionCheckerTest.kt` first**
  - Add `notificationAccess` parameter to existing `OnboardingStatus` checks and assert `OnboardingStep.NOTIFICATION_ACCESS` appears in `missingSteps()` when denied without blocking `isReadyForPhase1Pairing()`.
- [ ] **Step 2: Run Android tests to verify failure**
  - Run: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest` → Expected: FAIL.
- [ ] **Step 3: Update `AndroidManifest.xml`, `ConnectionForegroundService.kt`, `PermissionChecker.kt`, `OnboardingScreen.kt`, `NotificationFilterScreen.kt`, and `MainActivity.kt`**
- [ ] **Step 4: Run Android unit tests and assemble Debug APK**
  - Run: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest assembleDebug` → Expected: `BUILD SUCCESSFUL`, all tests PASS, APK generated at `android/app/build/outputs/apk/debug/app-debug.apk`.
- [ ] **Step 5: Commit**
  - `feat(android): wire Plan 2 service sync, notification access onboarding, and per-app filter UI`

---

### Task 8: End-to-End Real-Hardware Verification (Fedora Workstation 45 + Xiaomi 12 HyperOS 3)

**Files:**
- Modify: `PROGRESS.md` (after user verifies hardware tests)

- [ ] **Step 1: Re-run `./scripts/setup-fedora.sh` if launcher files or firewall changed, launch Desktop (`phonelink-desktop` or GNOME Dash), and sideload updated `android/app/build/outputs/apk/debug/app-debug.apk` to Xiaomi 12**
- [ ] **Step 2: Verify Xiaomi 12 Onboarding & Notification Access**
  - Confirm `Allow Restricted Settings` (App Info → ⋮), then grant **Notification Access** and **Do Not Disturb Access**. Verify live badges turn green in Onboarding.
- [ ] **Step 3: Verify Device Status, Lock State & Quick Toggles**
  - Confirm Fedora header shows live battery %, charging icon, Wi-Fi SSID/signal bars, and `Screen` tab updates when locking/unlocking Xiaomi 12.
  - Toggle DND and cycle Ringer (`Normal` → `Vibrate` → `Silent`) from Fedora; verify actual phone state changes (and verify clear error banner if DND Access is temporarily revoked).
- [ ] **Step 4: Verify Notifications, Two-Way Dismiss, Inline Reply & Native GNOME Integration**
  - Confirm active notifications sync silently on connect (zero popup storm); incoming new notification triggers both sidebar card and native GNOME `GNotification` banner; dismissing on either side dismisses on the other; replying inline from sidebar or GNOME `Reply` action sends the reply on Android.
- [ ] **Step 5: Verify Per-App Notification Filter (Two-Way) & Now Playing Media Controls**
  - Toggle an app off in Fedora `Notification Filter…` dialog → verify switch updates in Android `Notification Filter` screen and new notifications from that app are suppressed; toggle back on from Android → verify sync back to Fedora.
  - Play music/video on Xiaomi 12 → verify `NowPlayingBar` reveals with title/artist and Play/Pause/Next/Previous control playback on the phone.
- [ ] **Step 6: Verify Login Autostart Toggle**
  - Toggle **Start Automatically on Login** in Fedora app menu and verify `~/.config/autostart/dev.phonelink.Desktop.desktop` appears/disappears cleanly.
