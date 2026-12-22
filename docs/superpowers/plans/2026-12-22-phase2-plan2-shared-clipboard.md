# Phase 2, Plan 2: Shared Clipboard (Text + Image) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add bidirectional UTF-8 text (`<= 262_144` bytes) and image (`<= 20 MiB`, PNG/JPEG/WebP) clipboard sync between Fedora Workstation 45 (GNOME / Wayland) and Xiaomi 12 (HyperOS 3) using OS-compliant triggers, SHA-256 echo-loop suppression, and `EXTRA_IS_SENSITIVE` protection.

**Architecture:** Extends the canonical PhoneLink v1 wire protocol (`docs/protocol.md` §3e) with `clipboard_sync` (`control_frames.json` `32` → `34`). Text clips travel inline over `"control"` (UTF-8 canonical JSON); image clips pair a `clipboard_sync(content_type="image", transfer_id=...)` notification with Plan 1's `"transfer"` channel (`purpose="clipboard_image"`). Desktop uses `Gdk.Clipboard` directly (zero `wl-clipboard`, zero Pillow) with Wayland-unfocused caching and a header **Send Clipboard** action. Android uses `ClipboardManager` + `FileProvider` (cached images pruned to `<= 5` files) and exposes foreground focus auto-sync, a **Send Clipboard** dashboard button, a Quick Settings tile (`startActivityAndCollapse(PendingIntent)` on API 34+), an ongoing notification action, and Share Sheet `text/plain`.

**Tech Stack:**
- **Desktop (Fedora Workstation 45):** Pure Fedora 45 system RPMs only (`python3-gobject` GTK4 / Libadwaita / `Gdk.Clipboard` / `Gdk.Texture`, `python3-pytest`, `python3-pytest-asyncio`). Zero `pip`/virtualenv, zero Pillow, zero `wl-clipboard`, zero Chromium/WebKit.
- **Android (Xiaomi 12 / HyperOS 3):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `androidx.core.content.FileProvider`, `TileService`, JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-22-phase2-design.md`

---

## Global Constraints

- **Prerequisite:** Phase 2 Plan 1 (`transfer` channel, `TransferManager`, `ShareActivity`) is implemented and verified.
- **Target Platforms:** Fedora Workstation 45 (GNOME / Wayland) + Xiaomi 12 HyperOS 3 (Android 15–16).
- **Zero Cost (\$0) & Pure Dependencies:** Zero `pip`/virtualenv, zero Pillow, zero `wl-clipboard`, zero Chromium/WebKit, zero BouncyCastle, zero runtime ADB.
- **Android Background Restriction Compliance:** Never attempt background clipboard reads via AccessibilityService or hidden hacks. Background-requested reads launch a translucent `ClipboardSyncActivity` that reads in `onWindowFocusChanged(true)`.
- **Android `TileService` API 34+ Rule:** Call `startActivityAndCollapse(PendingIntent)` with `PendingIntent.FLAG_IMMUTABLE` on API 34+.
- **GNOME Wayland Safety:** Keep `use_markup=False` on dynamic clipboard previews, `GLib.idle_add` callbacks returning `False`, and lazy `__getattr__` in `desktop/phonelink/ui/__init__.py`.
- **Canonical Wire Protocol:** Single source of truth in `docs/protocol.md` + `shared/test-vectors/control_frames.json`.

## Review Focus

1. **Echo-loop suppression:** Writing a received remote text or image clip to the local clipboard records its SHA-256 hash in `ClipboardLoopGuard` so the subsequent local focus check or manual auto-sync never echoes it back to the sender (pinned in Tasks 1, 2, and 4).
2. **Android `EXTRA_IS_SENSITIVE` privacy skip:** Password manager clips tagged `ClipDescription.EXTRA_IS_SENSITIVE` (API 33+) are silently skipped by foreground auto-sync, Quick Settings tile, and notification actions (pinned in Tasks 1, 4, and 5).
3. **Text & image bounds + magic-byte validation:** Reject text `> 262_144` UTF-8 bytes and images `> 20_971_520` bytes or lacking valid PNG/JPEG/WebP magic bytes **before** calling `Gdk.Texture.new_from_bytes` or writing to `FileProvider` (pinned in Tasks 1, 2, and 4).
4. **Wayland unfocused clipboard handling:** Remote clips arriving while PhoneLink is hidden/unfocused are stored in `PhoneStateStore.clipboard_state` and offered via **Copy Latest from Phone** (and auto-applied on next window focus if supported) without raising Wayland warnings or crashing (pinned in Tasks 2 and 3).
5. **Android `FileProvider` cache pruning & API 34+ tile compliance:** Clipboard image cache under `cacheDir/clipboard/` is pruned to `<= 5` files, and `PhoneLinkClipboardTileService` uses `startActivityAndCollapse(PendingIntent)` with `FLAG_IMMUTABLE` on API 34+ (pinned in Tasks 4 and 5).

---

## File Structure

```text
PhoneLink/
├── docs/
│   ├── protocol.md                                           # Modify: add §3e, update §7 & §8
│   └── superpowers/plans/
│       └── 2026-12-22-phase2-plan2-shared-clipboard.md       # Create: this plan
├── shared/test-vectors/
│   └── control_frames.json                                   # Modify: 32 -> 34 valid vectors (+2 clipboard_sync)
├── desktop/
│   ├── phonelink/
│   │   ├── app.py                                            # Modify: wire DesktopClipboardManager & action
│   │   ├── net/server.py                                     # Modify: add "clipboard" to DEFAULT_CAPABILITIES
│   │   ├── state/
│   │   │   ├── models.py                                     # Modify: clipboard_sync dataclass/parser/builder
│   │   │   └── store.py                                      # Modify: clipboard_state & auto_clipboard_sync
│   │   ├── clipboard/
│   │   │   ├── __init__.py                                   # Create
│   │   │   ├── loop_guard.py                                 # Create: pure SHA-256 echo guard & magic validator
│   │   │   └── manager.py                                    # Create: DesktopClipboardManager (Gdk.Clipboard)
│   │   └── ui/
│   │       └── main_window.py                                # Modify: header button, focus hook, Device group
│   └── tests/
│       ├── test_vectors.py                                   # Modify: 34 vectors + clipboard_sync
│       ├── test_clipboard_loop_guard.py                      # Create
│       ├── test_clipboard_manager.py                         # Create
│       ├── test_state_store.py                               # Modify: clipboard state tests
│       ├── test_ui_widgets.py                                # Modify: Send Clipboard button & Device row tests
│       └── test_app_phase2_plan2.py                          # Create
└── android/app/src/
    ├── main/
    │   ├── AndroidManifest.xml                               # Modify: FileProvider, ClipboardSyncActivity, TileService
    │   ├── res/
    │   │   ├── values/strings.xml                            # Modify: tile label
    │   │   └── xml/file_provider_paths.xml                   # Create
    │   └── java/dev/phonelink/companion/
    │       ├── MainActivity.kt                               # Modify: focus auto-sync + Send Clipboard button
    │       ├── protocol/
    │       │   ├── Messages.kt                               # Modify: CLIPBOARD_SYNC + "clipboard" capability
    │       │   └── Phase2Plan2Messages.kt                    # Create
    │       ├── clipboard/
    │       │   ├── ClipboardLoopGuard.kt                     # Create: pure SHA-256 guard, magic & sensitive check
    │       │   ├── ClipboardBridge.kt                        # Create: ClipboardManager + FileProvider + pruning
    │       │   ├── ClipboardSyncActivity.kt                  # Create: translucent focus-grabber reader
    │       │   └── PhoneLinkClipboardTileService.kt          # Create: Quick Settings TileService
    │       ├── transfer/ShareActivity.kt                     # Modify: accept text/plain clipboard share
    │       └── service/ConnectionForegroundService.kt        # Modify: clipboard wiring + notif action
    └── test/java/dev/phonelink/companion/
        ├── FrameCodecTest.kt                                 # Modify: 34 control vectors
        ├── Phase2Plan2MessagesTest.kt                        # Create
        ├── ClipboardBridgeTest.kt                            # Create
        └── ClipboardSyncFlowTest.kt                          # Create
```

---

## Tasks

### Task 1: Wire Protocol v1 §3e (`clipboard_sync`), Shared Vectors & `ClipboardLoopGuard`

**Files:**
- Modify: `docs/protocol.md`
- Modify: `shared/test-vectors/control_frames.json`
- Modify: `desktop/phonelink/state/models.py`
- Modify: `desktop/phonelink/net/server.py` (add `"clipboard"` capability)
- Create: `desktop/phonelink/clipboard/__init__.py`
- Create: `desktop/phonelink/clipboard/loop_guard.py`
- Modify: `desktop/tests/test_vectors.py`
- Create: `desktop/tests/test_clipboard_loop_guard.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Phase2Plan2Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/clipboard/ClipboardLoopGuard.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/Phase2Plan2MessagesTest.kt`

**Interfaces:**
- Produces:
  - Protocol §3e `clipboard_sync` key order: `content_type, text, mime_type, size_bytes, content_hash, transfer_id, source`
    - `content_type`: `"text" | "image"`
    - `text`: UTF-8 string `<= 262_144` UTF-8 bytes when `"text"`, `""` when `"image"`
    - `mime_type`: `"text/plain"` or `"image/png" | "image/jpeg" | "image/webp"`
    - `size_bytes`: `0..262_144` (text) or `1..20_971_520` (image)
    - `content_hash`: 64-char lowercase hex SHA-256
    - `transfer_id`: `""` (text) or valid `[A-Za-z0-9_-]{1,128}` (image)
    - `source`: `"desktop" | "android"`
  - `ClipboardLoopGuard` (Python & Kotlin): `record_remote(sha256_hex: str)`, `should_send_local(sha256_hex: str, *, force: bool = False) -> bool` (returns `False` if matches last remote hash when `force=False`, or last sent hash within duplicate window), `detect_image_mime(header: bytes) -> str | None` (checks PNG `\x89PNG\r\n\x1a\n`, JPEG `\xff\xd8\xff`, WebP `RIFF....WEBP`), `is_sensitive_clip(extras_flag: bool) -> bool`.
  - `hello.capabilities` adds `"clipboard"` on both Desktop and Android.

- [ ] **Step 1: Update `docs/protocol.md` (§3e, §7, §8) and append 2 vectors to `shared/test-vectors/control_frames.json` (`32` → `34`: UTF-8 text `"Hello 你好 📋"` and image reference with `transfer_id`).**
- [ ] **Step 2: Write failing tests** in `test_vectors.py`, `test_clipboard_loop_guard.py`, `FrameCodecTest.kt`, and `Phase2Plan2MessagesTest.kt` covering:
  - Exact hex parity for all 34 control vectors.
  - Rejection of text `> 262_144` UTF-8 bytes (multi-byte emoji test), image `> 20 MiB`, invalid MIME, invalid `content_hash`, invalid `transfer_id` for image.
  - Echo suppression on `record_remote(h)` followed by `should_send_local(h, force=False) == False`, while `force=True` still allows explicit user send of a different or re-sent clip.
  - Magic-byte detection for PNG, JPEG, WebP, and rejection of SVG/ELF/HTML bytes.
- [ ] **Step 3: Run tests to verify failure.**
- [ ] **Step 4: Implement** models, parsers, builders, `DEFAULT_CAPABILITIES`, and `ClipboardLoopGuard` on both platforms.
- [ ] **Step 5: Run tests to verify pass**, then commit: `feat(protocol): add clipboard_sync message, vectors, and loop guard`.

---

### Task 2: Desktop `DesktopClipboardManager` & `PhoneStateStore` Clipboard State

**Files:**
- Create: `desktop/phonelink/clipboard/manager.py`
- Modify: `desktop/phonelink/state/store.py`
- Modify: `desktop/tests/test_state_store.py`
- Create: `desktop/tests/test_clipboard_manager.py`

**Interfaces:**
- Consumes: `ClipboardLoopGuard`, `TransferManager` (`register_purpose_handler`, `queue_outgoing_bytes`), `models.py` (`ClipboardSyncPayload`, `build_clipboard_sync`).
- Produces:
  - `ClipboardState` dataclass: `content_type, text, mime_type, image_bytes, content_hash, source, applied_to_local`.
  - `StoreEvents`: add `clipboard_changed: bool = False`.
  - `PhoneStateStore`: `clipboard_state: ClipboardState | None`, `auto_clipboard_sync: bool` (default `True`), `set_clipboard_state(state)`, `set_auto_clipboard_sync(enabled)`.
  - `DesktopClipboardManager(transfer_manager, loop_guard, send_control, store, on_status_toast, clipboard_adapter=None)`: registers `purpose="clipboard_image"` handler (target temp file in `tempfile.mkdtemp`/cache dir, validates magic bytes + `<= 20 MiB`, deletes temp file after decoding bytes into memory/applying to `Gdk.Clipboard`), `async handle_clipboard_sync(payload)`, `apply_latest_to_local() -> bool`, `set_local_image(data: bytes, mime_type: str) -> bool` (records hash in `loop_guard` to prevent echo when called by Plan 3 Photos **Copy Image**), `send_local_clipboard(*, force: bool = True)`.

- [ ] **Step 1: Write failing tests** in `test_state_store.py` and `test_clipboard_manager.py` using a fake `ClipboardAdapter`:
  - Text sync writes local clipboard, updates `store.clipboard_state`, and suppresses echo on subsequent `send_local_clipboard(force=False)`.
  - Image sync pairs `clipboard_sync(content_type="image", transfer_id=...)` with `TransferManager` incoming commit, validates PNG magic bytes, applies image bytes to adapter, and removes temp file.
  - Corrupt/non-image bytes arriving via `clipboard_image` are rejected cleanly without calling adapter.
  - Unfocused adapter failure (`apply` returns `False`) preserves `clipboard_state` with `applied_to_local=False` so `apply_latest_to_local()` succeeds when focused later.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `store.py` updates and `desktop/phonelink/clipboard/manager.py` (uses `Gdk.Display.get_default().get_clipboard()` with `read_text_async` / `read_texture_async` → `save_to_png_bytes()`, `Gdk.ContentProvider.new_for_value` / `Gdk.Texture.new_from_bytes`; zero `gi` at import time via lazy import).
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add DesktopClipboardManager and clipboard store state`.

---

### Task 3: Desktop UI (`MainWindow` & `PhoneLinkApp` Plan 2 Wiring)

**Files:**
- Modify: `desktop/phonelink/ui/main_window.py`
- Modify: `desktop/phonelink/app.py`
- Modify: `desktop/tests/test_ui_widgets.py`
- Create: `desktop/tests/test_app_phase2_plan2.py`

**Interfaces:**
- Consumes: `DesktopClipboardManager`, `ClipboardState`, `PhoneStateStore`.
- Produces:
  - `MainWindow`:
    - Header bar **Send Clipboard** button (`edit-copy-symbolic`, tooltip `"Send Clipboard to Phone (Ctrl+Shift+V)"`, insensitive when disconnected).
    - Connects `notify::is-active` to invoke `on_window_focused()` when becoming active.
    - `Device` tab gains **Clipboard** `Adw.PreferencesGroup`: `Adw.SwitchRow` (`"Auto-Sync When Focused"`), `Adw.ActionRow` showing latest clip preview (`use_markup=False`, truncated safely to 120 chars or `"Image (PNG, X KB)"`), and **Copy Latest from Phone** button.
    - Methods: `set_clipboard_state(state: ClipboardState | None, *, auto_sync: bool)`.
  - `PhoneLinkApp`: registers `app.send-clipboard` (`<Primary><Shift>v`), routes `clipboard_sync` to `DesktopClipboardManager`, triggers `send_local_clipboard(force=False)` on window focus when `auto_clipboard_sync` is enabled, shows concise toasts (`"Clipboard sent"`, `"Clipboard image sent"`, `"Clipboard received from phone"`).

- [ ] **Step 1: Write failing tests** in `test_ui_widgets.py` and `test_app_phase2_plan2.py` verifying header button sensitivity, `use_markup=False` preview with `&`/`<` text, auto-sync switch callback, `Copy Latest from Phone` action, and `app.send-clipboard` routing.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `main_window.py` and `app.py` wiring.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add Send Clipboard UI and focus auto-sync`.

---

### Task 4: Android `FileProvider` & `ClipboardBridge`

**Files:**
- Create: `android/app/src/main/res/xml/file_provider_paths.xml`
- Modify: `android/app/src/main/AndroidManifest.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/clipboard/ClipboardBridge.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/ClipboardBridgeTest.kt`

**Interfaces:**
- Consumes: `ClipboardLoopGuard`, `TransferManager`, `Phase2Plan2Messages`.
- Produces:
  - `FileProvider` authority `"${applicationId}.fileprovider"` exposing `cache-path name="clipboard" path="clipboard/"`.
  - `ClipboardBridge`:
    - `pruneCacheDir(dir: File, maxFiles: Int = 5)` (deletes oldest files by `lastModified()`).
    - `readLocalClip(context, *, force: Boolean): LocalClip?` (checks `EXTRA_IS_SENSITIVE` on API 33+; supports text `<= 262_144` UTF-8 bytes and `image/*` URIs `<= 20 MiB` verified with `ClipboardLoopGuard.detectImageMime`).
    - `applyRemoteText(context, text: String, hashHex: String)` (records remote hash before calling `setPrimaryClip`).
    - `applyRemoteImage(context, file: File, mimeType: String, hashHex: String)` (validates magic + size, copies/renames into `cacheDir/clipboard/`, prunes to `<= 5`, sets `ClipData.newUri` via `FileProvider.getUriForFile`, records remote hash).

- [ ] **Step 1: Write failing JVM tests** in `ClipboardBridgeTest.kt` testing `pruneCacheDir` (8 files → keeps 5 newest), `EXTRA_IS_SENSITIVE` skip, text byte-length cap with multi-byte UTF-8, image magic rejection, and loop-guard echo suppression.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `file_provider_paths.xml`, manifest `<provider>`, and `ClipboardBridge.kt`.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(android): add FileProvider and ClipboardBridge`.

---

### Task 5: Android Triggers (`ClipboardSyncActivity`, Quick Settings Tile, Notification Action, Share Sheet Text) & Wiring

**Files:**
- Modify: `android/app/src/main/AndroidManifest.xml`
- Modify: `android/app/src/main/res/values/strings.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/clipboard/ClipboardSyncActivity.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/clipboard/PhoneLinkClipboardTileService.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/transfer/ShareActivity.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/ClipboardSyncFlowTest.kt`

**Interfaces:**
- Consumes: `ClipboardBridge`, `TransferManager`, `ConnectionForegroundService`.
- Produces:
  - `ClipboardSyncActivity`: translucent (`excludeFromRecents=true`, `launchMode=singleTop`), reads clipboard once on `onWindowFocusChanged(true)`, dispatches `ACTION_SEND_CLIPBOARD_DATA` (or image URI) to `ConnectionForegroundService`, shows concise toast, calls `finish()`.
  - `PhoneLinkClipboardTileService`: exported with `BIND_QUICK_SETTINGS_TILE`; on `onClick()` builds `PendingIntent.getActivity(..., FLAG_IMMUTABLE or FLAG_UPDATE_CURRENT)` targeting `ClipboardSyncActivity` and calls `startActivityAndCollapse(pendingIntent)` on API 34+ (fallback `startActivityAndCollapse(intent)` on API 31–33).
  - Ongoing connection notification (`id=1001`) gains `"Send Clipboard"` action targeting `ClipboardSyncActivity` **directly via `PendingIntent.getActivity(...)`** (NOT via a `BroadcastReceiver`) so Android 15 / HyperOS 3 treats it as a direct user tap.
  - `ShareActivity`: when `ACTION_SEND` carries `text/plain` with `EXTRA_TEXT` (and no `EXTRA_STREAM`), forwards text via `ConnectionForegroundService.sendClipboardText(context, text)`.
  - `MainActivity`: calls `ClipboardBridge` focus auto-sync on `onWindowFocusChanged(true)` (when connected) and adds **Send Clipboard** button on `DashboardScreen`.
  - `ConnectionForegroundService`: registers `purpose="clipboard_image"` handler on `TransferManager`, handles incoming `CLIPBOARD_SYNC`, and coordinates outgoing text/image sync (`clipboard_sync` sent alongside `TransferManager.enqueueOutgoing` for images).

- [ ] **Step 1: Write failing JVM tests** in `ClipboardSyncFlowTest.kt` verifying `clipboard_sync` routing for text vs image, `ShareActivity` text-vs-stream dispatch decision helper, and pending image correlation (matching `transfer_id`).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `ClipboardSyncActivity`, `PhoneLinkClipboardTileService`, manifest entries, `strings.xml`, `ShareActivity`, `MainActivity`, and `ConnectionForegroundService` wiring.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(android): add clipboard Quick Settings tile, notification action, and service wiring`.

---

### Task 6: Host Verification, Live Hardware Verification & `PROGRESS.md` Update

**Files:**
- Modify: `PROGRESS.md`

- [ ] **Step 1: Run full host automated suites.**
  - `cd desktop && python3 -m pytest -v`
  - `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop`
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug`
- [ ] **Step 2: Live-verify on Fedora Workstation 45 + Xiaomi 12 HyperOS 3:**
  - Bidirectional ASCII + UTF-8 emoji text sync (verify zero echo loop).
  - Bidirectional PNG screenshot image clipboard sync via `"transfer"` channel (`purpose="clipboard_image"`).
  - Android triggers: Quick Settings tile, ongoing notification `"Send Clipboard"` action, Share Sheet `text/plain`, and foreground **Send Clipboard** button.
  - Desktop triggers: **Send Clipboard** button (`Ctrl+Shift+V`), focus auto-sync, and **Copy Latest from Phone** while unfocused/hidden.
  - Confirm `EXTRA_IS_SENSITIVE` clip is skipped (not sent).
  - Confirm `cacheDir/clipboard/` holds `<= 5` files and zero crashes in `adb logcat -b crash -d`.
- [ ] **Step 3: Update `PROGRESS.md` and commit.**
  - Record tests, live hardware results, gotchas, and next plan (`Phase 2, Plan 3: Photos Gallery`).
