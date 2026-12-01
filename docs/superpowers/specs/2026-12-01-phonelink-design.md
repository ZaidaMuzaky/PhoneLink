# PhoneLink for Fedora Workstation 45 & Xiaomi 12 (HyperOS 3) — Design Document

**Date:** 2026-12-01  
**Status:** Ready for User Approval  
**Scope Size:** Full Project (Phased Delivery — Phase 1 First)

---

## 1. Intent & Why

The user wants a personal, completely free (\$0) equivalent of **Microsoft Phone Link + Link to Windows** that runs between their **Fedora Workstation 45 (GNOME / Wayland)** laptop and their **Xiaomi 12 running HyperOS 3**.

The core motivation is to have one unified, lightweight desktop app on Fedora paired with a dedicated Android companion app on the Xiaomi 12—matching the feature set and daily convenience of Phone Link without paying for cloud servers or Google Play, without requiring Developer Options / USB debugging, and without bloating desktop RAM or draining phone battery.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals (Phased Roadmap)
Design the architecture, UI shell, and protocol upfront for full Phone Link parity, and implement in three phases:

- **Phase 1 (Core MVP — Build First):**
  1. **Local Wi-Fi Pairing & Auto-Reconnect:** Pair once via QR code on Fedora (with manual IP + 6-digit code fallback); auto-reconnect over encrypted local Wi-Fi thereafter.
  2. **Device Status, Quick Toggles & Media Controls:** Live phone battery %, charging state, Wi-Fi/signal indicator, quick toggles for Do Not Disturb (DND) and audio/mute/ring, plus lightweight **Now Playing** media controls (track title/artist, Play/Pause, Next/Previous).
  3. **Notifications & Per-App Setup:** Sync active and incoming phone notifications to the Fedora app and native GNOME desktop notifications; two-way dismiss; inline quick reply (when supported by the Android notification); per-app notification filtering setup from desktop (choose which phone apps forward notifications).
  4. **Phone Screen Mirroring & Remote Control (Video-Only):** View the Xiaomi 12 screen inside the Fedora app with smooth H.264 video (30–60 FPS, video-only—phone plays its own media audio) and interact via mouse clicks, drags/swipes, scroll, keyboard text entry, and Android navigation buttons (Back, Home, Recents)—using pure Android APIs (no Developer Options). Shows a clear prompt when the phone is locked/asleep.
- **Phase 2 (Media & Productivity):**
  - Photos gallery (browse recent phone photos, copy/save/drag to Fedora).
  - File transfer (desktop ↔ phone).
  - Shared clipboard (with Android 10+ foreground/quick-share fallback).
- **Phase 3 (Communications):**
  - SMS messages (read threads, send/receive SMS).
  - Phone calls (dial, answer, hang up, and route call audio through Fedora's mic/speakers via Bluetooth HFP / PipeWire).

### Non-Goals
- **Instant Hotspot:** Excluded (Android OEM-only API unavailable to third-party apps).
- **RCS Messaging:** Excluded (no public Android API; Phase 3 covers standard SMS).
- **Cloud Relay / Remote Internet Sync:** Excluded (local Wi-Fi only; user can optionally use a personal VPN like Tailscale if desired).
- **Cross-platform Desktop / iOS Support:** Excluded (targets Fedora Workstation 45 GNOME + Xiaomi 12 HyperOS 3 only).
- **Google Play Distribution:** Excluded (installed directly via sideloaded `.apk`).

### Anti-Goals (Failure Conditions)
- **Heavy resource usage:** Running a bundled browser engine (Chromium/WebKit) on desktop or draining battery on Xiaomi 12.
- **Requiring ADB / Developer Options at runtime:** Core Phase 1 screen mirroring and notifications must work without Developer Options or USB cables in normal day-to-day use. *(Note: Temporary USB debugging / `adb install` + `adb logcat` IS explicitly permitted strictly during development and testing, with zero runtime ADB dependency in the finished app.)*
- **Throwing away Phase 1 for Phases 2–3:** The protocol and desktop UI shell must be cleanly extensible so Phases 2–3 plug in without rewrites.
- **Agent drift / silent assumptions across sessions:** Because this will be developed across multiple sessions (using an orchestrator + subagent workflow), undocumented protocol contracts or missing progress tracking would cause incompatible desktop/Android changes.

---

## 3. Environment & Constraints

### Desktop: Fedora Workstation 45 (GNOME / Wayland)
- Currently installed: `python3`, `node`, `npm`, `java` (JRE), `flatpak`. (No Rust, Flutter, `javac`/`gradle`, or `adb` currently installed.)
- Runs GNOME on Wayland, PipeWire for audio (relevant in Phase 3), and `firewalld` enabled by default (requires opening local LAN ports for pairing/sync/streaming).
- **Stock Fedora H.264 Codec Constraint:** Stock Fedora ships `openh264dec` (software-only, Baseline-profile) without proprietary VA-API H.264 decoders unless RPM Fusion is installed. Encoding H.264 **Constrained Baseline profile with `KEY_MAX_B_FRAMES = 0`** on Android guarantees out-of-the-box playback on stock Fedora 45 while still allowing automatic VA-API hardware decode if RPM Fusion codecs are installed.
- **Stock GNOME Background & Notification Lifecycle:** Stock Fedora GNOME has no system tray icon, and Wayland requires an installed `.desktop` file matching the GTK `application_id` for `GNotification` actions, window focus-raising on Reply, and reopening the hidden background app from the GNOME Dash.

### Mobile: Xiaomi 12 (HyperOS 3 / Android 15–16)
- **HyperOS Background Restrictions & Android 15/16 Foreground Service Rules:** HyperOS aggressively kills background apps, and Android 15+ enforces a hard 6-hour daily cap on `dataSync` foreground services. The companion app must guide the user through a one-time setup (**Autostart = On**, **Battery Saver = No restrictions**) and use a two-part foreground service design: `connectedDevice` (or `specialUse` for sideloaded APKs) for the persistent sync service, and a separate `mediaProjection` foreground service started **only after** `MediaProjection` consent returns `RESULT_OK`.
- **Android Sideloaded "Restricted Settings" & Required Permissions:** Because the `.apk` is sideloaded, Android restricts **Notification Access** and **Accessibility Service** until the user taps *"Allow restricted settings"* once in App Info. Phase 1 also requires **Do Not Disturb Access** (`ACCESS_NOTIFICATION_POLICY` for DND/Silent toggles), **`POST_NOTIFICATIONS`** (Android 13+ for foreground & screen-share notifications), **`QUERY_ALL_PACKAGES`** (to list apps and icons for the Per-App Notification Filter), and on-demand **`CAMERA`** (for QR scanning).
- **Screen Capture Permission (`MediaProjection`) & HyperOS Background Pop-up Rule:** Android requires tapping *"Start now"* on the system screen-cast confirmation dialog when starting a mirroring session (explicitly accepted by the user as matching their Windows Phone Link experience). Tokens are strictly single-use on Android 14+, and the app must pass `MediaProjectionConfig.createConfigForDefaultDisplay()` so Android does not default to "Share a single app" (which would break Home/Recents/app-switching). Because HyperOS 3 blocks background apps from launching activities by default, the onboarding checklist includes Xiaomi's **"Display pop-up windows while running in the background"** permission, plus a fallback high-priority notification on the phone ("Tap to start screen sharing") if that permission is disabled.
- **Lock Screen / Sleep State:** `AccessibilityService` cannot wake or unlock a locked phone for security reasons; Android monitors `ACTION_SCREEN_OFF`, `ACTION_SCREEN_ON`, `ACTION_USER_PRESENT`, and `KeyguardManager.isKeyguardLocked` to push real-time lock-state updates so the Fedora Screen tab displays a clear status prompt ("Unlock your Xiaomi 12 to start viewing") rather than a frozen black frame.
- **Protected / DRM Content:** Banking apps and DRM-protected screens render black during standard `MediaProjection` (accepted Android platform limitation).
- **No Separate Virtual App Windows:** Pure `MediaProjection` mirrors the main phone display rather than launching individual apps on hidden virtual displays (accepted by the user; optional `scrcpy` Pro mode could be added later if ever desired).

### Budget
- **\$0:** All tooling, libraries, certificates, and distribution (local `.apk` sideloading) are free and open source.

---

## 4. Approaches Considered

For the **Xiaomi 12 companion app**, all approaches use **Native Android (Kotlin + Jetpack Compose)** because notification listening, screen capture, hardware H.264 encoding, and accessibility input rely directly on Android system APIs.

Three desktop + streaming architectures were evaluated:

1. **Approach 1 — Electron (TypeScript + React) + WebRTC + Native Kotlin Android**
   - *Pros:* Fastest UI iteration for Phone Link-like layouts; rock-solid WebRTC video on Wayland; `node`/`npm` already installed.
   - *Trade-offs:* Heavy RAM footprint (~150–250 MB) and large bundle due to Chromium.
   - *Outcome:* Not selected—user prioritized lightweight desktop and mobile performance.

2. **Approach 2 (Selected) — Native Fedora GNOME (Python 3 + GTK4 + Libadwaita + GStreamer) + Native Kotlin Android**
   - *Pros:* Lightest desktop footprint (~40–80 MB RAM, no browser engine); native Fedora Workstation 45 GNOME look, theme, and `GNotification` integration; hardware-accelerated video decoding via GStreamer; Python 3 already installed.
   - *Trade-offs:* Wiring GStreamer video into a GTK4 paintable widget and custom pointer/keyboard mapping on Wayland requires more upfront care than Electron/WebRTC (mitigated by validating the video pipeline early in Phase 1).
   - *Outcome:* **Selected by the user** for lightweight performance on both desktop and mobile.

3. **Approach 3 — Tauri (Rust + React / WebKitGTK) + Native Kotlin Android**
   - *Pros:* Lighter than Electron (~60–100 MB) while keeping a React UI.
   - *Trade-offs:* Still runs a browser engine (WebKitGTK), has known WebRTC/video quirks on Fedora Wayland, and requires installing Rust + WebKitGTK dev libraries.
   - *Outcome:* Not selected.

---

## 5. Architecture & User Decisions

### Monorepo & Documentation Workflow (User-Decided)
To support multi-session development with an orchestrator + subagent workflow without context loss or conflicting assumptions:
- `desktop/` — Fedora Workstation 45 Python 3 + GTK4 + Libadwaita + GStreamer application.
- `android/` — Xiaomi 12 HyperOS 3 Native Kotlin + Jetpack Compose companion application.
- `docs/protocol.md` — **Single source of truth** for the wire protocol (pairing, TLS auth, JSON control messages, H.264 media stream framing, input events), authored before feature implementation begins.
- `AGENTS.md` (and/or `GEMINI.md`) — Concise repo rules, build/test commands, and non-negotiable constraints (e.g., no ADB/scrcpy unless requested, always keep `docs/protocol.md` in sync, always update `PROGRESS.md`).
- `PROGRESS.md` — **Updated after every completed ticket/task**, recording completed work, real-hardware verification status on Fedora 45 + Xiaomi 12, key decisions/gotchas discovered, and the exact next ticket.

### Desktop App UX (Fedora Workstation 45)
Modeled after Microsoft Phone Link using native GTK4 / Libadwaita components:
- **Header Bar:** Connected device name (`Xiaomi 12`), battery % + charging icon, Wi-Fi/signal status, quick toggle buttons (**Do Not Disturb**, **Mute/Ring**), connection indicator, and quick action to open Phone Screen.
- **Left Sidebar (Notifications & Now Playing):** Compact **Now Playing** media bar (shown when phone media is active: track title/artist + Play/Pause/Prev/Next) above a scrollable feed of active phone notifications (app icon, app name, title, body, timestamp), per-notification **Dismiss** button, inline **Reply** input (for notifications exposing Android `RemoteInput`), and a **Settings (⚙️)** button opening the **Per-App Notification Filter** dialog (synced with the phone so the user can toggle which phone apps are allowed to forward notifications).
- **Main Pane (Tabbed / ViewStack):**
  - **Screen tab (Phase 1):** Live mirrored Xiaomi 12 display (video-only) rendered via GStreamer (`gtk4paintablesink`) with aspect-ratio-preserving scaling, mouse click/drag/scroll forwarding, keyboard text input, a clear "Unlock your Xiaomi 12" state when locked/asleep, and a bottom navigation bar (`Back`, `Home`, `Recents`).
  - **Extensible tabs (Phases 2–3):** Cleanly architected slots for Photos, Files, Messages, and Calls.
- **Native GNOME Integration:** Install a matching `~/.local/share/applications/<app-id>.desktop` file (with `DBusActivatable=true`) so single-instance reopening from GNOME Dash, `GNotification` **Dismiss**/**Reply** actions, and Wayland focus-raising on Reply work reliably (no custom GNOME Shell extension required). Closing the window hides the app to keep syncing lightly in the background; an explicit **Quit (`Ctrl+Q`)** menu action exits completely; an optional **Start automatically on login** toggle manages `~/.config/autostart/`.

### Android Companion App UX (Xiaomi 12 / HyperOS 3)
- **HyperOS 3 Setup Checklist:** Clear onboarding screen with live green/amber status indicators and direct deep-link buttons for:
  1. Allow Restricted Settings (instructions + App Info shortcut)
  2. Post Notifications (`POST_NOTIFICATIONS`, Android 13+)
  3. Notification Access (`NotificationListenerService`, also powers Now Playing media controls)
  4. Do Not Disturb Access (`ACCESS_NOTIFICATION_POLICY`, for DND & Silent toggles)
  5. Accessibility Service (for remote touch/navigation/typing)
  6. HyperOS Autostart, Battery ("No restrictions"), and **"Display pop-up windows while running in the background"** (for triggering screen share from Fedora)
  7. Pair with Fedora (QR Code scanner with on-demand `CAMERA` permission, or manual IP + 6-digit pairing code fallback)
  *(Manifest also declares `QUERY_ALL_PACKAGES` for the Per-App Notification Filter and app icons.)*
- **Main Screen:** Connection state (`Connected to <Fedora Host>` / `Searching...`), paired PC info, per-app notification filter mirror (editable on phone or desktop), and disconnect/unpair controls.
- **Background Operation:** Two-part foreground service design: a lightweight `connectedDevice`/`specialUse` foreground service with a persistent low-priority notification keeping the TLS connection alive, and a separate `mediaProjection` foreground service started only after `RESULT_OK` from screen-cast consent.

### Networking, Security & Streaming Design (Designer Calls)
*These technical choices are proposed defaults; the builder may refine implementation details while preserving the user-facing behavior.*

- **Pairing & Trust:**
  - Desktop generates a long-lived self-signed TLS certificate on first run and starts a **time-limited (2–3 min), single-use, rate-limited** pairing session displaying a QR code containing `{candidate_lan_ips, port, pairing_token, cert_sha256}` (filtering out virtual interfaces like `virbr0`/`docker0`) alongside a manual fallback (LAN IP + 6-digit pairing code + visual verification code requiring explicit desktop **Confirm**).
  - Android scans the QR code (or enters the IP + 6-digit code), connects over TLS, verifies the desktop certificate, presents its own client certificate + `pairing_token`, and both sides pin each other's certificate fingerprints permanently.
  - Subsequent connections: Fedora advertises `_phonelink._tcp` via **Avahi D-Bus** (avoiding UDP 5353 conflicts), while Android browses and reconnects on Wi-Fi availability via `ConnectivityManager.NetworkCallback` (with fallback to last-known/manual IP), authenticating via mutual TLS.
  - **Suspend/Resume & Stale Socket Recovery:** Desktop listens to `systemd-logind` `PrepareForSleep` and NetworkManager events to cleanly tear down and reconnect half-open TLS sockets after laptop sleep/wake.
- **Control Channel:**
  - Persistent encrypted TLS connection carrying versioned, length-prefixed JSON frames (or TLS WebSocket) for: handshake/heartbeat, device status & lock-state (`ACTION_SCREEN_OFF`/`ACTION_USER_PRESENT`), Now Playing media metadata/controls, quick toggles, notification sync/dismiss/reply, per-app filter config, screen session lifecycle (`screen_start`, `screen_stop`, `screen_config`, `request_keyframe`), and remote input events (`tap`, `swipe`, `scroll`, `nav_action`, `text_input`).
- **Screen Streaming Media Plane:**
  - On `screen_start`, Android requests `MediaProjection` using `MediaProjectionConfig.createConfigForDefaultDisplay()` (forcing full-display capture), starts the `mediaProjection` FGS after `RESULT_OK`, registers `MediaProjection.Callback.onStop()` (to cleanly notify Fedora if stopped from Android's status bar), and creates a `VirtualDisplay` feeding hardware `MediaCodec` (**H.264 Constrained Baseline profile, `KEY_MAX_B_FRAMES = 0`**, default 720p–1080p @ 30–60 FPS) over a dedicated TLS TCP stream.
  - On phone rotation, Android reconfigures `VirtualDisplay` + `MediaCodec` (emitting fresh SPS/PPS) and sends a `screen_config` (`width`, `height`, `rotation`) message so Fedora updates aspect ratio and keeps normalized `0.0..1.0` pointer coordinates accurate in both portrait and landscape.
  - Fedora feeds incoming NAL units into a GStreamer pipeline (`appsrc ! h264parse ! decodebin ! gtk4paintablesink` — working out-of-the-box with stock Fedora `openh264dec` and automatically using VA-API hardware decode when available) rendered natively inside the GTK4 Screen tab.
  - Android executes incoming gestures (`dispatchGesture`), navigation (`performGlobalAction`), and text entry via `AccessibilityService`.

---

## 6. What's Left to the Builder

The following implementation details are intentionally left to the planning and implementation phases:
1. **Fedora 45 Dependency & Packaging Setup:** Choosing between system RPMs (`python3-gobject`, `gtk4`, `libadwaita`, `gstreamer1-plugins-*`, `gstreamer1-plugin-gtk4`) vs. Flatpak/venv hybrid, plus a small helper command/script for `firewalld` local port access.
2. **Android Build Environment:** Setting up JDK + Android SDK command-line tools / Gradle wrapper, choosing `minSdk` (e.g., 31+) and `targetSdk` (35/36 for HyperOS 3), and choosing lightweight Kotlin libraries (e.g., CameraX + MLKit/ZXing for QR scanning, `kotlinx.serialization` for JSON).
3. **Wire Protocol Details (`docs/protocol.md`):** Exact JSON schemas, message versioning, heartbeat/timeout intervals, reconnect backoff, and TCP framing details.
4. **GStreamer Pipeline Tuning:** Hardware decoder selection (VA-API / Vulkan / software fallback on Fedora 45) and low-latency buffer tuning (`sync=false` / jitter handling).
5. **Accessibility Text Input Edge Cases:** Handling both standard Android `EditText` (`ACTION_SET_TEXT`) and custom/WebView fields (e.g., clipboard paste fallback + backspace/enter handling).
6. **Testing & Verification Strategy:** Automated unit tests for protocol/state/filter logic, desktop UI smoke tests, and step-by-step real-hardware verification checklists on Fedora 45 + Xiaomi 12.
