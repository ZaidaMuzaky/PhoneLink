# PhoneLink Hybrid Demo Video & Animated Fallback Design

**Date:** 2026-12-27  
**Status:** Approved

## 1. Intent & Why

PhoneLink's current README demo ([demo.gif](../../media/demo.gif)) is an `860×457`, `12 fps`, `12 s` slideshow crossfading four static screenshots (`915 KB`). This design replaces it with a smooth, studio-grade, silent **`1920×1080 @ 60 fps`** (`23.0 s` / `1380` frames) hybrid showcase video aligned with PhoneLink's **Synced Link — Ocean** identity.

A single repeatable Remotion pipeline produces two outputs:
1. **`dist/phonelink-demo-1080p60.mp4`** (`H.264`, `yuv420p`, `faststart`, silent, `< 10 MB`) — ready for GitHub's native inline `<video>` player (via GitHub user-attachments upload) and the `v1.0.0` Release notes.
2. **`docs/media/demo.webp`** (`960×540`, `24 fps`, looped animated WebP, `<= 3.0 MB`) — committed directly to the repository as the instant auto-playing README hero fallback, replacing `docs/media/demo.gif`.

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- Bring real PhoneLink UI onto screen quickly (~`2.0 s` Hero Intro).
- Pair studio motion graphics (camera choreography, callouts, sidebar collapse, Dark/Light morph) with **2 authentic 5-second live recordings** (`screen-mirror.mp4` and `file-drop.mp4`) proving real-time H.264 mirroring and LAN file transfer.
- Build in two phases (Workflow B):
  1. **Phase 1:** Scaffold and verify the complete Remotion pipeline first with drop-in clip slots and clean animated fallbacks.
  2. **Phase 2:** Run agent-automated, privacy-safe live clip capture on Fedora Wayland + the connected phone, inspect privacy strips, and re-render the final hybrid MP4 and WebP.
- Isolate all video/animation tooling and dependencies inside `tools/demo-video/`, leaving `desktop/` and `android/` untouched.
- Provide a single command (`tools/demo-video/scripts/render.sh`) to re-render future release demos.

### Non-Goals
- Audio tracks, music, sound effects, or voiceover (silent output by requirement).
- Any edits to `desktop/`, `android/`, `docs/protocol.md`, or `shared/test-vectors/`.
- Committing `node_modules/`, raw/prepared live clips, generated clip manifests, compiled capture binaries, or large `.mp4` files to git.

### Anti-Goals
- Leaking any personal user data into frames (real notifications, messages, contacts, personal photos, desktop wallpaper/other windows, or private LAN IP addresses).
- Slow opening title sequences that hide the app UI beyond ~`2.0 s`.
- Blurry upscaling, visible WebP loop seams, or bloated `docs/media/demo.webp` (`> 3.0 MB`).
- Polluting Fedora system Python / RPM dependencies or Android Gradle builds with Node/video tooling.

## 3. Constraints & Verified Host Capabilities

### GitHub README Constraint
GitHub Markdown does **not** render inline `<video>` players from `.mp4` files stored in a repository path. Therefore:
- `README.md` embeds `docs/media/demo.webp` directly so visitors immediately see a crisp, auto-playing loop.
- Switching the README hero to GitHub's native HD `<video>` player is a one-time manual upload: drag `dist/phonelink-demo-1080p60.mp4` into the GitHub README web editor (or Release notes editor) to obtain a `https://github.com/user-attachments/assets/...` URL.

### Verified Fedora 45 Host Environment
- **Node / npm:** `node v26.15.0`, `npm 11.21.3` (Remotion downloads/uses headless Chromium during rendering).
- **FFmpeg:** `/usr/bin/ffmpeg` and `/usr/bin/ffprobe` with `libx264`, `libvpx-vp9`, `libwebp_anim`, and `gif` encoders.
- **GStreamer:** `/usr/bin/gst-launch-1.0` with `pipewiresrc`, `x264enc`, and `mp4mux` (`openh264enc` is not installed).
- **Native capture build tools:** `gcc` and `pkg-config` with `gio-2.0` and `gstreamer-1.0` headers available (note: `python3` in this session does not have `gi`/`dbus`/`jeepney`/`sdbus`, so a minimal C helper is used for the portal D-Bus handshake).
- **Wayland ScreenCast Portal:** `org.freedesktop.portal.ScreenCast` exposes `AvailableSourceTypes = 7` (monitor, window, and virtual capture supported).
- **Android tools:** `~/Android/Sdk/platform-tools/adb` (used strictly for dev-time demo driving/scrolling during capture; zero runtime ADB requirement).
- **Vector rendering:** `/usr/bin/rsvg-convert`.

### Existing Brand & Media Assets
- **App icon SVG:** `desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg`
- **Existing privacy-safe screenshots (`docs/media/`):**
  - `desktop-dark.png` (`1040×680`)
  - `desktop-rail-light.png` (`1040×680`)
  - `android-welcome-dark.png` (`1080×2400`)
  - `android-home-dark.png` (`1080×2400`)
  - `android-home-light.png` (`1080×2400`)
- **Synced Link — Ocean Palette** (from `PhoneLinkTheme.kt` and `dev.phonelink.Desktop.svg`):
  - Deep Ocean backdrop: `#0C1219`
  - Dark surface: `#16202B`
  - Ocean gradient: `#0C4A6E` → `#0284C7` → `#22D3EE`
  - Accents: `#38BDF8`, `#BAE6FD`
  - Connected emerald: `#34D399`
  - Light canvas: `#F1F7FC`

## 4. Approaches Considered

| Approach | Summary | Trade-offs | Decision |
| :--- | :--- | :--- | :--- |
| **Option 1 — Pure Remotion Motion Graphics** | Programmatic React/Remotion scenes built solely from existing PNGs and SVG vectors. | Studio polish and 100% repeatable, but lacks real-time footage proving low-latency mirroring and live transfers. | Not selected |
| **Option 2 — Hybrid: Remotion + 2 Short Live Clips** | Ocean-themed Remotion motion design framing 2 short live clips (`screen-mirror.mp4`, `file-drop.mp4`), built with Workflow B (fallback slots first, automated capture second). | Best blend of polish and authenticity; requires one-time GNOME portal approval and connected phone during capture. | **Selected** |
| **Option 3 — Pure-Local Python/SVG + FFmpeg** | Scripted frame generation using only preinstalled local tools. | Zero new installs, but significantly weaker motion choreography and typography than Remotion. | Not selected |

## 5. Detailed Design

### 5.1 Master Composition (`1920×1080`, `60 fps`, `1380` frames = `23.0 s`, Silent)

| Scene | Frames | Time | Visual & Motion Design | Drop-in Slot / Fallback |
| :--- | :---: | :---: | :--- | :--- |
| **1. Hero Intro** | `0–119` | `0.0–2.0 s` | PhoneLink SVG springs in over Deep Ocean backdrop (`#0C1219` + subtle `#0284C7`/`#22D3EE` radial glow); `"PhoneLink"` title + compact badges (`Fedora GNOME`, `Android`, `No Cloud · No ADB`, `TLS 1.3 mTLS`); swift exit straight into UI at `2.0 s`. | Pure motion graphics |
| **2. Instant Local Pair & Bento Home** | `120–359` | `2.0–6.0 s` | Side-by-side Fedora (`desktop-dark.png`) and Android (`android-welcome-dark.png`); animated glowing LAN pulse (`TLS 1.3 mTLS · Local Wi-Fi`) + emerald `"Paired ✓"` badge (`#34D399`); smooth cross-transition to Connected Bento Home (`android-home-dark.png`). | Pure motion graphics + existing PNGs |
| **3. Live Screen Mirroring** | `360–659` | `6.0–11.0 s` | Smooth camera push-in on clean Fedora desktop frame playing `public/clips/screen-mirror.mp4` (`<OffthreadVideo muted>`); glass callout `"Low-Latency H.264 Mirroring · Zero ADB"` + subtle touch-ripple indicator. | **Slot #1 (`screen-mirror.mp4`)** — Fallback: Ocean-styled GTK4-faithful Screen tab interior inside `desktop-dark.png` chrome with smoothly scrolling `android-home-dark.png`. |
| **4. Fast LAN File Transfer** | `660–959` | `11.0–16.0 s` | Fedora desktop frame playing `public/clips/file-drop.mp4` (automated **Phone → Desktop** transfer of two synthetic ~24–48 MB files showing visible LAN progress bars, completion, and a live GNOME `GNotification`); focused glass file-transfer verification callout (`"SHA-256 Verified · LAN Speed"`) and an optional compact incoming-file notification toast (no mock chat inline-reply card). | **Slot #2 (`file-drop.mp4`)** — Fallback: Ocean-styled GTK4-faithful Files tab interior inside `desktop-dark.png` chrome with animated transfer cards (`release-notes.pdf`, `architecture-diagram.png`) progressing → emerald `"Completed"` badge. |
| **5. Focused UI: 64px Rail & Dark/Light Morph** | `960–1199` | `16.0–20.0 s` | First `2 s`: animated cursor clicks collapse chevron, morphing `255 px` sidebar → `64 px` icon rail (`"Minimizable 64px Icon Rail"`). Phase 1 renders the dark `64 px` collapsed rail using Ocean GTK4 dark tokens matching `desktop-rail-light.png` geometry (`desktop-dark.png` / `desktop-rail-light.png` are `1040×680`); Phase 2 may optionally capture a real `desktop-rail-dark.png`. Next `2 s`: diagonal luminous wipe transforming both Fedora (`desktop-rail-light.png`) and Android (`android-home-light.png`) from Dark to Light (`"Native Dark & Light Themes"`). | Pure motion graphics + existing PNGs (optional real `desktop-rail-dark.png` in Phase 2) |
| **6. Clean Loop Outro** | `1200–1379` | `20.0–23.0 s` | UI fades smoothly; PhoneLink SVG + `"Private Wi-Fi Companion for Fedora & Android"` + `v1.0.0 · MIT` pill; final `0.4 s` (`24` frames) cross-fade to `#0C1219` matching frame `0` for a seamless WebP loop. | Pure motion graphics |

### 5.2 Isolated Remotion Workspace (`tools/demo-video/`)

```text
tools/demo-video/
├── package.json
├── tsconfig.json
├── remotion.config.ts
├── scripts/
│   ├── render.sh               # Sync assets, probe clips, render MP4 + WebP + QA sheet
│   ├── portal-capture.c        # XDG ScreenCast portal -> PipeWire -> GStreamer MP4 helper
│   └── prepare-clip.sh         # Trim/normalize clip to 5.0s 60fps yuv420p + privacy strip
└── src/
    ├── index.ts
    ├── Root.tsx
    ├── theme.ts                # Ocean palette tokens, typography, shared timing constants
    ├── PhoneLinkDemo.tsx       # 6-scene Sequence assembly (1380 frames @ 60 fps)
    ├── clipManifest.generated.ts  # Gitignored; written by render.sh via ffprobe
    ├── components/             # OceanBackdrop, DeviceFrame, PhoneFrame, GlassCallout, Badges, Cursor
    └── scenes/                 # HeroIntro, PairAndHome, ScreenMirrorScene, FileDropScene, RailThemeMorph, LoopOutro
```

**`scripts/render.sh` pipeline:**
1. Copies `docs/media/*.png` and `desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg` into `tools/demo-video/public/assets/` (gitignored).
2. Runs `ffprobe` on `tools/demo-video/public/clips/screen-mirror.mp4` and `tools/demo-video/public/clips/file-drop.mp4`, writing `src/clipManifest.generated.ts` with boolean availability flags (`hasScreenMirrorClip`, `hasFileDropClip`) and durations so missing clips never trigger Chromium 404 errors.
3. Executes `npx remotion render src/index.ts PhoneLinkDemo out/raw.mp4 --codec=h264 --muted`.
4. Normalizes the master video via `ffmpeg` (`-c:v libx264 -pix_fmt yuv420p -crf 20 -movflags +faststart -an`) to `dist/phonelink-demo-1080p60.mp4`.
5. Transcodes the looped animated WebP (`960×540`, `24 fps`, `libwebp_anim`, `-loop 0`, `-an`), stepping quality down automatically (e.g., `q=78 → 68 → 58 → 48`, then `fps=20` if needed) until file size is `<= 3.0 MB`:
   - **Phase 1 / fallback mode** (either live clip missing): writes to **`dist/demo-fallback-preview.webp`** and leaves `README.md` and `docs/media/demo.gif` untouched.
   - **Phase 2 / publish mode** (both live clips present, or `--publish` passed after privacy checks): writes directly to **`docs/media/demo.webp`**.
6. Generates `dist/demo-storyboard-check.png` — a 6-panel contact sheet sampled from the midpoint of each scene for fast visual QA.

### 5.3 Automated Live Clip Capture (Phase 2)

- **`tools/demo-video/scripts/portal-capture.c`:** Compiled on demand with `gcc $(pkg-config --cflags --libs gio-2.0 gstreamer-1.0)`.
  - Calls `org.freedesktop.portal.ScreenCast` (`CreateSession` → `SelectSources` with `types = 2` for **window-only** capture and `persist_mode = 1` where supported → `Start` → `OpenPipeWireRemote`).
  - Launches GStreamer pipeline:
    ```text
    pipewiresrc fd=<fd> path=<node_id> do-timestamp=true ! videoconvert ! video/x-raw,format=I420 ! x264enc tune=zerolatency speed-preset=veryfast bitrate=10000 ! mp4mux ! filesink location=<out>
    ```
  - Handles duration timer and `SIGINT` by sending GStreamer EOS cleanly so MP4 headers finalize without corruption.
- **`tools/demo-video/scripts/prepare-clip.sh`:**
  - Trims lead-in/lead-out to exactly `5.0 s`, scales/crops if needed, normalizes to `60 fps` `yuv420p` silent H.264 MP4, and writes to `tools/demo-video/public/clips/{screen-mirror,file-drop}.mp4`.
  - Emits a 4-frame privacy-check contact sheet (`dist/privacy-check-<name>.png`) so frames are visually verified free of personal data before final rendering.
- **Privacy & Status-Bar Cleanliness:**
  - Hostname `"Helel"` is kept as-is (consistent with existing committed screenshots in `docs/media/android-home-*.png`).
  - Before recording, enable **Android Demo Mode** via `adb` (`settings put global sysui_demo_allowed 1` and `am broadcast -a com.android.systemui.demo` to show a clean clock, full Wi-Fi/battery, and hide stray notification icons). Unconditionally exit Demo Mode (`am broadcast -a com.android.systemui.demo -e command exit`) in a shell `trap` cleanup right after capture.
- **Privacy-Safe Capture Protocol:**
  - Window-only capture targeting the PhoneLink Fedora window (user selects PhoneLink once in the GNOME ScreenCast portal dialog). Optionally capture a real `desktop-rail-dark.png` screenshot while the window is open.
  - **Clip 1 (`screen-mirror.mp4`):** Mirror PhoneLink's own Android Bento Home or Android Settings; drive smooth scrolling via `adb shell input swipe` (or manual touch/scroll) with no personal notifications, chats, or photos visible.
  - **Clip 2 (`file-drop.mp4`):** Fully automated **Phone → Desktop** transfer triggered via `adb` + `dev.phonelink.companion.ShareActivity` (`ACTION_SEND_MULTIPLE`) using 2 synthetic ~`24–48 MB` dummy files (`release-notes.pdf` and `architecture-diagram.png`, staged via Android `MediaStore` `content://` URIs to avoid `FileUriExposedException` on modern Android/Xiaomi so progress bars visibly animate over LAN and trigger a real GNOME `GNotification`), requiring zero edits to `desktop/` and zero manual drag-and-drop.

### 5.4 Repository & README Integration

- **`.gitignore` additions:**
  - `tools/demo-video/node_modules/`
  - `tools/demo-video/public/assets/`
  - `tools/demo-video/public/clips/`
  - `tools/demo-video/out/`
  - `tools/demo-video/src/clipManifest.generated.ts`
  - `tools/demo-video/scripts/portal-capture`
- **`README.md` (Phase 2 only):** After live clips are captured, privacy-checked, and published to `docs/media/demo.webp`, replace `docs/media/demo.gif` with `docs/media/demo.webp`, remove obsolete `docs/media/demo.gif`, and leave a concise note/comment for the optional one-time GitHub user-attachments `<video>` upgrade using `dist/phonelink-demo-1080p60.mp4`. Phase 1 leaves `README.md` and `docs/media/demo.gif` untouched.
- **`PROGRESS.md`:** Log Phase 1 and Phase 2 render/capture verification outputs and next steps.

## 6. Verification Plan

- **Phase 1 (Pipeline + Animated Fallbacks):**
  - `tools/demo-video/scripts/render.sh` exits `0` with both clip flags `false`.
  - `ffprobe` confirms `dist/phonelink-demo-1080p60.mp4` is `1920×1080`, `60 fps`, `h264`, `yuv420p`, `0` audio streams, `~23.0 s`, and `< 10 MB`.
  - Verify `dist/demo-fallback-preview.webp` is `960×540`, animated (`loop=0`), and `<= 3.0 MB`; confirm `README.md` and `docs/media/demo.gif` remain untouched.
  - Visually inspect `dist/demo-storyboard-check.png` across all 6 scenes for framing, legibility, alignment, and Ocean theme cohesion.
- **Phase 2 (Live Hybrid Build & README Swap):**
  - Enable Android Demo Mode (with `trap` exit cleanup), capture `screen-mirror.mp4` and `file-drop.mp4`; visually inspect `dist/privacy-check-screen-mirror.png` and `dist/privacy-check-file-drop.png` to confirm zero personal data leakage and clean status bar.
  - Re-run `render.sh`; verify `clipManifest.generated.ts` reports both flags `true` and `docs/media/demo.webp` is published (`960×540`, `loop=0`, `<= 3.0 MB`).
  - Repeat `ffprobe`, size budget, and visual inspection on `dist/demo-storyboard-check.png`.
  - Swap `README.md` from `demo.gif` to `demo.webp` and remove obsolete `docs/media/demo.gif`.
- **Repository Hygiene:**
  - `git status` confirms zero untracked build artifacts and zero edits inside `desktop/` or `android/`.
  - Existing desktop and Android unit tests remain green.

## 7. Author Defaults & What's Left to the Builder

### Confirmed Decisions & Author Defaults
- Total runtime locked at **`23.0 s` (`1380` frames @ `60 fps`)** with Scene 1 trimmed to **`2.0 s` (`120` frames)** per user request.
- Animated WebP budget capped at **`<= 3.0 MB` (`960×540`, `24 fps`)** for fast README loading.
- **Phase 1 staging:** Fallback WebP writes to `dist/demo-fallback-preview.webp`; `README.md` and `docs/media/demo.gif` stay untouched until Phase 2 live clips are verified and published to `docs/media/demo.webp`.
- **Missing desktop states:** Ocean-styled GTK4-faithful interiors/collapsed dark rail in Remotion for Phase 1 fallbacks, with optional real `desktop-rail-dark.png` capture during Phase 2.
- **Scene 4 focus:** File-transfer verification callout (`"SHA-256 Verified · LAN Speed"`) plus optional compact incoming-file notification toast (no mock chat inline-reply card).
- **Clip 2 automation:** Fully automated **Phone → Desktop** transfer via `adb` + `ShareActivity` (`ACTION_SEND_MULTIPLE`) with two synthetic ~`24–48 MB` dummy files (zero edits to `desktop/`).
- **Hostname & status bar:** Keep `"Helel"` as-is (consistent with existing screenshots) and enable **Android Demo Mode** via `adb` during recording (with unconditional `trap` exit cleanup).
- Capture uses **window-only XDG ScreenCast portal** via a small C helper (`portal-capture.c`) compiled on demand because the host Python lacks `gi`/`dbus` bindings.
- `src/clipManifest.generated.ts`, `public/assets/`, `public/clips/`, `out/`, `node_modules/`, and compiled `portal-capture` are gitignored so the repository stays lightweight.

### Left to the Builder
- Exact Remotion spring physics parameters (`damping`, `stiffness`, `mass`) and easing curves.
- Subtle ambient Ocean backdrop motion (gradient drift / soft grid glow).
- Exact animated cursor bezier coordinates and click feedback timing in Scenes 3–5.
- Minor WebP quality/fps step-down values within the `<= 3.0 MB` target.
- Exact `prepare-clip.sh` trim timestamps selected from each raw live recording.
