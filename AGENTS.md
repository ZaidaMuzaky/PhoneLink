# PhoneLink Repository Rules

## Mandatory Session Startup
1. Read `PROGRESS.md` and `docs/protocol.md` **before** editing code or designing changes.
2. Check which phase/task is active in `PROGRESS.md` and follow the plan interfaces verbatim.

## Protocol Single Source of Truth
- **Never** alter wire framing, TLS behavior, ports, JSON keys, or pairing cryptography without updating `docs/protocol.md` **and** regenerating `shared/test-vectors/*.json`.
- Both `desktop/` (pytest) and `android/` (JUnit 4) test suites must validate against `shared/test-vectors/`.

## Platform & Dependency Constraints
- **Target:** Fedora Workstation 45 (GNOME / Wayland, `firewalld`, PipeWire) + Xiaomi 12 HyperOS 3 (Android 15–16).
- **Desktop (`desktop/`):** Pure Fedora 45 system RPMs only (`python3-gobject` GTK4/Libadwaita/`Gio.DBus`, `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`, `avahi-tools`, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`).
  - Zero `pip` / virtualenv, zero `dbus-next`, zero Pillow, zero Chromium/WebKit browser engines.
- **Android (`android/`):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `AndroidKeyStore` ECDSA P-256 (zero BouncyCastle), pure-FOSS `CameraX` + `com.google.zxing:core`.
  - Background sync must use `connectedDevice` foreground service (never `dataSync`, which has Android 15's 6-hour daily cap).
- **Zero Runtime ADB:** Temporary `adb install` / `adb logcat` is permitted strictly during dev/testing. Runtime apps have zero ADB or Developer Options dependency.
- **GNOME Wayland App Lifecycle:** Keep `application_id = "dev.phonelink.Desktop"`, `DBusActivatable=true`, `PairingWindow.set_hide_on_close(True)`, `self.hold()` in `do_startup()`, and `Ctrl+Q` to quit.

## Toolchain Locations (Fedora 45)
- Portable Temurin JDK 21: `~/.local/opt/jdk-21` (`export JAVA_HOME="$HOME/.local/opt/jdk-21"`).
- Android SDK: `~/Android/Sdk` (`platforms;android-35`, `build-tools;35.0.0`, `platform-tools`).
- Setup scripts: `scripts/setup-fedora.sh` and `scripts/setup-android-toolchain.sh`.

## Verification & Progress Discipline
- Follow TDD: write failing tests first, verify failure, implement, verify pass.
- Run tests before marking any task done:
  - Desktop: `cd desktop && python3 -m pytest -v`
  - Android: `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew testDebugUnitTest`
- Update `PROGRESS.md` after every completed task with tests run, hardware verification status, gotchas, and the exact next task.
