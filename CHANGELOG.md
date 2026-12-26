# Changelog

All notable changes to PhoneLink are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-26

### Added
- **Security & Pairing:** Local Wi-Fi TLS 1.3 mutual TLS (`54870/tcp`) with ECDSA P-256 self-signed certificates, SHA-256 fingerprint pinning, QR + 6-digit manual pairing with mutual SAS verification, mDNS/Avahi discovery, and sleep/resume recovery.
- **Notifications, Media & Quick Controls:** Live notification mirroring with native GNOME `GNotification`s, inline reply, per-app filter catalog with icons, Now Playing media controls, battery/Wi-Fi/lock status, and bidirectional Do Not Disturb & Ringer toggles.
- **Screen Mirroring & Remote Input:** Low-latency H.264 screen mirroring (`MediaProjection` → `openh264dec` / `vah264dec` → `gtk4paintablesink`), dynamic portrait/landscape rotation, and remote touch, scroll, swipe, navigation, and Unicode text input via Android Accessibility Service.
- **File Transfer & Shared Clipboard:** Bidirectional resumable-safe multi-file transfers (drag-and-drop, file picker, Android Share Sheet) into `Downloads/PhoneLink` with SHA-256 verification and mid-flight cancellation; bidirectional UTF-8 text & image clipboard sync with loop prevention and sensitive-clip skipping.
- **Photos Gallery:** Paginated phone gallery browsing, JPEG/PNG thumbnail caching, lightbox preview, save-as, copy-to-clipboard, drag-out export, and live permission sync.
- **SMS Messages & Contacts:** Conversation list & thread view, search, MMS image support, contact lookup, dual-SIM selector, and live SMS notifications (zero `ROLE_SMS`).
- **Phone Calls & Bluetooth HFP:** Incoming/active call alerts, global call banner, call-log pagination, contacts dialer, answer/decline/mute/hang-up, dual-SIM dialing, and native PipeWire `org.pipewire.Telephony` Bluetooth HFP call audio + DTMF tones with `"Audio on phone"` fallback.
- **Unified Branding & Modern UI/UX:**
  - Standardized **Synced Link — Ocean** logo across Fedora hicolor SVG and Android Adaptive/Round/Monochrome themed icons.
  - Redesigned Fedora GTK4 / Libadwaita shell with a **minimizable unified sidebar** (`255px` expanded ↔ `64px` always-open icon rail, `0` top tabs, synced Quick Controls popover).
  - Rebuilt Android app in **Material 3 Expressive Bento** with a **Connect-First** welcome flow, Ocean Cyan dark/light palettes, persistent `SharedPreferences` tips, universal OEM-neutral copy, and auto-detected Xiaomi / HyperOS background helpers.
- **Packaging & Documentation:** MIT `LICENSE`, professional `README.md`, Fedora RPM spec (`packaging/phonelink-desktop.spec`), `scripts/build-rpm.sh`, `scripts/uninstall-fedora.sh`, and Android release signing support via `android/keystore.properties`.

### Fixed
- Resolved Fedora 45 Adwaita missing symbolic icon fallbacks, Android Light-mode system bar contrast, and atomic in-place re-pair reconnect handling on Android `ConnectionForegroundService`.
- Updated `AutostartManager` to use `Icon=dev.phonelink.Desktop` and auto-detect `/usr/bin/phonelink-desktop` (RPM) vs `~/.local/bin/phonelink-desktop` (source install).
