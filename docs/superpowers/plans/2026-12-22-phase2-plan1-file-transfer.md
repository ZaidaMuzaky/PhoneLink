# Phase 2, Plan 1: Binary `transfer` Channel & Bidirectional File Transfer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a reusable, isolated mTLS 1.3 binary `"transfer"` channel on port `54870/tcp` with single-pass SHA-256 verification and build bidirectional multi-file transfer (progress, cancel, atomic commit, drag-and-drop/picker on Fedora, Share Sheet/picker on Xiaomi 12).

**Architecture:** Extends the PhoneLink v1 wire protocol (`docs/protocol.md` §3d + §6b) and `shared/test-vectors/` with 4 control messages (`transfer_offer`, `transfer_accept`, `transfer_cancel`, `transfer_complete`) and binary chunk framing (`transfer_frames.json`). Android always initiates the mTLS `"transfer"` socket to Fedora `:54870` (even for `desktop_to_phone`), authenticated by `hello(channel="transfer", session_id=transfer_id)`. Both platforms implement a `TransferManager` with pluggable `purpose` handlers (`"file"` now; `"clipboard_image"` in Plan 2; `"photo"` in Plan 3), `MAX_CONCURRENT_TRANSFERS = 4`, `.part` / `MediaStore.Downloads(IS_PENDING=1)` atomic commits, and zero interference with `"control"` or `"media"`.

**Tech Stack:**
- **Desktop (Fedora Workstation 45):** Pure Fedora 45 system RPMs only (`python3-gobject` GTK4 / Libadwaita / `Gio`, `python3-cryptography`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`). Zero `pip`/virtualenv, zero Pillow, zero `wl-clipboard`, zero Chromium/WebKit.
- **Android (Xiaomi 12 / HyperOS 3):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `AndroidKeyStore` ECDSA P-256 (zero BouncyCastle), `MediaStore.Downloads`, JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-22-phase2-design.md`

---

## Global Constraints

- **Target Platforms:** Fedora Workstation 45 (GNOME / Wayland, `firewalld`, PipeWire) + Xiaomi 12 HyperOS 3 (Android 15–16).
- **Zero Cost (\$0) & Pure Dependencies:** Desktop uses Fedora 45 system RPMs only (`python3-gobject`, GTK4, Libadwaita, `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`, `avahi-tools`, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`). Zero `pip`/virtualenv, zero `dbus-next`, zero Pillow, zero Chromium/WebKit, zero `wl-clipboard`. Android uses native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `AndroidKeyStore` ECDSA P-256 (zero BouncyCastle), JUnit 4.
- **Zero Runtime ADB:** No runtime ADB or Developer Options dependency.
- **Android Foreground Service Rule:** Use the existing `connectedDevice` FGS (`ConnectionForegroundService`); never use `dataSync`.
- **GNOME Wayland Lifecycle:** Keep `application_id = "dev.phonelink.Desktop"`, `DBusActivatable=true`, `set_hide_on_close(True)`, `self.hold()`, `Ctrl+Q` to quit, `use_markup=False` on dynamic Adwaita widgets, and lazy `__getattr__` in `desktop/phonelink/ui/__init__.py`.
- **Canonical Wire Protocol:** Single source of truth in `docs/protocol.md` + `shared/test-vectors/`. Control JSON uses `separators=(",", ":")`, `ensure_ascii=False`, **integers only (no floats)**, envelope key order `v, id, type, ts, payload`, `MAX_FRAME_BYTES = 1_048_576`.
- **Android JVM Tests & Host Builds:** Use `java.util.Base64` if needed (never `android.util.Base64` in JVM-tested classes). Build host-signed APKs with `JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug`.

## Review Focus

1. **Pre-allocation length & flag validation in binary transfer framing:** Reject `len < 9`, `len > 1_048_576`, `len >= 2_147_483_648` (`0x80000000`), `flags == 0x03`, reserved bits (`flags & ~0x03 != 0`), `DATA` with 0 payload bytes, `FLAG_EOF` with payload length `!= 32`, and `FLAG_ABORT` with payload length `!= 0` before allocating payload buffers (pinned in Task 1).
2. **Filename & `transfer_id` sanitization + collision deduplication:** Reject path traversal (`../`, `\\`, `/`), NUL bytes, leading dots, and overlong names (`> 255` UTF-8 bytes while preserving extension); deduplicate collisions as `name (1).ext`; strictly validate `transfer_id` against `^[A-Za-z0-9_-]{1,128}$` (pinned in Tasks 1, 2, and 4).
3. **Single-pass SHA-256 mismatch & abort/disconnect rollback:** On checksum mismatch, wrong offset, `FLAG_ABORT`, or dropped socket, delete the `.part` file on Desktop and the `IS_PENDING=1` `MediaStore` row on Android, never commit a partial file, and never trigger `on_connection_change(False, ...)` on `"control"` (pinned in Tasks 2 and 4).
4. **Zero-byte files & concurrency queueing:** A 0-byte file sends `0` `DATA` frames followed by 1 `FLAG_EOF(offset=0, sha256=sha256(b""))` and completes cleanly; dropping 10+ files respects `MAX_CONCURRENT_TRANSFERS = 4` by queueing extras rather than spawning unbounded sockets (pinned in Tasks 2 and 4).
5. **Android Share Sheet URI permission lifecycle & disconnected feedback:** `ShareActivity` must forward `ClipData` with `FLAG_GRANT_READ_URI_PERMISSION` to `ConnectionForegroundService` so `content://` reads succeed after the translucent activity finishes, and surface a clear toast/error when no desktop is connected (pinned in Task 6).

---

## File Structure

```text
PhoneLink/
├── docs/
│   ├── protocol.md                                           # Modify: add §3d, §6b, update §7 & §8
│   └── superpowers/plans/
│       └── 2026-12-22-phase2-plan1-file-transfer.md          # Create: this plan
├── shared/test-vectors/
│   ├── control_frames.json                                   # Modify: 28 -> 32 valid vectors (+4 Plan 1)
│   └── transfer_frames.json                                  # Create: 3 valid + invalid matrix
├── desktop/
│   ├── phonelink/
│   │   ├── app.py                                            # Modify: wire TransferManager + GNotification
│   │   ├── protocol/
│   │   │   └── transfer_framing.py                           # Create: binary transfer frame codec
│   │   ├── state/
│   │   │   ├── models.py                                     # Modify: Phase 2 Plan 1 models/parsers/builders
│   │   │   └── store.py                                      # Modify: transfers state & events
│   │   ├── net/
│   │   │   └── server.py                                     # Modify: isolate channel="transfer" + "files" cap
│   │   ├── transfer/
│   │   │   ├── __init__.py                                   # Create
│   │   │   ├── naming.py                                     # Create: pure sanitize_filename & dedupe helper
│   │   │   └── manager.py                                    # Create: Desktop TransferManager
│   │   └── ui/
│   │       ├── __init__.py                                   # Modify: lazy export FilesView
│   │       ├── files_view.py                                 # Create: GTK4 FilesView widget
│   │       └── main_window.py                                # Modify: add Files tab
│   └── tests/
│       ├── test_vectors.py                                   # Modify: 32 control + transfer_frames.json
│       ├── test_phase2_plan1_protocol.py                     # Create
│       ├── test_transfer_channel.py                          # Create
│       ├── test_transfer_manager.py                          # Create
│       ├── test_state_store.py                               # Modify: transfer state tests
│       ├── test_ui_widgets.py                                # Modify: FilesView & MainWindow tab tests
│       └── test_app_phase2_plan1.py                          # Create
└── android/app/src/
    ├── main/
    │   ├── AndroidManifest.xml                               # Modify: declare ShareActivity
    │   └── java/dev/phonelink/companion/
    │       ├── MainActivity.kt                               # Modify: Send Files picker + Recent Transfers card
    │       ├── protocol/
    │       │   ├── Messages.kt                               # Modify: 4 MessageTypes + "files" capability
    │       │   ├── Phase2Plan1Messages.kt                    # Create
    │       │   └── TransferFrameCodec.kt                     # Create
    │       ├── net/
    │       │   └── TransferClient.kt                         # Create: mTLS 1.3 binary transfer client
    │       ├── transfer/
    │       │   ├── TransferNaming.kt                         # Create: pure filename/id sanitization
    │       │   ├── TransferBridge.kt                         # Create: StateFlow of active/recent transfers
    │       │   ├── ShareIntentParser.kt                      # Create: pure ACTION_SEND / MULTIPLE parser
    │       │   ├── ShareActivity.kt                          # Create: translucent Share Sheet entrypoint
    │       │   └── TransferManager.kt                        # Create: Android TransferManager + MediaStore
    │       └── service/
    │           └── ConnectionForegroundService.kt            # Modify: wire TransferManager & send-file intents
    └── test/java/dev/phonelink/companion/
        ├── FrameCodecTest.kt                                 # Modify: 32 control vectors
        ├── Phase2Plan1MessagesTest.kt                        # Create
        ├── TransferFrameCodecTest.kt                         # Create
        ├── TransferManagerTest.kt                            # Create
        └── ShareIntentParserTest.kt                          # Create
```

---

## Tasks

### Task 1: Wire Protocol v1 §3d/§6b, Shared Test Vectors, Typed Models & Binary Transfer Codecs

**Files:**
- Modify: `docs/protocol.md`
- Modify: `shared/test-vectors/control_frames.json`
- Create: `shared/test-vectors/transfer_frames.json`
- Create: `desktop/phonelink/protocol/transfer_framing.py`
- Create: `desktop/phonelink/transfer/__init__.py`
- Create: `desktop/phonelink/transfer/naming.py`
- Modify: `desktop/phonelink/state/models.py`
- Modify: `desktop/tests/test_vectors.py`
- Create: `desktop/tests/test_phase2_plan1_protocol.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Phase2Plan1Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/TransferFrameCodec.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/transfer/TransferNaming.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/Phase2Plan1MessagesTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/TransferFrameCodecTest.kt`

**Interfaces:**
- Consumes: `desktop/phonelink/protocol/framing.py` (`ProtocolError`, `make_message`); `android/.../protocol/Messages.kt` (`Envelope`, `makeEnvelope`, `ProtocolException`).
- Produces:
  - Protocol §3d keys (strict order):
    - `transfer_offer`: `transfer_id, direction, purpose, filename, mime_type, size_bytes, photo_id`
      - `transfer_id`: `^[A-Za-z0-9_-]{1,128}$`
      - `direction`: `"phone_to_desktop" | "desktop_to_phone"`
      - `purpose`: `"file" | "clipboard_image" | "photo"`
      - `size_bytes`: int `0..4_294_967_296` (per-purpose caps: `"file"` 4 GiB, `"clipboard_image"` 20 MiB, `"photo"` 100 MiB)
    - `transfer_accept`: `transfer_id, accepted, reason` (`reason`: `"ok" | "rejected" | "too_large" | "busy" | "unsupported" | "storage_error" | "not_found"`)
    - `transfer_cancel`: `transfer_id, reason` (`reason`: `"user_cancelled" | "disconnected" | "io_error" | "checksum_mismatch" | "timeout"`)
    - `transfer_complete`: `transfer_id, status, bytes_transferred, sha256, saved_name, error` (`status`: `"completed" | "failed" | "cancelled"`)
  - Desktop `transfer_framing.py`: `TRANSFER_FLAG_DATA = 0x00`, `TRANSFER_FLAG_EOF = 0x01`, `TRANSFER_FLAG_ABORT = 0x02`, `TRANSFER_VALID_FLAGS_MASK = 0x03`, `TRANSFER_HEADER_OVERHEAD = 9`, `MIN_TRANSFER_FRAME_BYTES = 9`, `MAX_TRANSFER_FRAME_BYTES = 1_048_576`, `DEFAULT_TRANSFER_CHUNK_BYTES = 65_536`, `TransferPacket(flags: int, offset: int, data: bytes)`, `encode_transfer_frame(flags: int, offset: int, data: bytes) -> bytes`, `async def read_transfer_frame(reader: asyncio.StreamReader, max_bytes: int = MAX_TRANSFER_FRAME_BYTES) -> TransferPacket`.
  - Desktop `naming.py`: `is_valid_transfer_id(transfer_id: str) -> bool`, `sanitize_filename(raw_name: str, fallback: str = "file") -> str`, `unique_destination_path(directory: Path, filename: str) -> Path`.
  - Desktop `models.py`: `PHASE2_PLAN1_MESSAGE_TYPES`, `TRANSFER_MAX_BYTES_BY_PURPOSE`, `TransferOffer`, `TransferAccept`, `TransferCancel`, `TransferComplete`, `parse_transfer_*`, `build_transfer_*`.
  - Android `TransferFrameCodec.kt`: `FLAG_DATA = 0x00`, `FLAG_EOF = 0x01`, `FLAG_ABORT = 0x02`, `HEADER_OVERHEAD = 9`, `MIN_TRANSFER_FRAME_BYTES = 9`, `MAX_TRANSFER_FRAME_BYTES = 1_048_576`, `DEFAULT_CHUNK_BYTES = 65_536`, `TransferFrame(flags: Int, offset: Long, data: ByteArray)`, `encode(frame)`, `read(input, maxBytes)`.
  - Android `TransferNaming.kt`: `isValidTransferId(id: String): Boolean`, `sanitizeFilename(rawName: String, fallback: String = "file"): String`, `deduplicateName(existingNames: Set<String>, filename: String): String`.
  - Android `Phase2Plan1Messages.kt`: `TransferOfferPayload`, `TransferAcceptPayload`, `TransferCancelPayload`, `TransferCompletePayload` with `fromJsonObject` / `toEnvelope`.
  - `hello.capabilities` adds `"files"` on Android `Messages.kt` (desktop adds it in Task 2).

- [ ] **Step 1: Update `docs/protocol.md` (§3d, §6b, §7, §8) and generate `shared/test-vectors/control_frames.json` (28→32, including non-ASCII `"旅行写真 2026.jpg"`) and `shared/test-vectors/transfer_frames.json` (3 valid: `data_chunk`, `eof_sha256`, `abort_stream`, plus invalid lengths `[0, 8, 1048577, 2147483648]`, invalid flags `[3, 4, 255]`, `invalid_data_payload_lengths: [0]`, `invalid_eof_payload_lengths: [0, 31, 33]`, `invalid_abort_payload_lengths: [1]`).**
- [ ] **Step 2: Write failing tests** in `desktop/tests/test_vectors.py`, `desktop/tests/test_phase2_plan1_protocol.py`, `android/.../FrameCodecTest.kt`, `android/.../Phase2Plan1MessagesTest.kt`, and `android/.../TransferFrameCodecTest.kt` covering:
  - Exact hex parity for all 32 control vectors and 3 transfer vectors.
  - Pre-allocation rejection of every invalid length/flag/payload-size matrix entry.
  - `sanitize_filename` / `TransferNaming.sanitizeFilename` for `"../etc/passwd"`, `"a/b\\c.txt"`, `"..hidden"`, `"bad\u0000name.png"`, `""`, and 300-byte UTF-8 names preserving `.jpg` extension.
  - `unique_destination_path` collision naming (`report.pdf` → `report (1).pdf` → `report (2).pdf`).
  - `is_valid_transfer_id` rejecting spaces, `/`, `..`, empty, and `> 128` chars.
- [ ] **Step 3: Run tests to verify failure.**
  - `cd desktop && python3 -m pytest tests/test_vectors.py tests/test_phase2_plan1_protocol.py -v`
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest --tests "*.FrameCodecTest" --tests "*.Phase2Plan1MessagesTest" --tests "*.TransferFrameCodecTest"`
- [ ] **Step 4: Implement** `transfer_framing.py`, `naming.py`, `models.py` extensions, `Messages.kt` (`"files"` + 4 `MessageTypes`), `Phase2Plan1Messages.kt`, `TransferFrameCodec.kt`, and `TransferNaming.kt`. Validate `(flags & ~0x03) == 0`, `flags != 0x03`, and payload length rules **before** allocating payload buffers.
- [ ] **Step 5: Run tests to verify pass**, then commit: `feat(protocol): add Phase 2 Plan 1 transfer framing, messages, and test vectors`.

---

### Task 2: Desktop `ControlServer` `channel="transfer"` Routing & `TransferManager`

**Files:**
- Modify: `desktop/phonelink/net/server.py`
- Create: `desktop/phonelink/transfer/manager.py`
- Create: `desktop/tests/test_transfer_channel.py`
- Create: `desktop/tests/test_transfer_manager.py`

**Interfaces:**
- Consumes: `transfer_framing.py`, `naming.py`, `models.py` (`TransferOffer`, `TransferAccept`, `TransferCancel`, `TransferComplete`, builders).
- Produces:
  - `ControlServer`: adds `"files"` to `DEFAULT_CAPABILITIES`, optional constructor param `on_transfer_connected: Callable[[str, str, asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]] | None = None`, `transfer_idle_timeout: float = 60.0`. Routes `hello(channel="transfer", session_id=transfer_id)` **without** inserting into `self._active`, **without** pinging, and **without** firing `on_connection_change`. Validates `is_valid_transfer_id(session_id)` before invoking callback.
  - `TransferRecord` dataclass: `transfer_id, direction, purpose, filename, mime_type, size_bytes, bytes_transferred, state ("queued"|"offering"|"transferring"|"completed"|"failed"|"cancelled"), saved_path, error`.
  - `TransferManager(downloads_dir: Path, send_control: Callable[[dict], Awaitable[None]], on_update: Callable[[TransferRecord], None], on_completed: Callable[[TransferRecord], None] | None = None, max_concurrent: int = 4, chunk_bytes: int = DEFAULT_TRANSFER_CHUNK_BYTES)`.
  - Methods: `register_purpose_handler(purpose: str, *, prepare_target, on_committed, on_cleanup)`, `async handle_control_message(message: dict) -> bool`, `async handle_transfer_socket(device_id: str, transfer_id: str, reader, writer) -> None`, `async queue_outgoing_files(paths: list[Path]) -> list[str]`, `async queue_outgoing_bytes(data: bytes, *, purpose: str, filename: str, mime_type: str, transfer_id: str | None = None) -> str`, `async cancel_transfer(transfer_id: str, reason: str = "user_cancelled") -> None`, `async cancel_all(reason: str = "disconnected") -> None`, `records() -> list[TransferRecord]`, `clear_finished() -> None`.

- [ ] **Step 1: Write failing tests** in `desktop/tests/test_transfer_channel.py` and `desktop/tests/test_transfer_manager.py`:
  - `test_transfer_socket_does_not_affect_control_or_media`: opening/closing/aborting `channel="transfer"` never invokes `on_connection_change(False, ...)`.
  - `test_transfer_channel_rejects_invalid_session_id`: closes socket cleanly without calling `on_transfer_connected`.
  - `test_incoming_file_roundtrip_and_sha256_verified`: streams chunks → `FLAG_EOF` → verifies exact file bytes in `downloads_dir` and `transfer_complete(status="completed")`.
  - `test_zero_byte_file_incoming_and_outgoing`: 0 `DATA` frames + 1 `FLAG_EOF(offset=0, sha256(b""))` succeeds cleanly.
  - `test_sha256_mismatch_deletes_part_and_fails`: `.part` file removed, destination absent, `transfer_complete(status="failed")`.
  - `test_non_contiguous_offset_and_abort_delete_part`: immediately removes `.part`, no partial commit.
  - `test_collision_deduplication_and_traversal_sanitization`: saves `doc.txt`, then `doc (1).txt`, never escapes `downloads_dir`.
  - `test_concurrency_limit_queues_ten_files`: verifies active concurrent sockets never exceed `4` while all `10` eventually complete.
  - `test_cancel_all_on_disconnect_cleans_part_files`: active incoming transfer cleans `.part` and marks `"cancelled"`.
  - `test_pluggable_purpose_handler_invoked`: custom `purpose="photo"` handler receives target path and commit hook without touching `~/Downloads/PhoneLink`.
- [ ] **Step 2: Run tests to verify failure.**
  - `cd desktop && python3 -m pytest tests/test_transfer_channel.py tests/test_transfer_manager.py -v`
- [ ] **Step 3: Implement** `ControlServer` `"transfer"` routing in `desktop/phonelink/net/server.py` (track transfer tasks in `self._transfer_tasks` closed by `reset_connections()` / `stop()`) and `desktop/phonelink/transfer/manager.py` (streaming SHA-256 `hashlib.sha256()`, atomic `.part` → `os.replace`, throttled progress callbacks at `>= 100 ms` or completion, `asyncio.Semaphore(max_concurrent)` for outgoing queueing).
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add isolated transfer channel and TransferManager`.

---

### Task 3: Desktop `PhoneStateStore` Transfer State, GTK4 `FilesView` & `MainWindow` Tab

**Files:**
- Modify: `desktop/phonelink/state/store.py`
- Create: `desktop/phonelink/ui/files_view.py`
- Modify: `desktop/phonelink/ui/__init__.py`
- Modify: `desktop/phonelink/ui/main_window.py`
- Modify: `desktop/tests/test_state_store.py`
- Modify: `desktop/tests/test_ui_widgets.py`

**Interfaces:**
- Consumes: `TransferRecord` from `phonelink.transfer.manager`.
- Produces:
  - `StoreEvents`: add `transfers_changed: bool = False`.
  - `PhoneStateStore`: `transfers` property (`list[TransferRecord]`, most recent first), `upsert_transfer(record: TransferRecord) -> StoreEvents`, `clear_finished_transfers() -> StoreEvents`.
  - `FilesView(Gtk.Box)`: constructor kwargs `on_send_files: Callable[[list[Path]], None]`, `on_cancel_transfer: Callable[[str], None]`, `on_clear_finished: Callable[[], None]`, `on_open_downloads: Callable[[], None]`. Methods: `set_connection_status(connected: bool, device_label: str | None = None)`, `set_transfers(records: list[TransferRecord])`. Includes `Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)` and `Gtk.FileDialog.open_multiple`. All dynamic filenames/errors use `use_markup=False`.
  - `MainWindow`: adds `on_send_files`, `on_cancel_transfer`, `on_clear_finished_transfers`, `on_open_downloads` optional callbacks; adds `"files"` (`"Files"`, icon `folder-documents-symbolic`) page to `self._view_stack`; exposes `set_transfers(records)`.
  - `ui/__init__.py`: lazy export `FilesView` (keeping `phonelink.ui` importable without `gi`).

- [ ] **Step 1: Write failing tests** in `desktop/tests/test_state_store.py` and `desktop/tests/test_ui_widgets.py`:
  - `PhoneStateStore` upsert, progress update, `clear_finished_transfers` preserving active records, and `on_disconnected` leaving completed records intact while marking in-flight records cancelled via `TransferManager`.
  - `FilesView` renders disconnected empty state, active progress row (`Cancel` button triggers callback), completed row (`Open` / `Clear Finished`), and escapes `&`/`<` safely in filenames.
  - `MainWindow` exposes `Screen`, `Files`, and `Device` pages and forwards `set_transfers`.
- [ ] **Step 2: Run tests to verify failure.**
  - `cd desktop && python3 -m pytest tests/test_state_store.py tests/test_ui_widgets.py -v`
- [ ] **Step 3: Implement** `store.py`, `files_view.py`, `ui/__init__.py`, and `main_window.py` changes.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): add FilesView tab and transfer state store`.

---

### Task 4: Android `TransferClient`, `TransferBridge` & `TransferManager` (`MediaStore.Downloads`)

**Files:**
- Create: `android/app/src/main/java/dev/phonelink/companion/net/TransferClient.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/transfer/TransferBridge.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/transfer/TransferManager.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/TransferManagerTest.kt`

**Interfaces:**
- Consumes: `ControlClient` internal mTLS helpers (`buildSslContext`, `PinnedClientKeyManager`, `PinnedServerTrustManager`, `openTlsSocket`), `TransferFrameCodec`, `TransferNaming`, `Phase2Plan1Messages`.
- Produces:
  - `TransferClient`: `connect(host, port, expectedServerSha256, transferId, network = null): Result<TransferSession>` where `TransferSession` exposes `sendFrame(frame: TransferFrame)`, `readFrame(): TransferFrame`, and `close()`.
  - `TransferRecord`: `transferId, direction, purpose, filename, mimeType, sizeBytes, bytesTransferred, state, error`.
  - `TransferBridge`: `transfers: StateFlow<List<TransferRecord>>`, `update(record)`, `clearFinished()`.
  - `TransferTarget` interface (`outputStream`, `commit()`, `abort()`, `savedName`) and `TransferSource` interface (`filename`, `mimeType`, `sizeBytes`, `photoId`, `openInputStream()`).
  - `TransferManager(connector, storage, sendControl, maxConcurrent = 4, chunkBytes = TransferFrameCodec.DEFAULT_CHUNK_BYTES)` with `registerPurposeHandler`, `handleControlMessage(envelope)`, `enqueueOutgoing(source, purpose = "file", transferId = null)`, `cancelTransfer(transferId, reason = "user_cancelled")`, `cancelAll(reason = "disconnected")`.
  - `AndroidMediaStoreStorage(context)`: writes `MediaStore.Downloads` with `RELATIVE_PATH = "Download/PhoneLink"`, `IS_PENDING = 1` during write, `IS_PENDING = 0` on `commit()`, and `contentResolver.delete(uri, null, null)` on `abort()`.

- [ ] **Step 1: Write failing JVM unit tests** in `TransferManagerTest.kt` using in-memory `PipedInputStream`/`PipedOutputStream` and fake `TransferStorage`:
  - `incomingFileVerifiedAndCommitted`: exact byte match + `commit()` called once + `transfer_complete("completed")`.
  - `incomingZeroByteFileCommitted`: 0 `DATA` frames + `FLAG_EOF(offset=0, sha256(b""))`.
  - `incomingChecksumMismatchAbortsWithoutCommit`: `abort()` called, `commit()` never called, `transfer_complete("failed")`.
  - `incomingAbortFrameCleansUp`: `abort()` called, `commit()` never called, `transfer_complete("cancelled")`.
  - `outgoingStreamsChunksAndCompletes`: validates contiguous offsets and exact SHA-256 in `FLAG_EOF`.
  - `concurrencyLimitEnforcedForTenFiles`: max simultaneous active transfers `<= 4`.
- [ ] **Step 2: Run tests to verify failure.**
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest --tests "*.TransferManagerTest"`
- [ ] **Step 3: Implement** `TransferClient.kt`, `TransferBridge.kt`, and `TransferManager.kt`.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(android): add TransferClient and MediaStore TransferManager`.

---

### Task 5: Desktop End-to-End Plan 1 Wiring in `PhoneLinkApp`

**Files:**
- Modify: `desktop/phonelink/app.py`
- Create: `desktop/tests/test_app_phase2_plan1.py`

**Interfaces:**
- Consumes: `ControlServer` (`on_transfer_connected`), `TransferManager`, `MainWindow` (`set_transfers`), `PhoneStateStore` (`upsert_transfer`, `clear_finished_transfers`).
- Produces: `PhoneLinkApp` initializes `self._downloads_dir = Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or (Path.home() / "Downloads")) / "PhoneLink"`, wires `TransferManager` into `ControlServer`, marshals progress/completion onto GLib via wrapper functions returning `False`, sends a native GNOME `GNotification` when a `purpose == "file"` transfer completes (only for `"file"`, not clipboard/photo), opens `~/Downloads/PhoneLink` via `Gio.AppInfo.launch_default_for_uri`, and calls `cancel_all("disconnected")` on control disconnect / shutdown.

- [ ] **Step 1: Write failing tests** in `desktop/tests/test_app_phase2_plan1.py` (using headless/fake GTK objects matching `test_app_plan3.py` so tests run cleanly without display leaks):
  - Inbound `transfer_offer` routes to `TransferManager.handle_control_message`.
  - Completion of `purpose="file"` triggers notification + toast; non-file purpose skips file-received notification.
  - Control disconnect cancels active transfers without crashing.
  - `GLib.idle_add` callbacks always return `False`.
- [ ] **Step 2: Run tests to verify failure.**
  - `cd desktop && python3 -m pytest tests/test_app_phase2_plan1.py -v`
- [ ] **Step 3: Wire `TransferManager` in `desktop/phonelink/app.py`.**
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(desktop): wire file transfers into PhoneLinkApp`.

---

### Task 6: Android `ShareActivity`, Manifest, `ConnectionForegroundService` & `DashboardScreen` Wiring

**Files:**
- Modify: `android/app/src/main/AndroidManifest.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/transfer/ShareIntentParser.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/transfer/ShareActivity.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/ShareIntentParserTest.kt`

**Interfaces:**
- Consumes: `TransferManager`, `TransferBridge`, `ConnectionForegroundService.sendFiles(context, uris)`.
- Produces:
  - `ShareIntentParser.extractStreamUris(action, singleStream, multipleStreams, clipDataUris): List<String>` (deduplicated, skips blank/non-content/non-file URIs).
  - `ShareActivity`: translucent activity (`Theme.Translucent.NoTitleBar`, `excludeFromRecents=true`, `exported=true`) declaring `ACTION_SEND` (`*/*`) and `ACTION_SEND_MULTIPLE` (`*/*`). Copies URIs into a `ClipData` attached to the service `Intent` with `FLAG_GRANT_READ_URI_PERMISSION`, starts `ConnectionForegroundService` (`ACTION_SEND_FILES`), shows toast (`"Sending N file(s) to desktop…"` or `"Connect to desktop first to send files"` if disconnected), and finishes.
  - `ConnectionForegroundService`: handles `ACTION_SEND_FILES`, routes `TRANSFER_OFFER`/`TRANSFER_ACCEPT`/`TRANSFER_CANCEL`/`TRANSFER_COMPLETE` to `TransferManager`, cancels active transfers on disconnect, and updates transfer progress notification (`id=1004`, channel `phonelink_transfers`, `IMPORTANCE_LOW`).
  - `DashboardScreen`: adds **Send Files** button (`ActivityResultContracts.OpenMultipleDocuments`) and compact **Recent Transfers** card observing `TransferBridge.transfers`.

- [ ] **Step 1: Write failing JVM tests** in `ShareIntentParserTest.kt` verifying `ACTION_SEND`, `ACTION_SEND_MULTIPLE`, `ClipData` fallback, deduplication, and empty/unsupported intents.
- [ ] **Step 2: Run tests to verify failure.**
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest --tests "*.ShareIntentParserTest"`
- [ ] **Step 3: Implement** `ShareIntentParser.kt`, `ShareActivity.kt`, manifest entries, `ConnectionForegroundService.kt` wiring, and `DashboardScreen` UI.
- [ ] **Step 4: Run tests to verify pass**, then commit: `feat(android): wire Share Sheet, Send Files picker, and transfer service`.

---

### Task 7: Host Verification, Live Hardware Verification & `PROGRESS.md` Update

**Files:**
- Modify: `PROGRESS.md`

- [ ] **Step 1: Run full host automated suites.**
  - `cd desktop && python3 -m pytest -v` (all tests pass, 0 skipped)
  - `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop` (exit 0)
  - `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug` (BUILD SUCCESSFUL, host debug keystore)
- [ ] **Step 2: Live-verify on Fedora Workstation 45 + Xiaomi 12 HyperOS 3** (`adb install -r` host-signed APK):
  - Transfer 0-byte file, non-ASCII filename (`"旅行写真 2026.jpg"`), and multi-file batch (`>= 6` files to exercise `MAX_CONCURRENT_TRANSFERS=4`) in both directions.
  - Verify exact SHA-256 checksum parity on `~/Downloads/PhoneLink` and `/sdcard/Download/PhoneLink`.
  - Verify mid-transfer Cancel on a `>= 20 MB` file leaves zero `.part` files on Fedora and zero `IS_PENDING=1` rows on Android, and keeps `control` notifications/status alive.
  - Verify Android Share Sheet (`ACTION_SEND` & `ACTION_SEND_MULTIPLE`) and Fedora drag-and-drop (`Gdk.FileList`).
  - Confirm zero desktop errors and zero crashes in `adb logcat -b crash -d`.
- [ ] **Step 3: Update `PROGRESS.md` and commit.**
  - Record tests, live hardware results, gotchas, and next plan (`Phase 2, Plan 2: Shared Clipboard`).
