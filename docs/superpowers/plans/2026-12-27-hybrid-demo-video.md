# Hybrid Demo Video Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an isolated, repeatable Remotion 4.0.551 motion-graphics pipeline in `tools/demo-video/` that produces a silent `1920×1080 @ 60 fps` (`23.0 s`) hybrid PhoneLink showcase MP4 plus an animated WebP fallback (`<= 3.0 MB`), with Phase 1 completing drop-in fallback rendering and Phase 2 executing automated privacy-safe live clip capture on Fedora Wayland + Android.

**Architecture:** `tools/demo-video/` holds a standalone React/Remotion project synced with static brand/media assets from `docs/media/` and `desktop/data/icons/`. A shell pipeline (`scripts/render.sh`) probes optional live clips via `ffprobe`, writes `src/clipManifest.generated.ts`, renders `out/raw.mp4`, normalizes `dist/phonelink-demo-1080p60.mp4`, encodes the looped animated WebP (`dist/demo-fallback-preview.webp` in Phase 1; `docs/media/demo.webp` in Phase 2), and extracts a 6-panel visual QA sheet (`dist/demo-storyboard-check.png`). Phase 2 adds an on-demand C helper (`scripts/portal-capture.c`) for window-only XDG ScreenCast portal recording plus `scripts/prepare-clip.sh` with Android Demo Mode cleanup and `MediaStore` `content://` `ACTION_SEND_MULTIPLE` triggering.

**Tech Stack:** Remotion `4.0.551`, React `18.3.x`, TypeScript `5.7.x`, Node `26.15.0` (`node:test`), FFmpeg (`libx264`, `libwebp_anim`), GStreamer (`pipewiresrc`, `x264enc`, `mp4mux`), `org.freedesktop.portal.ScreenCast` (`gio-2.0`), `adb` (dev-time capture only).

**Spec:** [docs/superpowers/specs/2026-12-27-demo-video-design.md](../specs/2026-12-27-demo-video-design.md)

## Global Constraints
- Total master runtime: `1920×1080`, `60 fps`, `1380` frames (`23.0 s`), silent (`0` audio streams), `H.264`, `yuv420p`, `+faststart`, `< 10 MB`.
- Scene 1 (Hero Intro) duration: `2.0 s` (`120` frames) so app UI appears quickly.
- Animated WebP fallback: `960×540`, `24 fps` (step-down to `20 fps` if needed), `-loop 0`, `<= 3.0 MB` (`3_145_728` bytes).
- Strict isolation: zero edits to `desktop/`, `android/`, `docs/protocol.md`, or `shared/test-vectors/`.
- Phase 1 leaves `README.md` and `docs/media/demo.gif` untouched; writes preview WebP to `dist/demo-fallback-preview.webp`.
- All generated/heavy artifacts (`dist/`, `tools/demo-video/node_modules/`, `public/assets/`, `public/clips/`, `out/`, `src/clipManifest.generated.ts`, `scripts/portal-capture`) are gitignored.
- Synced Link — Ocean palette: `#0C1219`, `#16202B`, `#1F2D3C`, `#0C4A6E`, `#0284C7`, `#22D3EE`, `#38BDF8`, `#BAE6FD`, `#34D399`, `#F1F7FC`.
- Privacy: keep `"Helel"` as-is; enable Android Demo Mode during Phase 2 capture with unconditional `trap` exit cleanup; use window-only ScreenCast portal capture.

## Review Focus
1. **Missing live clips causing Chromium 404 errors:** `render.sh` must probe clips via `ffprobe` and emit typed booleans in `src/clipManifest.generated.ts` so `<OffthreadVideo>` is only mounted when a valid clip (`> 0.5 s` with video stream) exists.
2. **Animated WebP exceeding `3.0 MB` cap:** `render.sh` must step quality down (`78 → 68 → 58 → 48`, then `fps=20, q=50`) and fail loudly if the output still exceeds `3_145_728` bytes.
3. **Visible WebP loop seam between frame `1379` and frame `0`:** `OceanBackdrop` glows and `OutroScene` foreground fade smoothly to solid `#0C1219` over the final `24` frames (`0.4 s`) matching frame `0`.
4. **Headless Chromium sandbox / GL rendering issues inside Fedora Flatpak:** Verify a 1-frame `npx remotion still` first and bake the working `--gl` / browser flags into `scripts/render.sh`.
5. **Android `FileUriExposedException` during Phase 2 `ACTION_SEND_MULTIPLE`:** Stage the two synthetic `24–48 MB` files into Android `MediaStore` and pass `content://` URIs (never `file://` URIs) to `dev.phonelink.companion.ShareActivity`.

---

## Phase 1: Isolated Remotion Pipeline & Animated Fallbacks

### Task 1: Save Implementation Plan, Mark Spec Approved, and Update `.gitignore`
**Files:**
- Modify: `docs/superpowers/specs/2026-12-27-demo-video-design.md`
- Create: `docs/superpowers/plans/2026-12-27-hybrid-demo-video.md`
- Modify: `.gitignore`

- [x] Update spec status to `Approved` and record `MediaStore` `content://` URI note for Phase 2 Clip 2.
- [x] Save this implementation plan.
- [ ] Append `tools/demo-video/` generated artifact patterns to `.gitignore` (keeping existing `dist/` intact).
- [ ] Verify ignore rules with `git check-ignore -v`.
- [ ] Commit spec, plan, and `.gitignore`.

### Task 2: Scaffold `tools/demo-video/` & TDD Timing/Manifest Core
**Files:**
- Create: `tools/demo-video/package.json`, `tsconfig.json`, `remotion.config.ts`
- Create: `tools/demo-video/src/timing.ts`
- Create: `tools/demo-video/tests/timing.test.ts`

**Interfaces:**
- Produces: `FPS`, `WIDTH`, `HEIGHT`, `TOTAL_FRAMES`, `SCENES`, `ClipManifest`, `getSceneMidpointSeconds()`, `normalizeClipManifest(raw)`, `resolveWebpDestination(manifest, publishFlag)`.

- [ ] Write failing `node:test` assertions in `tests/timing.test.ts` covering exact frame counts (`1380`), contiguous 6 scenes (`hero: 0..120`, `connect: 120..360`, `screenMirror: 360..660`, `fileTransfer: 660..960`, `focusedUi: 960..1200`, `outro: 1200..1380`), midpoints `[1.0, 4.0, 8.5, 13.5, 18.0, 21.5]`, WebP staging vs publish resolution, and invalid manifest handling.
- [ ] Run `cd tools/demo-video && node --test tests/timing.test.ts` and confirm FAIL.
- [ ] Implement `src/timing.ts`.
- [ ] Run `node --test tests/timing.test.ts` and confirm PASS.
- [ ] Run `npm install` (pinning Remotion `4.0.551`) and verify `node_modules/` is ignored.
- [ ] Commit scaffold and timing core.

### Task 3: Build Ocean Theme & Reusable UI / Device Components
**Files:**
- Create: `tools/demo-video/src/theme.ts`
- Create: `tools/demo-video/src/components/OceanBackdrop.tsx`
- Create: `tools/demo-video/src/components/DeviceFrames.tsx`
- Create: `tools/demo-video/src/components/Overlays.tsx`
- Create: `tools/demo-video/src/components/GtkMockViews.tsx`

- [ ] Implement Ocean color tokens and font stack in `theme.ts`.
- [ ] Implement looping `#0C1219` `OceanBackdrop` fading ambient glow cleanly at loop boundaries.
- [ ] Implement `DesktopFrame` (`1040:680`) and `PhoneFrame` (`1080:2400`).
- [ ] Implement `GlassCallout`, `StatusPill`, `AnimatedCursor`, and `PhoneLinkLogoMark`.
- [ ] Implement `ScreenTabFallback`, `FilesTabFallback`, and `DarkRailDesktopOverlay` (supporting optional real `assets/desktop-rail-dark.png`).

### Task 4: Build All 6 Scenes, Root Composition & Typecheck
**Files:**
- Create: `tools/demo-video/src/scenes/{HeroScene,ConnectScene,ScreenMirrorScene,FileDropScene,FocusedUiScene,OutroScene}.tsx`
- Create: `tools/demo-video/src/{PhoneLinkDemo,Root,index}.ts(x)`

- [ ] Implement `HeroScene` (`0–119`), `ConnectScene` (`120–359`), `ScreenMirrorScene` (`360–659`, drop-in `screen-mirror.mp4` slot), `FileDropScene` (`660–959`, drop-in `file-drop.mp4` slot + verification callout + optional incoming-file toast), `FocusedUiScene` (`960–1199`, cursor collapse + Dark→Light diagonal wipe), `OutroScene` (`1200–1379`, `24f` loop fade).
- [ ] Wire `PhoneLinkDemo.tsx`, `Root.tsx`, and `index.ts`.
- [ ] Run `npm run typecheck && npm test` (with default generated manifest present).
- [ ] Commit Tasks 3–4.

### Task 5: Build `scripts/render.sh`, Run Phase 1 Render & Visual QA
**Files:**
- Create: `tools/demo-video/scripts/render.sh`
- Modify: `PROGRESS.md`

- [ ] Implement `scripts/render.sh` (asset sync, `ffprobe` clip manifest generation, Remotion render, `ffmpeg` H.264 normalization, adaptive WebP encoding `<= 3.0 MB`, 6-panel `dist/demo-storyboard-check.png`, exact `ffprobe` report).
- [ ] Run 1-frame `npx remotion still` smoke test to confirm Chromium/GL flags inside Flatpak.
- [ ] Run `./tools/demo-video/scripts/render.sh` in Phase 1 fallback mode.
- [ ] Verify `dist/phonelink-demo-1080p60.mp4` (`1920×1080`, `60 fps`, `h264`, `yuv420p`, `0` audio, `23.0 s`, `< 10 MB`), `dist/demo-fallback-preview.webp` (`960×540`, `<= 3.0 MB`), and untouched `README.md`/`docs/media/demo.gif`.
- [ ] Visually inspect `dist/demo-storyboard-check.png` and refine any visual polish issues.
- [ ] Update `PROGRESS.md` and commit `render.sh`, any polish edits, and `PROGRESS.md`.

---

## Phase 2: Automated Live Clip Capture & README Publish (After Phase 1 Review)

### Task 6: Portal Capture Helper & Clip Preparation Script
**Files:**
- Create: `tools/demo-video/scripts/portal-capture.c`
- Create: `tools/demo-video/scripts/prepare-clip.sh`

- [ ] Implement window-only `org.freedesktop.portal.ScreenCast` C helper feeding GStreamer `pipewiresrc ! videoconvert ! x264enc ! mp4mux ! filesink` with clean EOS on timer/`SIGINT`.
- [ ] Implement `prepare-clip.sh` to trim/normalize raw clips to `5.0 s`, `60 fps`, `yuv420p`, silent MP4 and emit `dist/privacy-check-<name>.png`.

### Task 7: Live Capture with Android Demo Mode & MediaStore `content://` Share Trigger
- [ ] Verify connected phone via `adb` and open PhoneLink on Fedora.
- [ ] Enable Android Demo Mode (with unconditional `trap` exit cleanup).
- [ ] Capture `screen-mirror.mp4` (mirroring PhoneLink Bento Home / Settings with smooth `adb shell input swipe` scrolling) and optional `desktop-rail-dark.png`.
- [ ] Generate two synthetic `24–48 MB` dummy files (`release-notes.pdf`, `architecture-diagram.png`), insert into Android `MediaStore` to obtain `content://` URIs (preventing `FileUriExposedException`), and trigger `dev.phonelink.companion.ShareActivity` (`ACTION_SEND_MULTIPLE`) while capturing `file-drop.mp4`.
- [ ] Visually inspect `dist/privacy-check-screen-mirror.png` and `dist/privacy-check-file-drop.png`.

### Task 8: Final Hybrid Render, Visual QA & README Swap
- [ ] Re-run `./tools/demo-video/scripts/render.sh` (auto-publishing `docs/media/demo.webp` since both clips pass `ffprobe`).
- [ ] Verify final `dist/phonelink-demo-1080p60.mp4`, `docs/media/demo.webp` (`<= 3.0 MB`), and `dist/demo-storyboard-check.png`.
- [ ] Replace `docs/media/demo.gif` with `docs/media/demo.webp` in `README.md`, delete `docs/media/demo.gif`, note the optional GitHub user-attachments `<video>` upgrade, update `PROGRESS.md`, and commit.
