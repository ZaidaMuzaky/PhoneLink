# PhoneLink Progress Tracker

**Active Phase:** Phase 1 — Plan 1 (Foundation, Protocol & Encrypted Wi-Fi Pairing)  
**Branch:** `feat/phase1-plan1`

## Plan 1 Tasks Checklist (Tasks 0–7)

- [x] **Task 0: Fedora & Android Dev Toolchain Bootstrap**
  - `scripts/setup-fedora.sh` and `scripts/setup-android-toolchain.sh` committed (`ac2f8f7`, `0034b7d` using portable Temurin JDK 21 at `~/.local/opt/jdk-21`).
  - Host execution status: Completed on host (user ran both `./scripts/setup-fedora.sh` and `./scripts/setup-android-toolchain.sh`).
- [x] **Task 1: Repo Foundation, Anti-Hallucination Docs, `docs/protocol.md` & Shared Test Vectors**
  - Created `AGENTS.md`, `PROGRESS.md`, `docs/protocol.md`, `shared/test-vectors/control_frames.json`, `shared/test-vectors/pairing_payload.json`, `desktop/pyproject.toml`, and `desktop/tests/test_vectors.py`.
  - Tests verified: `cd desktop && python3 -m pytest tests/test_vectors.py -v` → `2 passed`.
- [x] **Task 2: Fedora TLS Identity, Certificate Pinning & Pairing State Machine**
  - Created `desktop/phonelink/__init__.py`, `desktop/phonelink/security/__init__.py`, `desktop/phonelink/security/identity.py`, `desktop/phonelink/security/pairing.py`, `desktop/tests/test_identity.py`, and `desktop/tests/test_pairing.py`.
  - Tests verified: `cd desktop && python3 -m pytest tests/test_identity.py tests/test_pairing.py -v` → `11 passed`; `cd desktop && python3 -m pytest -v` → `13 passed`.
- [x] **Task 3: Fedora Framed TLS 1.3 Server, Heartbeat, Avahi `Gio.DBus` & `PrepareForSleep`**
  - Created `desktop/phonelink/protocol/__init__.py`, `desktop/phonelink/protocol/framing.py`, `desktop/phonelink/net/__init__.py`, `desktop/phonelink/net/server.py`, `desktop/phonelink/net/avahi.py`, `desktop/phonelink/net/sleep_monitor.py`, `desktop/tests/test_framing.py`, and `desktop/tests/test_server.py`.
  - Tests verified: `cd desktop && python3 -m pytest tests/test_framing.py tests/test_server.py -v` → `16 passed`; `cd desktop && python3 -m pytest -v` → `29 passed`.
- [x] **Task 4: Fedora Minimal GTK4 Pairing UI & GNOME D-Bus Packaging**
  - Created `desktop/phonelink/app.py`, `desktop/phonelink/ui/__init__.py`, `desktop/phonelink/ui/pairing_window.py`, `desktop/data/dev.phonelink.Desktop.desktop`, `desktop/data/dev.phonelink.Desktop.service`, and `desktop/tests/test_desktop_packaging.py`.
  - Tests verified: `cd desktop && python3 -m pytest tests/test_desktop_packaging.py -v` → `5 passed`; `cd desktop && python3 -m pytest -v` → `34 passed`; `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop` → exit `0` (clean).
  - Host launcher installation (`./scripts/setup-fedora.sh`) deferred to user execution on host in Task 7 (sandbox cannot run `sudo dnf`/`sudo firewall-cmd`).
- [x] **Task 5: Android Project Skeleton, Shared-Vector Codec, KeyStore mTLS Client & Discovery**
  - Created Gradle Kotlin/Compose project (`android/`, `minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`, AGP `8.7.3`, Kotlin `2.0.21`), `AndroidManifest.xml`, `ProtocolException`, `Messages`, `FrameCodec`, `IdentityStore`, `PairingPayload`, `DiscoveryClient`, `ControlClient`, `FrameCodecTest`, and `PairingPayloadTest`.
  - Tests verified on host: `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew testDebugUnitTest` → `9 passed` (`FrameCodecTest` + `PairingPayloadTest` against `shared/test-vectors/`).
  - Review fixes applied: removed `NET_CAPABILITY_NOT_VPN` from VPN `NetworkRequest` in `DiscoveryClient`; added coroutine cancellation socket-close hook and reference-identity `activeOutput` cleanup guard in `ControlClient`.
- [x] **Task 6: Android `connectedDevice` FGS, `BootReceiver`, HyperOS 3 Onboarding & Pure-FOSS QR UI**
  - Created `ConnectionForegroundService`, `BootReceiver`, `PermissionChecker`, `OnboardingScreen`, `PairingScreen` (pure-FOSS CameraX + ZXing QR scanner + manual SAS confirmation dialog), `MainActivity` paired dashboard, manifest registrations, and `PermissionCheckerTest`.
  - Tests & APK verified on host: `cd android && ./gradlew -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest assembleDebug` → `BUILD SUCCESSFUL in 38s`, `13 passed` (`FrameCodecTest` 6 + `PairingPayloadTest` 3 + `PermissionCheckerTest` 4), `android/app/build/outputs/apk/debug/app-debug.apk` (27 MB) assembled cleanly.
- [x] **Task 7: End-to-End Real-Hardware Verification (Fedora 45 + Xiaomi 12 HyperOS 3)**
  - Verified live on Fedora Workstation 45 + Xiaomi 12 (HyperOS 3):
    1. QR pairing → mutual TLS 1.3 connected cleanly.
    2. Manual both-side SAS pairing → matched 6-digit SAS code and connected after confirming on both devices.
    3. Wi-Fi toggle off/on on Xiaomi 12 → auto-reconnected.
    4. Phone reboot reconnect (`BootReceiver` + HyperOS Autostart & Battery "No restrictions") → auto-reconnected.
    5. GNOME Wayland lifecycle (hide-on-close, reopen from GNOME Dash, laptop suspend/resume reconnect, `Ctrl+Q` quit) → passed.

## Real-Hardware Verification Status
- **Fedora Workstation 45:** Verified end-to-end for Phase 1 Plan 1 (Task 7 passed).
- **Xiaomi 12 (HyperOS 3):** Verified end-to-end for Phase 1 Plan 1 (Task 7 passed).

## Key Decisions & Gotchas
- Portable Eclipse Temurin JDK 21 (`~/.local/opt/jdk-21`) is used on Fedora 45 because `java-21-openjdk-devel` is not available as a system RPM; pass `-Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21` to `./gradlew` so Gradle doesn't pick up Fedora 45's system OpenJDK 25.
- On Xiaomi HyperOS 3, `adb install` requires enabling **Developer Options → Install via USB** (or pushing the `.apk` to `/sdcard/Download/` and installing via Xiaomi Files); otherwise `adb` returns `INSTALL_FAILED_USER_RESTRICTED`.
- Canonical wire JSON uses `separators=(",", ":")`, `ensure_ascii=False`, integers only, and fixed envelope key order `v, id, type, ts, payload` (`MAX_FRAME_BYTES = 1_048_576`).

## Next Task
- **Phase 1, Plan 2:** Notifications, Per-App Notification Filter, Device Status / Quick Toggles (Battery, Wi-Fi, DND, Mute/Ring), Now Playing media controls, and native GNOME `GNotification` + Login Autostart toggle.
