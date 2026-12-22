# Phase 2: Media & Productivity (File Transfer, Shared Clipboard, Photos Gallery) — Design Document

**Date:** 2026-12-22  
**Status:** Ready for User Review  
**Scope Size:** Phase 2 — Modular Delivery (3 Sequential Plans: Plan 1 → Plan 2 → Plan 3)  
**Parent Spec:** `docs/superpowers/specs/2026-12-01-phonelink-design.md`

---

## 1. Intent & Why

Phase 1 delivered pairing, mTLS 1.3 transport, device status, quick toggles, Now Playing media controls, notification sync/reply/filtering, and video-only screen mirroring with Accessibility remote control — all verified live on **Fedora Workstation 45 (GNOME / Wayland)** and **Xiaomi 12 (HyperOS 3 / Android 15–16)**.

Phase 2 delivers **Focused Phone Link parity** (Option 1) for everyday media and productivity tasks between the two devices — without cloud relays, paid services, Developer Options/ADB at runtime, Pillow, `wl-clipboard`, or bundled browser engines.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals (Option 1 — Focused Phone Link Parity)
1. **Plan 1 — Binary `transfer` Channel & Bidirectional File Transfer:**
   - Dedicated per-transfer mTLS 1.3 binary `"transfer"` channel multiplexed on port `54870/tcp` with single-pass SHA-256 integrity verification (`FLAG_EOF`), reusable by clipboard images (Plan 2) and full-res photos (Plan 3).
   - Bidirectional multi-file transfer with progress bars, cancellation, collision-free naming, and atomic commit (`~/Downloads/PhoneLink` on Fedora, `MediaStore.Downloads/PhoneLink` on Android).
   - Entry points: drag-and-drop (`Gtk.DropTarget` for `Gdk.FileList`) & file picker (`Gtk.FileDialog.open_multiple`) on Fedora; Android Share Sheet (`ACTION_SEND` / `ACTION_SEND_MULTIPLE`) & document picker (`OpenMultipleDocuments`) on Xiaomi 12.
2. **Plan 2 — Shared Clipboard (Text + Image):**
   - Bidirectional UTF-8 text (`<= 262_144` UTF-8 bytes) and image (`<= 20 MiB`, PNG/JPEG/WebP) clipboard sync with SHA-256 echo-loop suppression.
   - Practical OS-compliant sync triggers: focus auto-sync while either app is active, desktop **Send Clipboard** header button (`<Primary><Shift>v`), Android Quick Settings tile (`TileService`), ongoing notification **Send Clipboard** action, and Android Share Sheet `text/plain` support.
   - Respects Android `EXTRA_IS_SENSITIVE` (password manager clips are never synced) and Wayland unfocused clipboard limitations (latest remote clip cached in UI for one-click copy).
3. **Plan 3 — Photos Gallery (Read-Only, Images Only):**
   - Responsive paginated grid of recent phone images (`MediaStore.Images.Media`) with progressive JPEG thumbnails (`<= 49_152` bytes) and live `ContentObserver` refresh (`photos_changed`).
   - Full-resolution lightbox (`Adw.Dialog`) reusing the `"transfer"` channel (`purpose="photo"`) into a bounded LRU disk cache (`~/.cache/phonelink/photos/`, `<= 50` files and `<= 256 MiB`).
   - Actions: **Copy Image**, **Save As…**, **Open**, and non-blocking **drag-out** (`Gtk.DragSource` with `Gdk.FileList`).

### Non-Goals (Deferred or Excluded)
- **Videos in Photos Gallery:** Excluded in Phase 2 (images only; keeps thumbnails, decoding, and caching lightweight).
- **Album filtering / photo search:** Excluded in Phase 2 (single reverse-chronological recent feed).
- **Delete photo from phone (`createDeleteRequest`):** Excluded in Phase 2 (read-only gallery).
- **SMS messages & phone calls (Bluetooth HFP / PipeWire):** Deferred to Phase 3.
- **Cloud relay, cross-platform support, Google Play distribution, Instant Hotspot:** Inherited non-goals from the parent spec.

### Anti-Goals (Failure Conditions)
- **Silently dropping or corrupting files:** Partial/aborted/checksum-failed transfers must never leave `.part` files or `IS_PENDING=1` `MediaStore` rows behind.
- **Blocking the GTK4 main loop or breaking `control`/`media`:** Bulk transfers and photo fetches must never stall notifications, heartbeat pings, or screen mirroring. Closing or failing a `"transfer"` socket must never trigger control disconnect.
- **Fake/degraded drag-out:** Dragging a photo out of the gallery must never pass a low-res thumbnail disguised as the full-res file, nor block GTK synchronously on network I/O.
- **Clipboard echo loops or leaking passwords:** Remote writes must never echo back to the sender, and `EXTRA_IS_SENSITIVE` clips must never be transmitted.
- **External dependency drift:** Zero `pip`/virtualenv, zero Pillow, zero `wl-clipboard`, zero BouncyCastle, zero Chromium/WebKit, zero runtime ADB.

---

## 3. Platform Constraints

### Fedora Workstation 45 (GNOME / Wayland)
- **Pure system RPMs only:** `python3-gobject` (GTK4 / Libadwaita / `Gdk.Clipboard` / `Gdk.Texture` / `Gio.DBus`), `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`, `avahi-tools`, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`.
- **No silent background clipboard reads:** Mutter on Wayland restricts clipboard reads to focused windows (no `wlr-data-control` protocol, and we do not depend on `wl-clipboard`). When PhoneLink is hidden or unfocused, inbound remote clips are stored in `PhoneStateStore.clipboard_state` and applied immediately on the next focus or via the **Copy Latest from Phone** button.
- **Existing app lifecycle preserved:** `application_id = "dev.phonelink.Desktop"`, `DBusActivatable=true`, `set_hide_on_close(True)`, `self.hold()`, `Ctrl+Q` to quit, `use_markup=False` on dynamic Adwaita row titles/subtitles, and lazy `__getattr__` in `desktop/phonelink/ui/__init__.py`.

### Xiaomi 12 (HyperOS 3 / Android 15–16)
- **No listening socket on Android:** Android always initiates mTLS 1.3 TCP connections to Fedora `:54870` (including for `desktop_to_phone` transfers), avoiding LAN firewall rules and OEM background socket kills.
- **Android 15/16 background clipboard restriction:** Background apps cannot read the clipboard (background *writes* succeed). To read from the background when requested, **PhoneLinkClipboardTileService** and the ongoing notification's **Send Clipboard** action launch a brief translucent `ClipboardSyncActivity` that reads the clip inside `onWindowFocusChanged(true)` and finishes immediately.
- **API 34+ `TileService` rule:** Quick Settings tiles must call `startActivityAndCollapse(PendingIntent)` with `PendingIntent.FLAG_IMMUTABLE` (not the deprecated `Intent` overload).
- **`FileProvider` for clipboard images:** Android clipboard image writes require a `content://` URI granted via `FileProvider` (cached under `cacheDir/clipboard/`, pruned to `<= 5` files).
- **Zero-permission file saves:** `MediaStore.Downloads` with `IS_PENDING = 1` → stream → SHA-256 verify → `IS_PENDING = 0` requires no runtime storage permission on API 31–35.
- **Android 14/15 photo permissions:** Declares `READ_MEDIA_IMAGES`, `READ_MEDIA_VISUAL_USER_SELECTED`, and `READ_EXTERNAL_STORAGE` (`android:maxSdkVersion="32"`). Partial access (`READ_MEDIA_VISUAL_USER_SELECTED` without `READ_MEDIA_IMAGES`) must be treated as granted with `partial_access = true`, not denied.
- **HyperOS 3 Share Sheet URI permissions:** `ShareActivity` receives `ACTION_SEND`/`ACTION_SEND_MULTIPLE` and forwards `ClipData` with `FLAG_GRANT_READ_URI_PERMISSION` to `ConnectionForegroundService` so temporary URI grants survive activity finish.
- **Background service rule:** Reuse the existing `connectedDevice` foreground service (`ConnectionForegroundService`); never introduce `dataSync`.

---

## 4. Approaches Considered

### Bulk Transport (Files, Clipboard Images, Full-Res Photos)
1. **Option A — Base64 JSON chunks on `"control"`:** Simple framing, but inflates payload by 33%, competes with notifications/heartbeats/input events on a single socket, and blows up memory buffers under `MAX_FRAME_BYTES = 1_048_576`. **Rejected.**
2. **Option B (Selected) — Dedicated per-transfer mTLS 1.3 binary `"transfer"` channel on `:54870`:** Mirrors the proven Phase 1 Plan 3 `"media"` channel design. Android always dials Fedora `:54870`, sends `hello(channel="transfer", session_id=transfer_id)`, and streams `[u32_be len][u8 flags][u64_be offset][payload]` frames with single-pass SHA-256 inside `FLAG_EOF`. **Selected** because it isolates control traffic, handles 4 GiB files with constant memory, and is shared cleanly across Plans 1, 2, and 3 via `purpose`.
3. **Option C — Local HTTP/WebDAV server on Android:** Would require opening an Android listening port, managing separate auth tokens, and fighting HyperOS background/LAN restrictions. **Rejected.**

### Clipboard Sync Trigger Strategy
1. **Option A — AccessibilityService clipboard scraping or ADB `READ_LOGS`:** Violates anti-goals (runtime ADB or abusing Accessibility APIs) and is blocked on Android 15+. **Rejected.**
2. **Option B (Selected) — OS-sanctioned multi-trigger sync:** Focus auto-sync on both apps + desktop **Send Clipboard** header button + Android Quick Settings tile + ongoing notification **Send Clipboard** action + Share Sheet `text/plain`. **Selected** because it stays 100% policy-compliant, works reliably on HyperOS 3 + GNOME Wayland, and respects `EXTRA_IS_SENSITIVE`.

---

## 5. Architecture & Modular Plan Breakdown

### Shared Wire Protocol Progression (`docs/protocol.md` + `shared/test-vectors/`)
| Plan | `docs/protocol.md` Sections | Added Capability | New Control Messages | `control_frames.json` Vectors | New Binary Vectors |
|---|---|---|---|---|---|
| Plan 1 | §3d, §6b, §7, §8 | `"files"` | `transfer_offer`, `transfer_accept`, `transfer_cancel`, `transfer_complete` | `28` → `32` | `transfer_frames.json` (3 valid + invalid matrix) |
| Plan 2 | §3e, §7, §8 | `"clipboard"` | `clipboard_sync` (text + image vectors) | `32` → `34` | — (reuses `transfer_frames.json`) |
| Plan 3 | §3f, §7, §8 | `"photos"` | `photos_list_request`, `photos_list_response`, `photo_thumbnail_request`, `photo_thumbnail_response`, `photo_download_request`, `photos_changed` | `34` → `40` | — (reuses `transfer_frames.json`) |

### Unified Binary `transfer` Channel (`docs/protocol.md` §6b)
```text
+------------+----------+---------------+-------------------------+
| u32_be len | u8 flags | u64_be offset | payload bytes           |
| (4 bytes)  | (1 byte) | (8 bytes)     | (`len - 9` bytes)       |
+------------+----------+---------------+-------------------------+
```
- `TRANSFER_HEADER_OVERHEAD = 9`, `MIN_TRANSFER_FRAME_BYTES = 9`, `MAX_TRANSFER_FRAME_BYTES = 1_048_576`, `DEFAULT_TRANSFER_CHUNK_BYTES = 65_536`.
- `flags = 0x00` (`DATA`): `1..1_048_567` bytes payload, strictly contiguous `offset == expected_offset`.
- `flags = 0x01` (`FLAG_EOF`): exactly `32` bytes raw SHA-256 payload (`len == 41`), `offset == expected_size_bytes`.
- `flags = 0x02` (`FLAG_ABORT`): `0` bytes payload (`len == 9`).
- `flags = 0x03` and reserved bits (`flags & ~0x03 != 0`): rejected before payload allocation.
- `purpose` size caps: `"file"` `<= 4_294_967_296` bytes (4 GiB), `"clipboard_image"` `<= 20_971_520` bytes (20 MiB), `"photo"` `<= 104_857_600` bytes (100 MiB).

### UI Additions (Both Platforms)
- **Fedora `MainWindow` (`Adw.ViewStack`):** `Screen` | `Photos` | `Files` | `Device`
  - Header bar gains **Send Clipboard** icon button (`edit-copy-symbolic`, shortcut `<Primary><Shift>v`).
  - `Files` tab (`FilesView`): drop target, **Send Files…**, **Open Downloads**, **Clear Finished**, active/completed transfer list with progress bars and Cancel buttons.
  - `Photos` tab (`PhotosView` + `PhotoLightboxDialog`): Refresh, Load More, responsive `Gtk.FlowBox`, partial-access banner, permission-denied status page, hover/click prefetch, `Gtk.DragSource`, lightbox with **Copy Image**, **Save As…**, **Open**.
  - `Device` tab: new **Clipboard** `Adw.PreferencesGroup` with **Auto-Sync When Focused** switch, latest clip preview (`use_markup=False`), and **Copy Latest from Phone** button.
- **Android Companion App:**
  - `DashboardScreen`: adds **Send Files**, **Send Clipboard**, and compact **Recent Transfers** card.
  - `OnboardingScreen`: adds live **Photos Access** status card (`All Photos` / `Selected Photos` / `Not granted`).
  - `ShareActivity`: handles `ACTION_SEND` / `ACTION_SEND_MULTIPLE` for files (Plan 1) and `text/plain` (Plan 2).
  - `ClipboardSyncActivity`: translucent focus-grabber for background clipboard read.
  - `PhoneLinkClipboardTileService`: Quick Settings tile (`startActivityAndCollapse(PendingIntent)` on API 34+).
  - Ongoing connection notification (`id=1001`): gains **Send Clipboard** action button in Plan 2.

### Execution & Verification Plan
Execute plans sequentially on dedicated branches (matching Phase 1), delegating well-scoped tasks to **Helium** workers to conserve tokens while keeping strict verification after each plan:
1. **Desktop tests:** `cd desktop && python3 -m pytest -v`
2. **Android tests & host APK build:** `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug`
3. **Desktop file check:** `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop`
4. **Live hardware verification:** Fedora Workstation 45 + Xiaomi 12 HyperOS 3 (`adb install -r` from host build, zero crashes in `adb logcat -b crash -d`), updating `PROGRESS.md` after each plan.

### Plan Files
- [2026-12-22-phase2-plan1-file-transfer.md](file:///home/helel/Projects/PhoneLink/docs/superpowers/plans/2026-12-22-phase2-plan1-file-transfer.md)
- [2026-12-22-phase2-plan2-shared-clipboard.md](file:///home/helel/Projects/PhoneLink/docs/superpowers/plans/2026-12-22-phase2-plan2-shared-clipboard.md)
- [2026-12-22-phase2-plan3-photos-gallery.md](file:///home/helel/Projects/PhoneLink/docs/superpowers/plans/2026-12-22-phase2-plan3-photos-gallery.md)

---

## 6. What's Left to the Builder
- Exact GTK4 progress throttling interval (`~100 ms` or `>= 1%` delta) and thumbnail concurrency batch size (`20` IDs per `photo_thumbnail_request`, matching the protocol limit).
- Whether `PhotosView` triggers `photos_list_request` lazily on first tab visit (`notify::visible-child-name`) or immediately on connect (Plan 3 specifies lazy on first tab visit + refresh button).
- Exact visual polish/spacing within existing Libadwaita and Material 3 styles.
