# PhoneLink Progress Tracker

**Active Phase:** Phase 1 — Plan 3 (Screen Mirroring & Remote Control)  
**Branch:** `feat/phase1-plan3`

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

## Plan 3 Tasks Checklist (Tasks 1–8)

- [x] **Task 1: Wire Protocol v1 Plan 3 Extensions, Shared Test Vectors & Typed Models / Media Codecs** (`146cb79`)
  - Updated `docs/protocol.md` (Section 3c: `screen_start`, `screen_stop`, `screen_config`, `request_keyframe`, `input_event`; Section 6 active binary framing `MAX_MEDIA_FRAME_BYTES = 4_194_304`, `min_len = 10`, reserved flag mask `0x03`).
  - Extended `shared/test-vectors/control_frames.json` (`19` → `28` valid vectors) and created `shared/test-vectors/media_frames.json` (`3` valid + invalid lengths/flags).
  - Added `desktop/phonelink/protocol/media_framing.py`, Plan 3 dataclasses/parsers/builders in `desktop/phonelink/state/models.py`, `MessageTypes` in `Messages.kt`, `Plan3Messages.kt`, `MediaFrameCodec.kt`, and parity tests (`test_vectors.py`, `test_plan3_protocol.py`, `FrameCodecTest.kt`, `Plan3MessagesTest.kt`, `MediaFrameCodecTest.kt`).
- [x] **Task 2: Desktop `ControlServer` Media Channel Routing & GStreamer `VideoPipeline`** (`d91bdf7`, fix `6bea988`)
  - Extended `desktop/phonelink/net/server.py` with isolated `channel="media"` binary framing callbacks (`on_media_frame`, `on_media_connection_change`, `media_idle_timeout`) and `close_media_connections()`.
  - Added `desktop/phonelink/media/video_pipeline.py` (`H264StreamGate`, `select_h264_decoder_name`, lazy-`gi` GStreamer `VideoPipeline` with `vah264dec` → `openh264dec` fallback and stale-bus guard) plus `test_media_channel.py` and `test_video_pipeline.py`.
- [x] **Task 3: Desktop `screen_input.py`, GTK4 `ScreenView` & `MainWindow` Screen Tab** (`036fef2`, fix `6e64f87`)
  - Added pure-Python `desktop/phonelink/ui/screen_input.py` (`CONTAIN` letterboxing, integer `0..10000` coords, tap/swipe/scroll/key translators), `desktop/phonelink/ui/screen_view.py`, lazy `__getattr__` in `desktop/phonelink/ui/__init__.py`, and integrated `ScreenView` + `close-request` hide hook into `main_window.py`.
  - Added `test_screen_input.py` (subprocess `gi`-isolation check) and extended `test_ui_widgets.py` (fixed GTK4 `close-request` assertion).
- [x] **Task 4: Android `ScreenEncoderConfig`, `ScreenSessionBridge`, `MediaClient`, `ScreenCaptureActivity` & `ScreenCaptureForegroundService`** (`e6c9c8b`, fix `80a965d`)
  - Extracted shared internal mTLS 1.3 helpers from `ControlClient.kt` for reuse by `MediaClient.kt` (`tcpNoDelay = true`, bounded config-preserving queue).
  - Added `ScreenEncoderConfig.kt` (16px-aligned sizing, `KEY_MAX_B_FRAMES = 0`, Constrained Baseline → Baseline fallback), `ScreenSessionBridge.kt`, `ScreenCaptureActivity.kt` (`createConfigForDefaultDisplay()` on API 34+), `ScreenCaptureForegroundService.kt` (`startForeground` before `getMediaProjection`, rotation reconfiguration, generation-guarded drain loop & atomic CAS teardown), and `ScreenEncoderConfigTest.kt`.
- [x] **Task 5: Android `InputGestureMapper` & `PhoneLinkAccessibilityService`** (`19afb19`)
  - Added `accessibility_service_config.xml`, pure `InputGestureMapper.kt` (with Unicode code-point-safe backspace) + identity-guarded `AccessibilityInputBridge`, `PhoneLinkAccessibilityService.kt` (`dispatchGesture`, global nav, `ACTION_SET_TEXT` / `ACTION_IME_ENTER` + clipboard `ACTION_PASTE` fallback), and `InputGestureMapperTest.kt`.
- [x] **Task 6: Desktop `PhoneStateStore` & `PhoneLinkApp` Plan 3 Wiring** (`730c0ef`, fix `f472f71`)
  - Added `StoreEvents.screen_changed` and `PhoneStateStore.screen_config` (preserving `accessibility_enabled` on `screen_stop`, resetting on disconnect).
  - Wired `PhoneLinkApp` for fast-path asyncio-thread media pushing, `GLib.idle_add` lifecycle wrapper (always returning `False`), `request_keyframe` after pipeline start, error teardown calling `pipeline.stop()`, auto-stop on hide/disconnect/shutdown (`screen_stop("user_stopped")`), and isolated `test_app_plan3.py`.
- [x] **Task 7: Android Manifest, `ConnectionForegroundService`, Live Accessibility Onboarding & APK Build** (`95d5b88`)
  - Declared `FOREGROUND_SERVICE_MEDIA_PROJECTION`, `ScreenCaptureActivity`, `ScreenCaptureForegroundService` (`mediaProjection`), and `PhoneLinkAccessibilityService` (`BIND_ACCESSIBILITY_SERVICE` + `@string/accessibility_service_description`).
  - Added live `ACCESSIBILITY_SERVICE` status to `PermissionChecker.kt`, `OnboardingScreen.kt` (removed "Upcoming Features"), and `PermissionCheckerTest.kt`.
  - Wired `ConnectionForegroundService.kt` (`latestScreenConfig` with live `accessibilityEnabled`, `phone_locked` rejection, HyperOS 3 high-priority prompt notification + `startActivity`, `SCREEN_STOP`, `REQUEST_KEYFRAME`, `INPUT_EVENT`, disconnect cleanup).
- [x] **Final Whole-Branch Review Fix Wave** (`df8b083`)
  - Negated GTK4 scroll `dx`/`dy` in `desktop/phonelink/ui/screen_input.py` (+ `test_screen_input.py`) to match `docs/protocol.md` §3c / Android `InputGestureMapper` touch-delta semantics.
  - Gated `ScreenCaptureForegroundService.onStartCommand(ACTION_STOP)` `emitStopped` on `hadActiveSession` and deduplicated `ScreenSessionEvent.Stopped` in `ConnectionForegroundService.kt`.
  - Guarded `SCREEN_START` while `ScreenSessionBridge.isStreaming.value` so duplicate start requests refresh live config instead of clobbering it with `awaiting_permission`.
  - **Verification inside Flatpak session (`df8b083`):**
    - Android: `JAVA_HOME="$HOME/.local/opt/jdk-21" ./android/gradlew -p android -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest assembleDebug --offline` → **BUILD SUCCESSFUL, 63 passed, 0 failures, 0 errors, 0 skipped**; `android/app/build/outputs/apk/debug/app-debug.apk` (**27M**, `27919511` bytes).
    - Desktop (Flatpak lacks host `pytest`, `gi`, `cryptography`, `gst`): `python3 -m py_compile` → **OK (20 `.py` files)**; pure-stdlib Python test runner → **41 passed, 0 failed** (`test_vectors.py`: 3, `test_plan3_protocol.py`: 3, `test_video_pipeline.py`: 6, `test_screen_input.py`: 8, `test_state_store.py`: 14, `test_app_plan3.py`: 7).
- [x] **Task 8: Host Fedora 45 `pytest` & Real-Hardware Verification (Fedora Workstation 45 + Xiaomi 12 HyperOS 3)**
  - **Host automated suites verified:**
    - Desktop (Fedora 45 Wayland): `cd desktop && python3 -m pytest -v` → **106 passed, 0 failed, 0 skipped** (including `test_media_channel.py`, `test_ui_widgets.py`, `test_app_plan2.py`, `test_app_plan3.py`, and GStreamer `test_video_pipeline_fakesink_smoke_when_gst_available`); `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop` → exit `0`.
    - Android (host JDK 21): `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug` → **BUILD SUCCESSFUL, 63 passed, 0 failures, 0 errors, 0 skipped**; host-signed `android/app/build/outputs/apk/debug/app-debug.apk` sideloaded cleanly via `adb -s c8c4e99c install -r` (`Success`).
  - **Live-verified on Fedora Workstation 45 (`192.168.1.8:54870`, `openh264dec` → `gtk4paintablesink`) + Xiaomi 12 HyperOS 3 (`2201123G`, ADB `c8c4e99c`, `192.168.1.90`):**
    - **Pairing & mTLS 1.3 control channel:** Paired to `Helel` (`42c92e77f6ad3fe9...`), Avahi `_phonelink._tcp` active, Plan 3 `hello` capabilities negotiated.
    - **Locked-phone start (`phone_locked`):** Slept Xiaomi 12 (`lock_state: locked=true, screen_on=false`) → Desktop `ScreenView` switched to `"Unlock Xiaomi 2201123G to view screen"` (`action_visible=false`); direct `screen_start` rejected cleanly by Android with `screen_stop("phone_locked")` + `screen_config(state="stopped", reason="phone_locked")` and desktop pipeline teardown (`pipeline_running=false`).
    - **Unlocked background start & HyperOS 3 prompt fallback:** From launcher (`com.miui.home`), `screen_start` posted high-priority notification `id=1003` (`phonelink_capture_prompt`, `"Screen sharing requested"`), Desktop entered `awaiting_permission`; tapping notification launched `ScreenCaptureActivity` → Android 15 `MediaProjection` dialog defaulted to `Scope: Entire screen` (`createConfigForDefaultDisplay()`).
    - **Live H.264 mirroring & read-only Accessibility gate:** Tapping **Start** established mTLS `channel="media"`, `ScreenCaptureForegroundService` (`mediaProjection` FGS) streamed **2,782 frames** (`3` SPS/PPS configs, `48` IDR keyframes, `2,731` deltas, `11.58 MB`) decoded by `openh264dec` into `gtk4paintablesink` (`paintable_size=[480, 1072]`, `resolution_label="480×1072"`). With Accessibility off, Desktop revealed `"Enable Accessibility Service on phone for remote control"` banner and disabled nav buttons (`nav_back_sensitive=false`).
    - **Live portrait ↔ landscape rotation:** Rotated Xiaomi 12 in Firefox (`wm user-rotation lock 1` → `0`) while streaming → `DisplayListener` reconfigured `VirtualDisplay` (`PhoneLinkScreen`) and encoder seamlessly: `480×1072 (rot=0)` → `1072×480 (rot=90)` → `480×1072 (rot=0)` with live `paintable_size` and `resolution_label` updates and zero pipeline errors.
    - **Accessibility Service & remote control:** Enabled `PhoneLinkAccessibilityService` live while streaming → `accessibility_enabled` flipped `false → true` over the wire, Desktop hid the read-only banner (`a11y_banner_revealed=false`) and enabled nav controls (`nav_back_sensitive=true`), and Android `OnboardingScreen` live badge updated `Not enabled` → `Enabled`. Verified live remote `nav_action` (`home`, `recents`, `back`), `scroll` (`dy=-3000` scrolling Settings list down), `swipe` (returning to top), `tap` (focusing Settings Search `EditText`), and `text_input` (`"Hello 你好"` → `backspace` → `"Hello 你"` → `enter` submitting search).
    - **Foreground launch, permission denied, and teardown paths:** Verified direct foreground `MediaProjection` dialog launch, `Cancel` → `permission_denied` clean recovery, Desktop **Stop** (`screen_stop("user_stopped")`), **Hide window (`close-request`)** auto-stop (window hidden while daemon stayed connected and Android capture stopped), **Disconnect** (`reset_connections()`) teardown on both sides followed by automatic mTLS reconnect, and clean `app.quit` (`exit 0`). Zero desktop warnings/errors and zero crashes in `adb logcat -b crash -d`.

## Real-Hardware Verification Status
- **Fedora Workstation 45:** Plan 1, Plan 2, and Plan 3 **fully verified live** (`106 passed, 0 skipped` host Wayland pytest, `desktop-file-validate` exit `0`, live `openh264dec` → `gtk4paintablesink` mirroring + rotation + remote input + teardown verified).
- **Xiaomi 12 (HyperOS 3):** Plan 1, Plan 2, and Plan 3 **fully verified live** (`63 passed, 0 skipped` Android unit tests, host-signed `app-debug.apk` sideloaded, live `mediaProjection` FGS + H.264 encoder + `PhoneLinkAccessibilityService` + HyperOS 3 prompt fallback verified with zero crashes).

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

- **Plan 3 Integer-Only Coordinates & Touch-Delta Scroll Sign:** Normalized `input_event` coordinates use fixed-point integers `0..10000` (scroll deltas `-10000..10000`) to preserve canonical wire JSON. `docs/protocol.md` §3c and `InputGestureMapper.kt` define touch-delta sign (`dy=-1500` drags finger up to scroll down), so desktop `screen_input.py` negates GTK4 `EventControllerScroll` `dx`/`dy`.
- **Plan 3 `mediaProjection` FGS & HyperOS 3 Prompt Fallback:** `ScreenCaptureActivity` uses `MediaProjectionConfig.createConfigForDefaultDisplay()` on API 34+ and starts `ScreenCaptureForegroundService` only after `RESULT_OK`, calling `ServiceCompat.startForeground(..., FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)` **before** `getMediaProjection(...)`. Because HyperOS 3 blocks background activity launches by default, `ConnectionForegroundService` posts a high-priority heads-up notification (`CAPTURE_PROMPT_NOTIF_ID`) alongside attempting `startActivity(...)`.
- **Plan 3 `GLib.idle_add` & Pure-Python Separation:** `PhoneLinkApp` schedules a wrapper returning `False` (never a method returning a truthy `VideoPipeline`) onto `GLib.idle_add`. `desktop/phonelink/ui/__init__.py` uses lazy `__getattr__` and `VideoPipeline` lazy-imports `gi`/`Gst` so pure helpers test cleanly without `gi`.
- **Host vs Flatpak Debug Keystore & JDK 21:** APKs built inside a Flatpak sandbox use a different `~/.android/debug.keystore` (`INSTALL_FAILED_UPDATE_INCOMPATIBLE` on `adb install -r`); always run `./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" assembleDebug` on the Fedora host so the APK matches the host debug keystore and bypasses system JDK 25.
- **HyperOS 3 Background Prompt Grouping & `uiautomator`:** When PhoneLink is in the background, HyperOS 3 blocks `startActivity` as expected and displays `CAPTURE_PROMPT_NOTIF_ID` (`id=1003`, `phonelink_capture_prompt`); Android auto-groups it with the ongoing connection notification (`id=1001`) in the shade, and tapping launches `ScreenCaptureActivity` directly to `Scope: Entire screen`. During ADB testing, `uiautomator dump` temporarily detaches third-party accessibility services; `PhoneLinkAccessibilityService` cleanly re-attaches and restores `accessibility_enabled=true` over the wire.

## Next Task
- **Phase 1 Complete (Plans 1–3 Verified Live):** Ready to commit `PROGRESS.md` and merge `feat/phase1-plan3` into `main` (or begin Phase 2 planning).
