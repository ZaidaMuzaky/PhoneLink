# PhoneLink Progress Tracker

**Active Phase:** Phase 1 — Plan 2 (Notifications, Per-App Filter, Quick Toggles & Now Playing)  
**Branch:** `feat/phase1-plan2`

## Plan 1 Tasks Checklist (Tasks 0–7 — Complete)

- [x] **Task 0–7:** Foundation, protocol v1, shared test vectors, TLS 1.3 + mTLS pairing (QR + both-side SAS), Avahi/NSD discovery, `PrepareForSleep` recovery, GTK4/GNOME D-Bus desktop pairing app, Android `connectedDevice` FGS + `BootReceiver` + HyperOS 3 onboarding, and real-hardware verification on Fedora Workstation 45 + Xiaomi 12 HyperOS 3 (`main`, `d20e07c`).

## Plan 2 Tasks Checklist (Tasks 1–8)

- [x] **Task 1: Wire Protocol v1 Plan 2 Extensions, Shared Test Vectors & Typed Models** (`55b364b`)
  - Updated `docs/protocol.md` (Section 3b: 12 Plan 2 message types, budgets, echo/DND rules) and `shared/test-vectors/control_frames.json` (19 valid vectors total: 7 Plan 1 + 12 Plan 2).
  - Created `desktop/phonelink/state/models.py`, `desktop/phonelink/state/__init__.py`, `desktop/tests/test_plan2_models.py`, `android/app/src/main/java/dev/phonelink/companion/protocol/Plan2Messages.kt`, and `android/app/src/test/java/dev/phonelink/companion/Plan2MessagesTest.kt`; updated `Messages.kt`, `test_vectors.py`, and `FrameCodecTest.kt`.
- [x] **Task 2: Desktop `PhoneStateStore`, GNOME `GNotification` Bridge & Login Autostart** (`54e8761`)
  - Created `desktop/phonelink/state/store.py`, `desktop/phonelink/desktop_integration/__init__.py`, `desktop/phonelink/desktop_integration/notifications.py`, `desktop/phonelink/desktop_integration/autostart.py`, `desktop/tests/test_state_store.py`, and `desktop/tests/test_desktop_integration.py`.
- [x] **Task 3: Desktop GTK4 / Libadwaita `MainWindow`, `NowPlayingBar`, `NotificationList` & `NotificationFilterDialog`** (`3414a10`)
  - Created `desktop/phonelink/ui/helpers.py`, `desktop/phonelink/ui/now_playing.py`, `desktop/phonelink/ui/notification_list.py`, `desktop/phonelink/ui/filter_dialog.py`, `desktop/phonelink/ui/main_window.py`, and `desktop/tests/test_ui_widgets.py`.
- [x] **Task 4: Android `DeviceStatusMonitor`, `QuickToggleController` & `MediaSessionBridge`** (`5779bd5`)
  - Created `DeviceStatusMonitor.kt`, `QuickToggleController.kt`, `MediaSessionBridge.kt`, `DeviceStatusAndToggleTest.kt`, and `MediaStateMapperTest.kt`.
- [x] **Task 5: Android `NotificationFilterStore`, `AppCatalogProvider`, `NotificationMapper` & `PhoneLinkNotificationListener`** (`6fc6d8c`)
  - Created `NotificationFilterStore.kt`, `AppCatalogProvider.kt`, `NotificationMapper.kt`, `PhoneLinkNotificationListener.kt`, and `NotificationFilterAndMapperTest.kt`.
- [x] **Task 6: Desktop End-to-End Plan 2 Application Wiring** (`d5963cc`)
  - Updated `desktop/phonelink/net/server.py` (`DEFAULT_CAPABILITIES`) and `desktop/phonelink/app.py` (`MainWindow`, lazy `PairingWindow`, `Gio.SimpleAction`s, `GLib.idle_add` dispatch, `send_control_safe`, disconnect cleanup); added `desktop/tests/test_app_plan2.py`.
  - Tests verified on Wayland: `python3 -m pytest -c desktop/pyproject.toml desktop/tests -v` → `71 passed` (0 skipped); `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop` → exit `0`.
- [x] **Task 7: Android Manifest, `ConnectionForegroundService`, Onboarding Notification Access & `NotificationFilterScreen` Wiring** (`c8f5f54`)
  - Updated `AndroidManifest.xml`, `ConnectionForegroundService.kt`, `PermissionChecker.kt`, `OnboardingScreen.kt`, `MainActivity.kt`, `PermissionCheckerTest.kt`; created `NotificationFilterScreen.kt`.
  - Tests & APK verified on host: `./android/gradlew -p android -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest assembleDebug` → `BUILD SUCCESSFUL`, `36 passed, 0 skipped, 0 failures, 0 errors`, `android/app/build/outputs/apk/debug/app-debug.apk` (27 MB) built cleanly.
- [x] **Task 8: End-to-End Real-Hardware Verification (Fedora Workstation 45 + Xiaomi 12 HyperOS 3)**
  - Live-verified on **Fedora Workstation 45** (`192.168.1.16:54870`) + **Xiaomi 12 HyperOS 3 (`2201123G`, ADB `c8c4e99c`, `192.168.1.3`)**:
    - QR pairing key migration (`f441c3943a09a8a6...` pinned to `42c92e77f6ad3fe9...`), mTLS 1.3 handshake, and Plan 2 `hello` negotiation.
    - Live `device_status` (`battery_pct=50`, charging, Wi-Fi `signal=4`, `dnd_enabled=false`, `ringer_mode=vibrate`, `dnd_access=true`) and `lock_state` (`locked=false`, `screen_on=true`).
    - Silent `notification_sync` (`10` active notifications, `0` GNOME sync popups) and `159`-app `notification_apps` catalog with `159` 32×32 PNG icons.
    - Live `notification_post` (`PhoneLink Hardware Test`) -> GNOME `GNotification` raised -> two-way `notification_dismiss` verified removed from Xiaomi 12 (`removed_from_phone=true`).
    - Bidirectional `quick_toggle` (`dnd` on/off + restore, `ringer` normal/vibrate + restore) with baseline `zen_mode=0` and `Ringer mode=VIBRATE` restored.
    - Live `notification_filter_update` round-trip (`com.cloudflare.onedotonedotonedotone` toggled `false` and restored) confirmed via echoed `notification_apps`.
    - Desktop `app.autostart` toggle validated with `desktop-file-validate` (exit `0`) and restored.
    - Visual inspection passed for GTK4 `MainWindow`, `NotificationFilterDialog`, and Android `DashboardScreen`, `NotificationFilterScreen`, and `OnboardingScreen`; zero crashes in `adb logcat -b crash -d`.
  - Automated test suites after final real-hardware fixes (`6a09896`, `e510bb2`):
    - Desktop (Wayland): `python3 -m pytest -c desktop/pyproject.toml desktop/tests -v` → **73 passed, 0 skipped**; `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop` → exit `0`.
    - Android: `./android/gradlew -p android -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest assembleDebug` → **39 passed, 0 skipped, 0 failures, 0 errors**.
  - Optional manual-only checks not triggered during automated probe: live messaging app `RemoteInput` inline reply send (UI reply entry rendered cleanly on `can_reply=true` notification) and live music playback `media_metadata` / `media_action` (`media_metadata.active` was `false` during probe).

## Real-Hardware Verification Status
- **Fedora Workstation 45:** Plan 1 & Plan 2 verified live (`73 passed` Wayland pytest, `desktop-file-validate` exit `0`, live `PhoneLinkApp` probe + GTK4 PNG snapshots).
- **Xiaomi 12 (HyperOS 3):** Plan 1 & Plan 2 verified live (`39 passed` unit tests, `e510bb2` debug APK sideloaded cleanly, live mTLS 1.3 + Plan 2 protocol & UI screens verified).

## Key Decisions & Gotchas
- **APK Size & Bandwidth Budget:** `notification_apps` caps 32×32 PNG icons at `<= 8_192` raw bytes and enforces a `<= 768_000`-byte total frame budget (dropping overflow icons while keeping every app entry); `notification_sync` caps at `100` items with empty `icon_png_b64`.
- **Android Base64 in JVM Tests:** `android.util.Base64` stubs to `null` under `unitTests.isReturnDefaultValues = true`; pure JVM-tested Android classes use `java.util.Base64` (`minSdk = 31 >= 26`).
- **GTK4 Signal Echo & PNG Safety:** Programmatic updates to `Gtk.ToggleButton` and `Adw.SwitchRow` are guarded with `_updating` flags; PNG icons are validated (`\x89PNG\r\n\x1a\n` and `<= 32_768` bytes) and decoded directly via `Gdk.Texture.new_from_bytes` / `Gio.BytesIcon` (zero Pillow).
- **Android 14/15 Receivers & DND Policy:** Dynamic `BroadcastReceiver`s register with `ContextCompat.RECEIVER_NOT_EXPORTED`; toggling DND or switching to/from Silent mode checks `isNotificationPolicyAccessGranted` and catches `SecurityException`, surfacing an actionable desktop banner on `missing_dnd_access`.
- **`DiscoveryClient` `NsdManager` `safeExecutor`:** Shutting down a per-call executor inside `awaitClose` caused `RejectedExecutionException` on `ConnectivityThread` when Android 15 dispatched `onServiceInfoCallbackUnregistered`; fixed with a long-lived daemon single-thread executor wrapper (`ff6f125`).
- **`IdentityStore` `KeyProperties.DIGEST_NONE`:** Android 15 KeyStore2 requires `DIGEST_NONE` on ECDSA P-256 keys for TLS 1.3 `NONEwithECDSA` client-auth signing (`CertificateVerify`); `IdentityStore` specifies `DIGEST_NONE` and rotates legacy keys lacking it via `KeyInfo` (`ff6f125`).
- **GTK4 `use_markup=False`:** `Adw.ActionRow`, `Adw.SwitchRow`, and `Adw.PreferencesGroup` must disable Pango markup so `&`/`<` in titles or dynamic Android app names/SSIDs never trigger GTK warnings or blank labels (`ff6f125`).
- **OpenSSL 4.0.3 `VERIFY_X509_PARTIAL_CHAIN`:** `ControlServer._build_ssl_context()` enables `ssl.VERIFY_X509_PARTIAL_CHAIN` so OpenSSL 4.x matches multiple pinned `AndroidKeyStore` self-signed leaf certs sharing `CN=PhoneLink Android Client` without extensions, while preserving exact SHA-256 pinning (`6a09896`).
- **Fast `ControlServer.stop()` (Python 3.13+):** `ControlServer.stop()` closes listening sockets and active clients (`close_clients()` + `await reset_connections()`) before `await self._server.wait_closed()`, preventing 5s shutdown hangs (`e510bb2`).
- **`NotificationListenerService.requestRebind` & HyperOS 3 `AutoStartManagerService` (`MIUIOP(10008)`):** `NotificationBridge.requestRebindIfNeeded` invokes `NotificationListenerService.requestRebind(...)` on service/activity startup (`e510bb2`). On Xiaomi HyperOS 3, `AutoStartManagerService` rejects listener binding on cold-start or APK updates unless **HyperOS Background Autostart** (`MIUIOP(10008)`) is enabled via **HyperOS Setup Checklist → Background Autostart**.

## Next Task
- **Phase 1, Plan 3:** Implement Screen Mirroring & Remote Control (`screen_start`, `screen_stop`, `screen_config`, `request_keyframe`, `input_event`, binary H.264 media channel with `MediaCodec` + GStreamer `openh264dec` / GTK4 `Gtk.Video`, and Android `AccessibilityService` input injection).
