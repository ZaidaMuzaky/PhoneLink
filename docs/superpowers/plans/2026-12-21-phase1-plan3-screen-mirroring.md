# Phase 1, Plan 3: Screen Mirroring & Remote Control Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement low-latency, video-only phone screen mirroring (H.264 Constrained Baseline over a dedicated mTLS 1.3 binary media channel into GStreamer + GTK4 `gtk4paintablesink`) and remote control (`tap`, `swipe`, `scroll`, `nav_action`, `text_input` via Android `AccessibilityService`) between Fedora Workstation 45 and Xiaomi 12 HyperOS 3.

**Architecture:** Extends the canonical PhoneLink v1 wire protocol (`docs/protocol.md` + `shared/test-vectors/`) with 5 Plan 3 control messages (`screen_start`, `screen_stop`, `screen_config`, `request_keyframe`, `input_event`) using integer-only fixed-point coordinates (`0..10000`) and activates the binary H.264 media channel (`media_frames.json`). On Fedora, `ControlServer` routes `channel="media"` to dedicated binary frame callbacks isolated from control state, feeding a GStreamer `VideoPipeline` (`H264StreamGate` SPS/PPS caching + keyframe gating + hardware/OpenH264 fallback) rendered inside a new `ScreenView` widget on `MainWindow`. On Xiaomi 12, `ScreenCaptureActivity` requests full-display `MediaProjection` (`createConfigForDefaultDisplay()` on API 34+) and launches a separate `mediaProjection` foreground service (`ScreenCaptureForegroundService`) that encodes H.264 Constrained Baseline (`KEY_MAX_B_FRAMES = 0`) over `MediaClient`, while `PhoneLinkAccessibilityService` executes gestures, global navigation, and text entry.

**Tech Stack:**
- **Desktop (Fedora Workstation 45):** Pure Fedora 45 system RPMs only (`python3-gobject` GTK4 / Libadwaita / GStreamer 1.0, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`, `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`). Zero `pip`/virtualenv, zero `dbus-next`, zero Pillow, zero Chromium/WebKit.
- **Android (Xiaomi 12 / HyperOS 3):** Native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `AndroidKeyStore` ECDSA P-256 (zero BouncyCastle), `MediaProjection` + `VirtualDisplay` + `MediaCodec`, `AccessibilityService`, JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-01-phonelink-design.md`

---

## Global Constraints

- **Target Platforms:** Fedora Workstation 45 (GNOME / Wayland, `firewalld`, PipeWire) + Xiaomi 12 HyperOS 3 (Android 15–16).
- **Zero Cost (\$0) & Pure Dependencies:** Desktop uses Fedora 45 system RPMs only (`python3-gobject`, GTK4, Libadwaita, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`, `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`). Zero `pip`/virtualenv, zero `dbus-next`, zero Pillow, zero Chromium/WebKit. Android uses native Kotlin + Jetpack Compose (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `AndroidKeyStore` ECDSA P-256 (zero BouncyCastle), JUnit 4.
- **Zero Runtime ADB:** No runtime ADB or Developer Options dependency.
- **Android Foreground Service Rules:** Keep `connectedDevice` FGS for sync; use a separate `mediaProjection` FGS (`ScreenCaptureForegroundService`) started **only after** `MediaProjection` consent returns `RESULT_OK`, and call `ServiceCompat.startForeground(..., FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)` **before** `getMediaProjection(...)`. Never use `dataSync`.
- **H.264 Codec Compatibility:** Encode H.264 Constrained Baseline profile (`AVCProfileConstrainedBaseline` / `AVCProfileBaseline`) with `KEY_MAX_B_FRAMES = 0` for out-of-the-box stock Fedora `openh264dec` compatibility.
- **Canonical Wire Protocol:** Single source of truth in `docs/protocol.md` + `shared/test-vectors/`. Control JSON uses `separators=(",", ":")`, `ensure_ascii=False`, **integers only (no floats)**, envelope key order `v, id, type, ts, payload`, `MAX_FRAME_BYTES = 1_048_576`. Normalized screen coordinates are fixed-point integers `0..10000`.
- **Backwards Compatibility:** All existing Plan 1 & Plan 2 tests (`test_vectors.py`, `test_ui_widgets.py`, `test_app_plan2.py`, `test_server.py`, `FrameCodecTest.kt`, `PermissionCheckerTest.kt`) must remain valid or cleanly extended.

## Review Focus

1. **Integer-only wire coordinates & bounds rejection:** `input_event` coordinates use fixed-point `0..10000` (scroll deltas `-10000..10000`); floats, booleans, or out-of-range ints raise `ProtocolError` / `ProtocolException` on both sides.
2. **Binary media frame length & flag validation before allocation:** Media framing rejects `len < 10`, `len > 4_194_304`, `len >= 2_147_483_648` (`0x80000000`), and reserved flag bits (`flags & ~0x03 != 0`) before allocating payload buffers, validated against `shared/test-vectors/media_frames.json`.
3. **Media channel isolation in `ControlServer`:** Closing or superseding a `channel="media"` socket MUST NOT trigger `on_connection_change(False, ...)` or tear down the active `"control"` session / notifications; media connections use dedicated `on_media_frame` and `on_media_connection_change` callbacks and no JSON ping loop.
4. **SPS/PPS caching & keyframe gating + battery-safe teardown:** `VideoPipeline` caches `FLAG_CONFIG` (`SPS/PPS`) and drops pre-keyframe delta frames until config+IDR arrive so `openh264dec` never stalls; hiding/closing `MainWindow`, quitting `PhoneLinkApp`, or disconnecting control automatically stops streaming (`screen_stop("user_stopped")`) and resets `VideoPipeline`.
5. **Android `MediaProjection` & HyperOS 3 safety:** `ScreenCaptureActivity` uses `MediaProjectionConfig.createConfigForDefaultDisplay()` on API 34+ (fallback on API 31–33), `ScreenCaptureForegroundService` starts only after `RESULT_OK` and registers `MediaProjection.Callback.onStop()`, `screen_start` while phone is locked returns `screen_stop("phone_locked")`, and HyperOS background-launch fallback posts an auto-cancelled heads-up notification ("Tap to start screen sharing").

---

## File Structure

```text
PhoneLink/
├── docs/
│   ├── protocol.md                                         # Modify: add Section 3c, activate Section 6, update 7 & 8
│   └── superpowers/plans/
│       └── 2026-12-21-phase1-plan3-screen-mirroring.md     # Create: this plan
├── shared/test-vectors/
│   ├── control_frames.json                                 # Modify: 19 -> 28 valid vectors (+9 Plan 3)
│   └── media_frames.json                                   # Create: 3 valid + invalid lengths/flags
├── desktop/
│   ├── phonelink/
│   │   ├── app.py                                          # Modify: Plan 3 media/control/pipeline wiring
│   │   ├── protocol/
│   │   │   └── media_framing.py                            # Create: binary H.264 media frame codec
│   │   ├── state/
│   │   │   ├── models.py                                   # Modify: Plan 3 dataclasses, parsers, builders
│   │   │   └── store.py                                    # Modify: screen_config state & events
│   │   ├── net/
│   │   │   └── server.py                                   # Modify: isolate channel="media" binary loop
│   │   ├── media/
│   │   │   ├── __init__.py                                 # Create
│   │   │   └── video_pipeline.py                           # Create: H264StreamGate + GStreamer VideoPipeline
│   │   └── ui/
│   │       ├── screen_input.py                             # Create: pure coordinate & input translators
│   │       ├── screen_view.py                              # Create: GTK4 ScreenView widget
│   │       └── main_window.py                              # Modify: integrate ScreenView + hide hook
│   └── tests/
│       ├── test_vectors.py                                 # Modify: 28 control vectors + media_frames.json
│       ├── test_plan3_protocol.py                          # Create
│       ├── test_media_channel.py                           # Create
│       ├── test_video_pipeline.py                          # Create
│       ├── test_screen_input.py                            # Create
│       ├── test_ui_widgets.py                              # Modify: ScreenView/MainWindow tests
│       ├── test_state_store.py                             # Modify: screen_config/screen_stop tests
│       └── test_app_plan3.py                               # Create
└── android/app/src/
    ├── main/
    │   ├── AndroidManifest.xml                             # Modify: mediaProjection FGS + Activity + Accessibility
    │   ├── res/
    │   │   ├── values/strings.xml                          # Modify: accessibility_service_label
    │   │   └── xml/accessibility_service_config.xml        # Create
    │   └── java/dev/phonelink/companion/
    │       ├── protocol/
    │       │   ├── Messages.kt                             # Modify: 5 Plan 3 MessageTypes
    │       │   ├── Plan3Messages.kt                        # Create
    │       │   └── MediaFrameCodec.kt                      # Create
    │       ├── net/
    │       │   ├── ControlClient.kt                        # Modify: extract shared internal TLS helpers
    │       │   └── MediaClient.kt                          # Create: mTLS 1.3 binary media client
    │       ├── screen/
    │       │   ├── ScreenEncoderConfig.kt                  # Create: size/rotation/MediaFormat helpers
    │       │   ├── ScreenSessionBridge.kt                  # Create: SharedFlow/StateFlow session bridge
    │       │   ├── ScreenCaptureActivity.kt                # Create: transparent MediaProjection consent activity
    │       │   └── ScreenCaptureForegroundService.kt       # Create: mediaProjection FGS + MediaCodec encoder
    │       ├── input/
    │       │   ├── InputGestureMapper.kt                   # Create: pure coord/gesture/text mapper + bridge
    │       │   └── PhoneLinkAccessibilityService.kt        # Create: AccessibilityService executor
    │       ├── service/
    │       │   └── ConnectionForegroundService.kt          # Modify: Plan 3 reactive wiring + prompt notif
    │       └── ui/
    │           ├── PermissionChecker.kt                    # Modify: live ACCESSIBILITY_SERVICE status
    │           └── OnboardingScreen.kt                     # Modify: promote Accessibility to live status card
    └── test/java/dev/phonelink/companion/
        ├── FrameCodecTest.kt                               # Modify: 28 control vectors
        ├── Plan3MessagesTest.kt                            # Create
        ├── MediaFrameCodecTest.kt                          # Create
        ├── ScreenEncoderConfigTest.kt                      # Create
        ├── InputGestureMapperTest.kt                       # Create
        └── PermissionCheckerTest.kt                        # Modify: ACCESSIBILITY_SERVICE coverage
```

---

## Tasks

### Task 1: Wire Protocol v1 Plan 3 Extensions, Shared Test Vectors & Typed Models / Media Codecs (Desktop + Android)

**Files:**
- Modify: `docs/protocol.md`
- Modify: `shared/test-vectors/control_frames.json`
- Create: `shared/test-vectors/media_frames.json`
- Create: `desktop/phonelink/protocol/media_framing.py`
- Modify: `desktop/phonelink/state/models.py`
- Modify: `desktop/tests/test_vectors.py`
- Create: `desktop/tests/test_plan3_protocol.py`
- Modify: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Plan3Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/MediaFrameCodec.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/Plan3MessagesTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/MediaFrameCodecTest.kt`

**Interfaces:**
- Produces (Protocol):
  - `screen_start`: `{"max_size":1080,"fps":30,"bitrate_bps":4000000}` (`max_size`: `360..2160`, `fps`: `15..60`, `bitrate_bps`: `500_000..12_000_000`).
  - `screen_stop`: `{"reason":"user_stopped"}` (`reason` in `{"user_stopped", "projection_stopped", "permission_denied", "phone_locked", "encoder_error", "disconnected"}`).
  - `screen_config`: `{"active":true,"width":720,"height":1600,"rotation":0,"accessibility_enabled":true,"state":"streaming","reason":""}` (`width`/`height`: `0..4320`, `rotation` in `{0, 90, 180, 270}`, `state` in `{"idle", "awaiting_permission", "streaming", "stopped", "error"}`).
  - `request_keyframe`: `{}`.
  - `input_event`:
    - `tap`: `{"kind":"tap","x":5000,"y":5000,"duration_ms":50}` (`x`,`y`: `0..10000`, `duration_ms`: `10..2000`).
    - `swipe`: `{"kind":"swipe","x":5000,"y":8000,"end_x":5000,"end_y":2000,"duration_ms":250}` (`duration_ms`: `20..2000`).
    - `scroll`: `{"kind":"scroll","x":5000,"y":5000,"dx":0,"dy":-1500,"duration_ms":150}` (`dx`,`dy`: `-10000..10000`, `duration_ms`: `20..2000`).
    - `nav_action`: `{"kind":"nav_action","action":"back"}` (`action` in `{"back", "home", "recents"}`).
    - `text_input`: `{"kind":"text_input","text":"Hello 你好","key":""}` (`len(text) <= 512`, `key` in `{"", "backspace", "enter", "tab"}`, XOR: exactly one of `text` or `key` non-empty).
  - Binary media frame: `[u32_be len][u8 flags][u64_be pts_us][H.264 Annex-B NAL bytes]`, `MAX_MEDIA_FRAME_BYTES = 4_194_304`, `min_len = 10` (9 header bytes + >= 1 byte payload), `flags` `0x01` keyframe / `0x02` config / bits 2..7 MUST be 0.
- Produces (Desktop `desktop/phonelink/protocol/media_framing.py`): `MEDIA_FLAG_KEYFRAME = 0x01`, `MEDIA_FLAG_CONFIG = 0x02`, `MEDIA_VALID_FLAGS_MASK = 0x03`, `MEDIA_HEADER_OVERHEAD = 9`, `MAX_MEDIA_FRAME_BYTES = 4_194_304`, `MediaPacket(flags: int, pts_us: int, data: bytes)`, `encode_media_frame(flags: int, pts_us: int, data: bytes) -> bytes`, `async read_media_frame(reader: asyncio.StreamReader, max_bytes: int = MAX_MEDIA_FRAME_BYTES) -> MediaPacket`.
- Produces (Desktop `desktop/phonelink/state/models.py`): `PLAN3_MESSAGE_TYPES`, `SCREEN_STOP_REASONS`, `SCREEN_STATES`, `SCREEN_ROTATIONS`, `INPUT_EVENT_KINDS`, `NAV_ACTIONS`, `INPUT_KEYS`, `NORM_COORD_MAX = 10_000`, `MAX_TEXT_INPUT_CHARS = 512`; dataclasses `ScreenStartRequest`, `ScreenStopNotice`, `ScreenConfig` (`idle()` classmethod), `InputEvent`; parsers `parse_screen_start`, `parse_screen_stop`, `parse_screen_config`, `parse_request_keyframe`, `parse_input_event`; builders `build_screen_start`, `build_screen_stop`, `build_request_keyframe`, `build_input_tap`, `build_input_swipe`, `build_input_scroll`, `build_input_nav_action`, `build_input_text`.
- Produces (Android `Messages.kt`): `MessageTypes.SCREEN_START`, `SCREEN_STOP`, `SCREEN_CONFIG`, `REQUEST_KEYFRAME`, `INPUT_EVENT`.
- Produces (Android `Plan3Messages.kt`): `Plan3Limits`, `ScreenStartPayload`, `ScreenStopPayload`, `ScreenConfigPayload` (`IDLE`), `RequestKeyframePayload`, `InputEventPayload` (with `toJsonObject()`, `toEnvelope()`, `fromJsonObject()`).
- Produces (Android `MediaFrameCodec.kt`): `MediaFrame(val flags: Int, val ptsUs: Long, val data: ByteArray)` (override `equals`/`hashCode` for byte array equality), `FLAG_KEYFRAME = 0x01`, `FLAG_CONFIG = 0x02`, `VALID_FLAGS_MASK = 0x03`, `HEADER_OVERHEAD = 9`, `MAX_MEDIA_FRAME_BYTES = 4_194_304`, `encode(frame: MediaFrame): ByteArray`, `read(input: InputStream, maxBytes: Int = MAX_MEDIA_FRAME_BYTES): MediaFrame`.

- [ ] **Step 1: Update `docs/protocol.md`, append 9 Plan 3 vectors to `shared/test-vectors/control_frames.json` (total 28), and create `shared/test-vectors/media_frames.json`**
  - `docs/protocol.md`: update status to `Active (Phase 1, Plan 3)`, add Section 3c with exact schemas/key order/limits for the 5 Plan 3 messages, activate Section 6 with `MAX_MEDIA_FRAME_BYTES = 4_194_304` and `min_len = 10` / reserved flag rules, update Sections 7 & 8.
  - `control_frames.json`: keep all 19 Plan 1+2 vectors unchanged; append `screen_start`, `screen_stop`, `screen_config`, `request_keyframe`, `input_event_tap`, `input_event_swipe`, `input_event_scroll`, `input_event_nav_action`, `input_event_text_input` (using `"Hello 你好"` for non-ASCII UTF-8 parity).
  - `media_frames.json`: `valid` (3 vectors: `config_sps_pps` flags=2 pts_us=0, `keyframe_idr` flags=1 pts_us=33333, `delta_slice` flags=0 pts_us=66666), `invalid_frame_lengths: [0, 9, 4194305, 2147483648]`, `invalid_flags: [4, 255]`.
- [ ] **Step 2: Write failing tests first (TDD RED)**
  - Update `desktop/tests/test_vectors.py` (assert 28 control vectors, `PLAN3_TYPES`, and `media_frames.json` schema/bytes).
  - Create `desktop/tests/test_plan3_protocol.py` (round-trip all 9 Plan 3 control vectors and 3 media vectors; reject floats, booleans, out-of-range ints in `input_event`; reject `text_input` with both `text` and `key` set or both empty; reject invalid media lengths `0, 9, 4194305, 2147483648` and reserved flags `4, 255` before reading payload bytes; reject truncated media streams and negative `pts_us`).
  - Update `FrameCodecTest.kt` (assert 28 valid vectors), create `Plan3MessagesTest.kt` and `MediaFrameCodecTest.kt` mirroring all parity and rejection checks.
  - Run Android tests to verify RED failure.
- [ ] **Step 3: Implement `media_framing.py`, extend `models.py`, update `Messages.kt`, create `Plan3Messages.kt` and `MediaFrameCodec.kt`**
- [ ] **Step 4: Verify GREEN**
  - Android: `JAVA_HOME="$HOME/.local/opt/jdk-21" ./android/gradlew -p android -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest --offline` → Expected: PASS.
  - Desktop (Flatpak-safe): `python3 -m py_compile` on all touched Python files + pure-stdlib script executing `test_vectors.py` and `test_plan3_protocol.py` assertions → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat: define Plan 3 screen mirroring wire protocol, shared vectors, and Desktop/Android codecs`

---

### Task 2: Desktop `ControlServer` Media Channel Routing & GStreamer `VideoPipeline`

**Files:**
- Modify: `desktop/phonelink/net/server.py`
- Create: `desktop/phonelink/media/__init__.py`
- Create: `desktop/phonelink/media/video_pipeline.py`
- Create: `desktop/tests/test_media_channel.py`
- Create: `desktop/tests/test_video_pipeline.py`

**Interfaces:**
- Consumes: Task 1 `desktop/phonelink/protocol/media_framing.py` (`MediaPacket`, `read_media_frame`, `MEDIA_FLAG_CONFIG`, `MEDIA_FLAG_KEYFRAME`).
- Produces in `ControlServer`:
  - Optional constructor kwargs: `on_media_frame: Callable[[str, MediaPacket], Awaitable[None]] | None = None`, `on_media_connection_change: Callable[[bool, str | None], Awaitable[None]] | None = None`, `media_idle_timeout: float = 30.0`.
  - `_handle_mtls_socket`: when `channel == "media"`, exchange `hello`, call `on_media_connection_change(True, peer_fp)`, do NOT start `_ping_loop`, loop `read_media_frame(reader)` with `media_idle_timeout` calling `on_media_frame(peer_fp, packet)`, and in `finally` call `on_media_connection_change(False, peer_fp)` only if `self._active.get(key) is conn` — NEVER call `on_connection_change` for media sockets.
  - `close_media_connections(self) -> None`: close active `channel == "media"` connections without touching `"control"`.
- Produces in `desktop/phonelink/media/video_pipeline.py`:
  - `H264StreamGate`: caches latest `MEDIA_FLAG_CONFIG` bytes; `prepare_buffers(packet: MediaPacket) -> list[tuple[bytes, int, bool]]` drops delta frames until both config and `MEDIA_FLAG_KEYFRAME` have been seen (initially and after `reset()`), prepending cached config before IDR frames when needed; `reset()`.
  - `select_h264_decoder_name(find_factory: Callable[[str], object]) -> str | None`: checks `("vah264dec", "openh264dec", "avdec_h264", "decodebin")` in priority order.
  - `VideoPipeline`: lazy-imports `gi` (`Gst 1.0`) so pure helpers import cleanly without `gi`; builds `appsrc name=src is-live=true format=time do-timestamp=false stream-type=stream ! h264parse config-interval=-1 ! <decoder> ! videoconvert ! gtk4paintablesink name=sink sync=false` (or `fakesink` when `use_fakesink=True`); exposes `paintable`, `is_running`, `start()`, `push_packet(packet: MediaPacket) -> bool`, `reset()`, `stop()`; supports `on_error` and `on_need_keyframe` callbacks with automatic fallback to `openh264dec` if hardware decoder errors on bus.

- [ ] **Step 1: Write failing tests in `test_media_channel.py` and `test_video_pipeline.py`**
  - `test_media_channel.py`: real loopback TLS 1.3 `ControlServer` test proving `channel="media"` frames hit `on_media_frame`, media connect/disconnect/supersede never call `on_connection_change(False, ...)`, and `close_media_connections()` leaves control alive.
  - `test_video_pipeline.py`: pure tests for `H264StreamGate` (drops delta before config+IDR, caches config, prepends config on IDR, resets cleanly) and `select_h264_decoder_name` priority order, plus GStreamer smoke test guarded by `Gst` availability.
- [ ] **Step 2: Run pure tests to verify RED failure**
- [ ] **Step 3: Implement `server.py` media routing and `media/video_pipeline.py`**
- [ ] **Step 4: Verify GREEN**
  - `python3 -m py_compile` on touched files + pure-stdlib run of `H264StreamGate` and `select_h264_decoder_name` tests → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(desktop): route binary media channel in ControlServer and add GStreamer VideoPipeline`

---

### Task 3: Desktop `screen_input.py`, GTK4 `ScreenView` Widget & `MainWindow` Integration

**Files:**
- Create: `desktop/phonelink/ui/screen_input.py`
- Create: `desktop/phonelink/ui/screen_view.py`
- Modify: `desktop/phonelink/ui/main_window.py`
- Create: `desktop/tests/test_screen_input.py`
- Modify: `desktop/tests/test_ui_widgets.py`

**Interfaces:**
- Consumes: Task 1 `models.py` (`ScreenConfig`, `NORM_COORD_MAX`, `build_input_*`), Task 2 `VideoPipeline`.
- Produces in `desktop/phonelink/ui/screen_input.py` (100% pure Python, zero `gi` imports):
  - Constants: `TAP_MAX_DISTANCE_PX = 12.0`, `SCROLL_STEP_NORM = 1200`, `SCROLL_THROTTLE_MS = 60`.
  - `compute_video_rect(widget_w: float, widget_h: float, video_w: int, video_h: int) -> tuple[float, float, float, float]` (`offset_x, offset_y, draw_w, draw_h` for `CONTAIN` letterboxing).
  - `widget_to_norm(px: float, py: float, widget_w: float, widget_h: float, video_w: int, video_h: int) -> tuple[int, int] | None` (returns `(x, y)` in `0..10000`, or `None` outside letterbox or invalid dims).
  - `classify_pointer_gesture(start_px, start_py, end_px, end_py, duration_ms, widget_w, widget_h, video_w, video_h) -> dict | None` (builds canonical `tap` or `swipe`).
  - `translate_scroll_event(px, py, dx, dy, widget_w, widget_h, video_w, video_h) -> dict | None` (builds canonical `scroll` with deltas clamped to `-10000..10000`).
  - `translate_key_event(keyval_name: str, unicode_char: str, has_ctrl_alt_super: bool) -> dict | None` (ignores Ctrl/Alt/Super shortcuts; maps `BackSpace`→`key="backspace"`, `Return`/`KP_Enter`→`key="enter"`, `Tab`→`key="tab"`, `Escape`→`nav_action("back")`, printable char→`text_input(text=char)`).
- Produces in `desktop/phonelink/ui/screen_view.py`:
  - `ScreenView(Gtk.Box)`: `Gtk.Stack` with `"status"` (`Adw.StatusPage` with dynamic title/description/button: Pair / Start Screen Mirroring / Cancel / Retry) and `"stream"` (top bar with resolution + view-only Accessibility banner when `not accessibility_enabled` + Stop button; center focusable `Gtk.Picture` with `Gtk.ContentFit.CONTAIN`, `Gtk.GestureDrag`, `Gtk.EventControllerScroll`, `Gtk.EventControllerKey`; bottom Android nav bar with Back/Home/Recents disabled when `not accessibility_enabled`).
  - Methods: `set_connection_status(connected, device_label, has_paired_devices)`, `set_lock_state(lock_state)`, `set_screen_config(config: ScreenConfig)`, `set_paintable(paintable)`.
- Produces in `MainWindow`:
  - Optional kwargs `on_screen_start=None`, `on_screen_stop=None`, `on_input_event=None`, `on_window_hidden=None` (defaults `None` for backwards compatibility).
  - Replaces `_screen_status_page` with `self._screen_view = ScreenView(...)` on `"screen"` tab; calls `on_window_hidden()` when hiding on `close-request`.
  - Exposes `set_screen_config(config: ScreenConfig)` and `set_screen_paintable(paintable)`.

- [ ] **Step 1: Write failing tests in `test_screen_input.py` and extend `test_ui_widgets.py`**
- [ ] **Step 2: Run pure tests to verify RED failure**
- [ ] **Step 3: Implement `screen_input.py`, `screen_view.py`, and update `main_window.py`**
- [ ] **Step 4: Verify GREEN**
  - `python3 -m py_compile` on touched files + pure-stdlib run of all `test_screen_input.py` assertions → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(desktop): add ScreenView widget, coordinate/input mappers, and MainWindow Screen tab`

---

### Task 4: Android `ScreenEncoderConfig`, `MediaClient`, `ScreenCaptureActivity` & `ScreenCaptureForegroundService`

**Files:**
- Create: `android/app/src/main/java/dev/phonelink/companion/screen/ScreenEncoderConfig.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/screen/ScreenSessionBridge.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/net/MediaClient.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/screen/ScreenCaptureActivity.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/screen/ScreenCaptureForegroundService.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/net/ControlClient.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/ScreenEncoderConfigTest.kt`

**Interfaces:**
- Consumes: Task 1 `Plan3Messages.kt`, `MediaFrameCodec.kt`, `IdentityStore`.
- Produces:
  - `ScreenEncoderConfig`: `computeVideoSize(displayWidth: Int, displayHeight: Int, maxSize: Int): Pair<Int, Int>` (preserves aspect ratio, aligns to multiple of 16, min `160x160`, never upscales), `rotationToDegrees(surfaceRotation: Int): Int`, `buildVideoFormat(width: Int, height: Int, fps: Int, bitrateBps: Int, profile: Int): MediaFormat` (`video/avc`, `KEY_MAX_B_FRAMES = 0`, `KEY_I_FRAME_INTERVAL = 2`, `COLOR_FormatSurface`).
  - `ScreenSessionEvent` (`ConfigChanged(val config: ScreenConfigPayload)`, `Stopped(val reason: String)`) + `ScreenSessionBridge` (`events`, `isStreaming`, `requestKeyframe()`, `requestStop(reason)`, `emitConfig(...)`, `emitStopped(...)`, `registerActiveCallbacks(...)`, `clearActiveCallbacks()`).
  - Shared internal TLS helpers on `ControlClient` (or companion object) so `MediaClient` reuses exact mTLS 1.3 pinning (`PinnedClientKeyManager`, `PinnedServerTrustManager`, `openTlsSocket`, `buildSslContext`, `defaultDeviceName`).
  - `MediaClient(identityStore)`: opens mTLS 1.3 socket with `tcpNoDelay = true`, exchanges `hello(channel="media")`, provides non-blocking bounded `enqueue(frame: MediaFrame)` (capacity 8; drops queued non-config frames when full and calls `onKeyframeNeeded`), and clean `close()`.
  - `ScreenCaptureActivity`: transparent activity; cancels prompt notification on create; uses `MediaProjectionConfig.createConfigForDefaultDisplay()` on API 34+ (fallback on API 31–33); starts `ScreenCaptureForegroundService` only on `RESULT_OK` with non-null `data`; emits `Stopped("permission_denied")` on deny/cancel.
  - `ScreenCaptureForegroundService`: calls `ServiceCompat.startForeground(..., FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)` **before** `getMediaProjection`; registers `MediaProjection.Callback.onStop()`; runs `MediaCodec` surface encoder + `VirtualDisplay` + `MediaClient` writer; reconfigures on `DisplayManager.DisplayListener` rotation changes and emits updated `screen_config`; supports `PARAMETER_KEY_REQUEST_SYNC_FRAME`.

- [ ] **Step 1: Write failing unit tests in `ScreenEncoderConfigTest.kt`** (aspect ratio, 16px alignment, no upscale, portrait & landscape, min clamp `160x160`, rotation degrees mapping).
- [ ] **Step 2: Run Android tests to verify RED failure**
- [ ] **Step 3: Implement `ScreenEncoderConfig.kt`, `ScreenSessionBridge.kt`, shared TLS helper extraction in `ControlClient.kt`, `MediaClient.kt`, `ScreenCaptureActivity.kt`, and `ScreenCaptureForegroundService.kt`**
- [ ] **Step 4: Run Android tests to verify GREEN**
  - `JAVA_HOME="$HOME/.local/opt/jdk-21" ./android/gradlew -p android -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest --offline` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(android): add MediaClient, H.264 Constrained Baseline encoder, and MediaProjection capture service`

---

### Task 5: Android `InputGestureMapper` & `PhoneLinkAccessibilityService`

**Files:**
- Create: `android/app/src/main/res/xml/accessibility_service_config.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/input/InputGestureMapper.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/input/PhoneLinkAccessibilityService.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/InputGestureMapperTest.kt`

**Interfaces:**
- Consumes: Task 1 `Plan3Messages.kt` (`InputEventPayload`).
- Produces:
  - `MappedInputAction` (`Tap`, `Swipe`, `GlobalNav`, `TextInput`) + `InputGestureMapper` (`normToPixel(norm: Int, dimensionPx: Int): Float`, `mapGesture(event: InputEventPayload, displayWidth: Int, displayHeight: Int): MappedInputAction?`, `applyTextEdit(currentText: String, text: String, key: String): String?` with Unicode code-point-safe backspace).
  - `AccessibilityInputBridge` (`isEnabled: StateFlow<Boolean>`, `dispatch(event: InputEventPayload): Boolean`, `attach(handler)`, `detach(handler)`).
  - `PhoneLinkAccessibilityService : AccessibilityService()` (binds in `onServiceConnected()` / `onUnbind()` / `onDestroy()`; dispatches gestures on main `Handler(Looper.getMainLooper())`; executes `GLOBAL_ACTION_BACK`/`HOME`/`RECENTS`; handles `text_input` via focused `FOCUS_INPUT` `ACTION_SET_TEXT` / `ACTION_IME_ENTER`, falling back to `ClipboardManager` + `ACTION_PASTE`).
  - `res/xml/accessibility_service_config.xml`: `canPerformGestures="true"`, `canRetrieveWindowContent="true"`, `accessibilityFeedbackType="feedbackGeneric"`, `accessibilityFlags="flagDefault|flagRetrieveInteractiveWindows"`.

- [ ] **Step 1: Write failing unit tests in `InputGestureMapperTest.kt`** (coordinate clamping, tap/swipe/scroll/nav/text mapping, scroll endpoint clamping, surrogate-pair/emoji backspace safety).
- [ ] **Step 2: Run Android tests to verify RED failure**
- [ ] **Step 3: Implement `accessibility_service_config.xml`, `InputGestureMapper.kt`, and `PhoneLinkAccessibilityService.kt`**
- [ ] **Step 4: Run Android tests to verify GREEN**
  - `JAVA_HOME="$HOME/.local/opt/jdk-21" ./android/gradlew -p android -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest --offline` → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(android): add InputGestureMapper and PhoneLinkAccessibilityService for remote control`

---

### Task 6: Desktop `PhoneStateStore` & `PhoneLinkApp` End-to-End Plan 3 Wiring

**Files:**
- Modify: `desktop/phonelink/state/store.py`
- Modify: `desktop/phonelink/app.py`
- Modify: `desktop/tests/test_state_store.py`
- Create: `desktop/tests/test_app_plan3.py`

**Interfaces:**
- Consumes: Tasks 1–3 (`models.py`, `media_framing.py`, `server.py`, `video_pipeline.py`, `screen_view.py`, `main_window.py`).
- Produces:
  - `StoreEvents.screen_changed: bool = False` and `PhoneStateStore.screen_config: ScreenConfig` (handles `screen_config` and `screen_stop`, preserves `accessibility_enabled` on `screen_stop`, resets to `ScreenConfig.idle()` on `on_disconnected()`).
  - `PhoneLinkApp` wiring: `on_media_frame` + `on_media_connection_change` on `ControlServer`; `PLAN3_MESSAGE_TYPES` dispatched via `GLib.idle_add`; lazy `VideoPipeline` bound to `MainWindow.set_screen_paintable(...)`; incoming `MediaPacket` pushed directly on network thread into thread-safe `VideoPipeline.push_packet(packet)`; `request_keyframe` on media connect / pipeline error recovery; `on_screen_start` / `on_screen_stop` / `on_input_event` wired; auto-stop on `on_window_hidden`, `do_shutdown`, and control disconnect.

- [ ] **Step 1: Write failing tests in `test_state_store.py` and `test_app_plan3.py`**
- [ ] **Step 2: Run pure tests to verify RED failure**
- [ ] **Step 3: Implement `store.py` and `app.py` Plan 3 wiring**
- [ ] **Step 4: Verify GREEN**
  - `python3 -m py_compile` on touched files + pure-stdlib run of `test_state_store.py` (including Plan 3 tests) and `test_app_plan3.py` pure assertions → Expected: PASS.
- [ ] **Step 5: Commit**
  - `feat(desktop): wire PhoneStateStore, VideoPipeline, and PhoneLinkApp for Plan 3 mirroring`

---

### Task 7: Android Manifest, `ConnectionForegroundService` Wiring, Live Accessibility Onboarding & APK Build

**Files:**
- Modify: `android/app/src/main/AndroidManifest.xml`
- Modify: `android/app/src/main/res/values/strings.xml`
- Modify: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/PermissionChecker.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/OnboardingScreen.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/PermissionCheckerTest.kt`

**Interfaces:**
- Consumes: Tasks 1, 4, 5.
- Produces:
  - `AndroidManifest.xml`: `FOREGROUND_SERVICE_MEDIA_PROJECTION`, `ScreenCaptureActivity` (translucent, `excludeFromRecents`, `singleTask`, `exported="false"`), `ScreenCaptureForegroundService` (`foregroundServiceType="mediaProjection"`, `exported="false"`), `PhoneLinkAccessibilityService` (`BIND_ACCESSIBILITY_SERVICE`, `exported="true"`, `@xml/accessibility_service_config`).
  - `strings.xml`: `accessibility_service_label`.
  - `PermissionChecker.kt`: `OnboardingStep.ACCESSIBILITY_SERVICE`, `accessibilityEnabled: Boolean = false` on `OnboardingStatus` (non-blocking for `isReadyForPhase1Pairing()`), `isAccessibilityServiceEnabled(context)`, `openAccessibilitySettings(context)`.
  - `OnboardingScreen.kt`: live `PermissionStatusCard` for Accessibility Service inside "Live Permission Status" (remove "Upcoming Features" section).
  - `ConnectionForegroundService.kt`: emits initial `ScreenConfigPayload.IDLE.copy(accessibilityEnabled = ...)`, collects `AccessibilityInputBridge.isEnabled.drop(1)` + `ScreenSessionBridge.events`; handles `SCREEN_START` (locked check → `screen_stop("phone_locked")`; otherwise emits `awaiting_permission`, posts high-priority prompt notification, attempts `startActivity`), `SCREEN_STOP`, `REQUEST_KEYFRAME`, `INPUT_EVENT`; stops active capture & cancels prompt notification on `stopActiveSession()` / `onDestroy()`.

- [ ] **Step 1: Update `PermissionCheckerTest.kt` first (TDD RED)**
- [ ] **Step 2: Run Android tests to verify RED failure**
- [ ] **Step 3: Update `AndroidManifest.xml`, `strings.xml`, `PermissionChecker.kt`, `OnboardingScreen.kt`, and `ConnectionForegroundService.kt`**
- [ ] **Step 4: Verify GREEN & assemble Debug APK**
  - `JAVA_HOME="$HOME/.local/opt/jdk-21" ./android/gradlew -p android -Dorg.gradle.java.home=/home/helel/.local/opt/jdk-21 testDebugUnitTest assembleDebug --offline` → Expected: `BUILD SUCCESSFUL`, all unit tests pass, `android/app/build/outputs/apk/debug/app-debug.apk` generated.
- [ ] **Step 5: Commit**
  - `feat(android): wire Plan 3 screen capture, accessibility input, and live onboarding status`

---

### Task 8: Host Desktop `pytest` & Real-Hardware Verification (Fedora Workstation 45 + Xiaomi 12 HyperOS 3)

**Files:**
- Modify: `PROGRESS.md`

- [ ] **Step 1: On Fedora Workstation 45 host, run full Desktop pytest suite:**
  - `cd desktop && python3 -m pytest -v` → Expected: all tests PASS (0 skipped).
- [ ] **Step 2: Launch Desktop (`phonelink-desktop` or GNOME Dash) and sideload `android/app/build/outputs/apk/debug/app-debug.apk` to Xiaomi 12.**
- [ ] **Step 3: Enable Accessibility Service in PhoneLink Onboarding (after Allow Restricted Settings if prompted) and verify live green badge + Desktop view-only banner clears.**
- [ ] **Step 4: Verify mirroring lifecycle:** locked phone shows unlock prompt and returns `phone_locked`; unlocked phone triggers consent dialog (or heads-up notification fallback on HyperOS 3); full-display H.264 stream renders smoothly in portrait & landscape with live aspect-ratio updates.
- [ ] **Step 5: Verify remote control:** tap, swipe, scroll, Back/Home/Recents nav buttons, and keyboard text entry (including backspace/enter and non-ASCII text) all work; stopping from Desktop, Android status bar, or closing/hiding window terminates streaming cleanly without disconnecting control notifications.
- [ ] **Step 6: Record results in `PROGRESS.md`.**
