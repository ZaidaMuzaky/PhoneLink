# Phase 2, Plan 3: Photos Gallery (Read-Only, Images Only) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a read-only, images-only Photos Gallery tab to Fedora PhoneLink showing recent Xiaomi 12 photos with keyset-paginated thumbnails, live refresh on new captures, a full-resolution lightbox, Copy Image, Save As…, Open, and non-blocking drag-out reusing the `"transfer"` channel.

**Architecture:** Extends the canonical PhoneLink v1 wire protocol (`docs/protocol.md` §3f) with 6 control messages (`photos_list_request`, `photos_list_response`, `photo_thumbnail_request`, `photo_thumbnail_response`, `photo_download_request`, `photos_changed`), expanding `control_frames.json` from `34` to `40` vectors. Android `PhotoRepository` queries `MediaStore.Images.Media` with keyset cursor pagination (`"<date_added_sec>:<id>"`), handles Android 14/15 full vs partial (`READ_MEDIA_VISUAL_USER_SELECTED`) permissions, serves JPEG thumbnails (`<= 49_152` bytes), and streams full-resolution photos over Plan 1's `"transfer"` channel (`purpose="photo"`). Desktop stores full-res photos in a bounded LRU `PhotoDiskCache` (`~/.cache/phonelink/photos/`, `<= 50` files, `<= 256 MiB`) and renders `PhotosView` + `PhotoLightboxDialog` natively with GTK4 / Libadwaita (zero Pillow).

**Tech Stack:**
- **Desktop (Fedora Workstation 45):** Pure Fedora 45 system RPMs only (`python3-gobject` GTK4 / Libadwaita / `Gdk.Texture` / `Gdk.FileList` / `Gtk.DragSource` / `Gtk.FileDialog` / `Gtk.FileLauncher`, `python3-pytest`, `python3-pytest-asyncio`). Zero `pip`/virtualenv, zero Pillow, zero Chromium/WebKit.
- **Android (Xiaomi 12 / HyperOS 3):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `MediaStore.Images.Media`, `ContentResolver.loadThumbnail`, `ContentObserver`, `kotlinx.serialization`, JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-22-phase2-design.md`

---

## Global Constraints

- **Prerequisites:** Phase 2 Plan 1 (`transfer` channel, `TransferManager`) and Plan 2 (`clipboard_sync`, `DesktopClipboardManager` for **Copy Image** reuse) are implemented and verified.
- **Option 1 Scope Lock:** Images only (no videos), single recent reverse-chronological feed (no album picker), read-only (no delete-from-phone).
- **Zero Cost (\$0) & Pure Dependencies:** Zero `pip`/virtualenv, zero Pillow, zero `wl-clipboard`, zero Chromium/WebKit, zero BouncyCastle, zero runtime ADB.
- **Android Permissions:** Declare `READ_MEDIA_IMAGES`, `READ_MEDIA_VISUAL_USER_SELECTED`, and `READ_EXTERNAL_STORAGE` (`android:maxSdkVersion="32"`). Partial access (`GRANTED_SELECTED`) is valid and must surface `permission_granted = true, partial_access = true`.
- **GNOME Wayland Safety:** Keep `use_markup=False` on dynamic filenames/subtitles, `GLib.idle_add` wrappers returning `False`, lazy `__getattr__` in `desktop/phonelink/ui/__init__.py`, and never block the GTK4 main loop on network I/O.

## Review Focus

1. **Android 14/15 partial photo access:** `READ_MEDIA_VISUAL_USER_SELECTED` without `READ_MEDIA_IMAGES` must resolve to `PhotoPermissionState.GRANTED_SELECTED` (`permission_granted=true, partial_access=true`) with an informational banner on Desktop, while full denial shows a clear permission-required `Adw.StatusPage` (pinned in Tasks 3 and 4).
2. **Equal-timestamp burst photo pagination:** Keyset cursor `"<date_added_sec>:<id>"` (`ORDER BY DATE_ADDED DESC, _ID DESC`) handles multiple photos captured in the same second without skipping or duplicating items, and rejects malformed cursors cleanly (pinned in Tasks 1 and 4).
3. **Thumbnail safety & size budget:** Android compresses/downscales thumbnails to JPEG `<= 49_152` raw bytes per `photo_thumbnail_response`; Desktop validates JPEG/PNG magic bytes and `<= 49_152` decoded byte cap before calling `Gdk.Texture.new_from_bytes` (pinned in Tasks 1, 2, and 4).
4. **Bounded LRU `PhotoDiskCache`:** Full-res downloads live under `~/.cache/phonelink/photos/` capped at `50` files and `268_435_456` bytes (256 MiB) with safe `photo_id`-derived filenames and atomic commit, never polluting `~/Downloads/PhoneLink` unless the user clicks **Save As…** (pinned in Task 2).
5. **Non-blocking, honest `Gtk.DragSource` & undecodable format fallback:** Drag-out never blocks GTK synchronously and never drags a thumbnail pretending to be the full photo — if cached full-res is available (aided by hover/click prefetch), it provides `Gdk.FileList`; otherwise it triggers download and shows a toast. If `Gdk.Texture.new_from_filename(...)` cannot decode a downloaded full-res file (e.g., `.heic` on stock Fedora 45 without a HEIC loader), `PhotoLightboxDialog` gracefully falls back to displaying the cached JPEG thumbnail with a clear inline note while keeping **Save As…** and **Open** enabled (pinned in Tasks 3 and 5).

---

## File Structure

```text
PhoneLink/
├── docs/
│   ├── protocol.md                                           # Modify: add §3f, update §7 & §8
│   └── superpowers/plans/
│       └── 2026-12-22-phase2-plan3-photos-gallery.md         # Create: this plan
├── shared/test-vectors/
│   └── control_frames.json                                   # Modify: 34 -> 40 valid vectors (+6 photos)
├── desktop/
│   ├── phonelink/
│   │   ├── app.py                                            # Modify: lazy page fetch, thumb batches, download/copy/save
│   │   ├── net/server.py                                     # Modify: add "photos" to DEFAULT_CAPABILITIES
│   │   ├── state/
│   │   │   ├── models.py                                     # Modify: Phase 2 Plan 3 models/parsers/builders
│   │   │   └── store.py                                      # Modify: photos list, thumb LRU, photos_changed
│   │   ├── photos/
│   │   │   ├── __init__.py                                   # Create
│   │   │   └── cache.py                                      # Create: bounded LRU PhotoDiskCache
│   │   └── ui/
│   │       ├── __init__.py                                   # Modify: lazy export PhotosView, PhotoLightboxDialog
│   │       ├── photos_view.py                                # Create: PhotosView + PhotoLightboxDialog
│   │       └── main_window.py                                # Modify: add Photos tab (Screen | Photos | Files | Device)
│   └── tests/
│       ├── test_vectors.py                                   # Modify: 40 vectors + 6 photos types
│       ├── test_phase2_plan3_protocol.py                     # Create
│       ├── test_photo_cache.py                               # Create
│       ├── test_state_store.py                               # Modify: photos & thumb LRU tests
│       ├── test_ui_widgets.py                                # Modify: PhotosView & MainWindow tab tests
│       └── test_app_phase2_plan3.py                          # Create
└── android/app/src/
    ├── main/
    │   ├── AndroidManifest.xml                               # Modify: READ_MEDIA_IMAGES / VISUAL_USER_SELECTED
    │   └── java/dev/phonelink/companion/
    │       ├── MainActivity.kt                               # Modify: photos runtime permission launcher
    │       ├── protocol/
    │       │   ├── Messages.kt                               # Modify: 6 MessageTypes + "photos" capability
    │       │   └── Phase2Plan3Messages.kt                    # Create
    │       ├── photos/
    │       │   ├── PhotoCursor.kt                            # Create: pure keyset cursor parser/formatter
    │       │   └── PhotoRepository.kt                        # Create: MediaStore query, loadThumbnail, ContentObserver
    │       ├── ui/
    │       │   ├── PermissionChecker.kt                      # Modify: PhotoPermissionState
    │       │   └── OnboardingScreen.kt                       # Modify: live Photos Access status card
    │       └── service/ConnectionForegroundService.kt        # Modify: wire PhotoRepository & photos_changed
    └── test/java/dev/phonelink/companion/
        ├── FrameCodecTest.kt                                 # Modify: 40 control vectors
        ├── Phase2Plan3MessagesTest.kt                        # Create
        ├── PhotoRepositoryTest.kt                            # Create
        └── PermissionCheckerTest.kt                          # Modify: PhotoPermissionState coverage
```

---

## Tasks

### Task 1: Wire Protocol v1 §3f (6 Photos Messages), Shared Vectors & Typed Models

**Files:**
- Modify: `docs/protocol.md`
- Modify: `shared/test-vectors/control_frames.json`
- Modify: `desktop/phonelink/state/models.py`
- Modify: `desktop/phonelink/net/server.py` (add `"photos"` capability)
- Modify: `desktop/tests/test_vectors.py`
- Create: `desktop/tests/test_phase2_plan3_protocol.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Phase2Plan3Messages.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/Phase2Plan3MessagesTest.kt`

**Interfaces:**
- Produces:
  - Protocol §3f key orders:
    1. `photos_list_request`: `limit, cursor` (`limit: 1..100`, `cursor: "" | "<date_added_sec>:<id>"`)
    2. `photos_list_response`: `permission_granted, partial_access, photos, next_cursor, has_more`; item keys: `photo_id, filename, mime_type, size_bytes, width, height, date_taken_ms`
    3. `photo_thumbnail_request`: `photo_ids, max_dim` (`1..20` IDs, `max_dim: 96..512`)
    4. `photo_thumbnail_response`: `photo_id, mime_type, width, height, data_b64, error` (`data_b64` decoded `<= 49_152` bytes; `error: "" | "not_found" | "permission_denied" | "decode_error"`)
    5. `photo_download_request`: `transfer_id, photo_id`
    6. `photos_changed`: `reason` (`"media_store_changed" | "permission_changed"`)
  - `hello.capabilities` adds `"photos"` on both platforms.
  - Typed dataclasses/builders/parsers in `models.py` and `Phase2Plan3Messages.kt` (Android uses `java.util.Base64`).

- [ ] **Step 1: Update `docs/protocol.md` (§3f, §7, §8) and append 6 vectors to `shared/test-vectors/control_frames.json` (`34` → `40`).**
- [ ] **Step 2: Write failing tests** in `test_vectors.py`, `test_phase2_plan3_protocol.py`, `FrameCodecTest.kt`, and `Phase2Plan3MessagesTest.kt` covering exact hex parity, `limit` bounds, `1..20` thumbnail ID cap, `max_dim` bounds, `49_152`-byte thumbnail cap, and `photo_id` / `transfer_id` validation.
- [ ] **Step 3: Run tests to verify failure.**
- [ ] **Step 4: Implement** models, parsers, builders, and `"photos"` capability on both platforms.
- [ ] **Step 5: Run tests to verify pass**, then commit: `feat(protocol): add Phase 2 Plan 3 photos messages and test vectors`.

---

### Task 2: Desktop `PhotoDiskCache` & `PhoneStateStore` Photos / Thumbnail LRU State

**Files:**
- Create: `desktop/phonelink/photos/__init__.py`
- Create: `desktop/phonelink/photos/cache.py`
- Modify: `desktop/phonelink/state/store.py`
- Create: `desktop/tests/test_photo_cache.py`
- Modify: `desktop/tests/test_state_store.py`

**Interfaces:**
- Consumes: `models.py` (`PhotoItem`, `PhotosListResponse`, `PhotoThumbnailResponse`).
- Produces:
  - `PhotoDiskCache(cache_dir: Path, max_files: int = 50, max_bytes: int = 268_435_456)`:
    - `safe_path_for(photo_id: str, mime_type: str) -> Path` (uses SHA-256 hex digest of `photo_id` + validated extension `.jpg`/`.png`/`.webp`/`.heic` so zero traversal is possible).
    - `get(photo_id: str) -> Path | None` (updates LRU recency / `os.utime` when present).
    - `prepare_part_path(photo_id: str, mime_type: str) -> Path`.
    - `commit_part(photo_id: str, mime_type: str, part_path: Path) -> Path` (atomic `os.replace`, enforces `max_files` & `max_bytes` LRU eviction deleting oldest entries).
    - `remove(photo_id: str) -> None`.
  - `StoreEvents`: add `photos_changed: bool = False`, `photo_thumbnail_ready: str | None = None`, `photos_refresh_needed: bool = False`.
  - `PhoneStateStore`: `photos: list[PhotoItem]`, `photos_permission_granted: bool`, `photos_partial_access: bool`, `photos_next_cursor: str`, `photos_has_more: bool`, `get_photo_thumbnail(photo_id: str) -> bytes | None` (LRU `max_thumbs=240`, validates JPEG `\xff\xd8\xff` or PNG `\x89PNG\r\n\x1a\n` magic & `<= 49_152` bytes), `reset_photos()`.

- [ ] **Step 1: Write failing tests** in `test_photo_cache.py` and `test_state_store.py`:
  - `PhotoDiskCache` enforces `max_files` eviction (insert 55 → 50 remain, oldest evicted).
  - `PhotoDiskCache` enforces `max_bytes` eviction (small budget test).
  - `safe_path_for("../../evil", "image/jpeg")` stays inside `cache_dir`.
  - `PhoneStateStore` appends paginated results without duplicating `photo_id`, rejects bad thumbnail magic/oversized bytes, evicts thumbnails past `max_thumbs`, and emits `photos_refresh_needed` on `photos_changed`.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `cache.py` and `store.py` updates.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add bounded PhotoDiskCache and photos store state`.

---

### Task 3: Desktop GTK4 `PhotosView`, `PhotoLightboxDialog` & `MainWindow` Tab

**Files:**
- Create: `desktop/phonelink/ui/photos_view.py`
- Modify: `desktop/phonelink/ui/__init__.py`
- Modify: `desktop/phonelink/ui/main_window.py`
- Modify: `desktop/tests/test_ui_widgets.py`

**Interfaces:**
- Consumes: `PhotoItem`, `PhotoDiskCache` lookup callback.
- Produces:
  - `PhotoLightboxDialog(Adw.Dialog)`: displays full-res `Gdk.Texture` (or spinner while downloading with Cancel), metadata subtitle (`use_markup=False`), and buttons **Copy Image**, **Save As…** (`Gtk.FileDialog.save`), and **Open** (`Gtk.FileLauncher`). If `Gdk.Texture.new_from_filename(...)` fails to decode the downloaded file (e.g., `.heic` on stock Fedora 45), fall back gracefully to displaying the cached JPEG thumbnail with an inline note (e.g., `"Preview unavailable for this format — use Save As or Open"`) while keeping **Save As…** and **Open** enabled for the full-res cached file.
  - `PhotosView(Gtk.Box)`: callbacks `on_refresh`, `on_load_more`, `on_request_thumbnails(photo_ids: list[str])`, `on_prefetch_photo(photo_id: str)`, `on_open_photo(photo: PhotoItem)`, `on_copy_photo(photo: PhotoItem)`, `on_save_photo(photo: PhotoItem)`, `on_drag_unready(photo: PhotoItem)`, `cached_path_lookup: Callable[[str], Path | None]`.
    - States: Disconnected (`Adw.StatusPage`), Permission required (`Adw.StatusPage`), Empty (`Adw.StatusPage`), Grid (`Gtk.FlowBox` with `Load More` button + partial-access `Adw.Banner` when `partial_access=True`).
    - Tile hover (`Gtk.EventControllerMotion`) invokes `on_prefetch_photo(photo.photo_id)`.
    - `Gtk.DragSource` `prepare`: returns `Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list([Gio.File.new_for_path(str(cached))]))` **only** when `cached_path_lookup(photo.photo_id)` returns an existing file; otherwise invokes `on_drag_unready(photo)` and returns `None` (no thumbnail masquerading, no blocking).
    - Methods: `set_connection_status`, `set_photos(photos, *, permission_granted, partial_access, has_more, thumb_lookup)`, `update_thumbnail(photo_id, data)`, `open_lightbox(photo, local_path=None)`.
  - `MainWindow`: inserts `"photos"` (`"Photos"`, icon `folder-pictures-symbolic`) between `"screen"` and `"files"` (`Screen` | `Photos` | `Files` | `Device`), exposes `on_tab_changed(name: str)` and `set_photos(...)` / `update_photo_thumbnail(...)`.
  - `ui/__init__.py`: lazy export `PhotosView` and `PhotoLightboxDialog`.

- [ ] **Step 1: Write failing tests** in `test_ui_widgets.py` covering disconnected/denied/partial-access/grid states, `use_markup=False` filenames, `Load More` visibility, drag-prepare returning `None` + calling `on_drag_unready` when uncached, `PhotoLightboxDialog` falling back to thumbnail with **Save As…**/**Open** enabled when full-res decode fails (e.g., `.heic`), and `MainWindow` tab order `["screen", "photos", "files", "device"]`.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** `photos_view.py`, `ui/__init__.py`, and `main_window.py`.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add PhotosView grid, lightbox, and MainWindow tab`.

---

### Task 4: Android `PhotoCursor`, `PhotoRepository`, Permissions & Onboarding Card

**Files:**
- Modify: `android/app/src/main/AndroidManifest.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/photos/PhotoCursor.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/photos/PhotoRepository.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/PermissionChecker.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/OnboardingScreen.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/PhotoRepositoryTest.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/PermissionCheckerTest.kt`

**Interfaces:**
- Consumes: `Phase2Plan3Messages`, `TransferSource`.
- Produces:
  - `PhotoCursor`: `format(dateAddedSec: Long, id: Long): String`, `parse(raw: String): ParsedCursor?` (strictly non-negative longs, returns `null` for malformed non-empty strings).
  - `PhotoPermissionState` enum: `GRANTED_ALL`, `GRANTED_SELECTED`, `DENIED`.
  - `PermissionChecker.checkPhotoPermission(context): PhotoPermissionState` (checks `READ_MEDIA_IMAGES` → `GRANTED_ALL`, else API 34+ `READ_MEDIA_VISUAL_USER_SELECTED` → `GRANTED_SELECTED`, else `DENIED`; on API 31–32 checks `READ_EXTERNAL_STORAGE`).
  - `OnboardingStatus`: adds `photoPermissionState: PhotoPermissionState = PhotoPermissionState.DENIED`.
  - `PhotoRepository(context, permissionChecker)`:
    - `listPhotos(limit: Int, cursor: String): PhotosListResponsePayload` (`MediaStore.Images.Media.EXTERNAL_CONTENT_URI`, ordered `DATE_ADDED DESC, _ID DESC`, strict keyset filter `(DATE_ADDED < ?) OR (DATE_ADDED = ? AND _ID < ?)`).
    - `loadThumbnail(photoId: String, maxDim: Int): PhotoThumbnailResponsePayload` (uses `contentResolver.loadThumbnail`, compresses JPEG iteratively lowering quality/dimensions until `<= 49_152` raw bytes, encodes with `java.util.Base64`).
    - `openTransferSource(photoId: String): TransferSource?`.
    - `startObserving(onChanged: (String) -> Unit)` / `stopObserving()` (debounces `ContentObserver` notifications by `750 ms`).
  - `OnboardingScreen`: adds live **Photos Access** status card (`All Photos` / `Selected Photos` / `Not granted`) with **Grant** / **Manage** action invoking the runtime permission launcher in `MainActivity`.

- [ ] **Step 1: Write failing JVM tests** in `PhotoRepositoryTest.kt` and `PermissionCheckerTest.kt` covering:
  - `PhotoCursor` round-trip, equal-timestamp keyset ordering, and malformed cursor rejection.
  - Pure JPEG budget helper shrinking oversized buffers until `<= 49_152` bytes.
  - `PermissionChecker` mapping for `GRANTED_ALL`, `GRANTED_SELECTED`, and `DENIED` (helper testable without Android framework).
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** manifest permissions, `PhotoCursor.kt`, `PhotoRepository.kt`, `PermissionChecker.kt`, `OnboardingScreen.kt`, and `MainActivity.kt` permission launcher.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(android): add PhotoRepository, keyset pagination, and partial photo permission UX`.

---

### Task 5: End-to-End Plan 3 Wiring (Desktop `PhoneLinkApp` & Android `ConnectionForegroundService`)

**Files:**
- Modify: `desktop/phonelink/app.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Create: `desktop/tests/test_app_phase2_plan3.py`

**Interfaces:**
- Consumes: `PhotoDiskCache`, `PhotosView`, `TransferManager`, `DesktopClipboardManager` (for **Copy Image**), `PhotoRepository`.
- Produces:
  - Desktop `PhoneLinkApp`:
    - Registers `purpose="photo"` handler on `TransferManager` targeting `PhotoDiskCache` (`prepare_part_path` / `commit_part` / unlink on abort).
    - Lazily sends `photos_list_request(limit=40, cursor="")` on first visit to `"photos"` tab; batches `photo_thumbnail_request` in chunks of `<= 20` IDs.
    - Handles `on_prefetch_photo`, `on_open_photo`, `on_copy_photo` (reuses `DesktopClipboardManager.set_local_image(data, mime_type)` so copying a photo does not echo back to Android), `on_save_photo` (`Gtk.FileDialog.save` copying cached file), `on_drag_unready` (starts download + toast `"Downloading photo… drag again when ready"`), and debounced reload on `photos_changed`.
  - Android `ConnectionForegroundService`:
    - Wires `PhotoRepository` `ContentObserver` to emit `photos_changed("media_store_changed")` while connected.
    - Handles `PHOTOS_LIST_REQUEST`, `PHOTO_THUMBNAIL_REQUEST` (streams one `photo_thumbnail_response` per ID), and `PHOTO_DOWNLOAD_REQUEST` (opens `TransferSource` and enqueues `TransferManager.enqueueOutgoing(source, purpose="photo", transferId=req.transferId)`, replying `transfer_accept(accepted=false, reason="not_found")` if missing).

- [ ] **Step 1: Write failing tests** in `test_app_phase2_plan3.py` verifying lazy fetch on `"photos"` tab switch, thumbnail batch splitting (`25` IDs → batches of `20` and `5`), `purpose="photo"` caching without `~/Downloads/PhoneLink` writes or file-received notifications, **Save As…** copy, and `photos_changed` refresh.
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement** wiring in `desktop/phonelink/app.py` and `ConnectionForegroundService.kt`.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat: wire Phase 2 Plan 3 Photos Gallery end to end`.

---

### Task 6: Host Verification, Live Hardware Verification & `PROGRESS.md` Update

**Files:**
- Modify: `PROGRESS.md`

- [ ] **Step 1: Run full host automated suites.**
  - `cd desktop && python3 -m pytest -v`
  - `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop`
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug`
- [ ] **Step 2: Live-verify on Fedora Workstation 45 + Xiaomi 12 HyperOS 3:**
  - Verify **Denied**, **Selected Photos** (`partial_access=true` banner), and **All Photos** permission states.
  - Verify paginated grid + **Load More** + progressive JPEG thumbnail rendering.
  - Take a live photo on Xiaomi 12 camera → verify `photos_changed` refreshes the Fedora grid automatically.
  - Open lightbox → verify full-res `"transfer"` download into `~/.cache/phonelink/photos/` (and NOT `~/Downloads/PhoneLink`).
  - Verify **Copy Image**, **Save As…**, **Open**, and **drag-out** to Nautilus (both uncached toast path and cached full-res drag path).
  - Verify zero desktop errors and zero crashes in `adb logcat -b crash -d`.
- [ ] **Step 3: Update `PROGRESS.md` and commit.**
  - Mark Phase 2 Plans 1–3 complete with verified test counts and live hardware evidence; note readiness for Phase 3 (SMS & Calls).
