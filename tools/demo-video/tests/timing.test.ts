import test from "node:test";
import assert from "node:assert/strict";
import {
  FPS,
  HEIGHT,
  SCENES,
  TOTAL_FRAMES,
  WIDTH,
  getSceneMidpointSeconds,
  normalizeClipManifest,
  resolveWebpDestination,
} from "../src/timing.ts";

test("composition constants match 1080p60 23.0s spec", () => {
  assert.equal(FPS, 60);
  assert.equal(WIDTH, 1920);
  assert.equal(HEIGHT, 1080);
  assert.equal(TOTAL_FRAMES, 1380);
});

test("scenes are contiguous and match exact storyboard durations", () => {
  assert.deepEqual(SCENES, [
    { id: "hero", start: 0, duration: 120 },
    { id: "connect", start: 120, duration: 240 },
    { id: "screenMirror", start: 360, duration: 300 },
    { id: "fileTransfer", start: 660, duration: 300 },
    { id: "focusedUi", start: 960, duration: 240 },
    { id: "outro", start: 1200, duration: 180 },
  ]);

  let cursor = 0;
  for (const scene of SCENES) {
    assert.equal(scene.start, cursor);
    assert.ok(scene.duration > 0);
    cursor += scene.duration;
  }
  assert.equal(cursor, TOTAL_FRAMES);
});

test("getSceneMidpointSeconds returns strictly increasing midpoints", () => {
  assert.deepEqual(getSceneMidpointSeconds(), [1.0, 4.0, 8.5, 13.5, 18.0, 21.5]);
});

test("resolveWebpDestination stages fallback preview until both clips exist or --publish is passed", () => {
  assert.equal(
    resolveWebpDestination(
      {
        hasScreenMirrorClip: false,
        screenMirrorDurationSec: 0,
        hasFileDropClip: false,
        fileDropDurationSec: 0,
        hasDesktopRailDarkAsset: false,
      },
      false,
    ),
    "dist/demo-fallback-preview.webp",
  );

  assert.equal(
    resolveWebpDestination(
      {
        hasScreenMirrorClip: true,
        screenMirrorDurationSec: 5.0,
        hasFileDropClip: false,
        fileDropDurationSec: 0,
        hasDesktopRailDarkAsset: false,
      },
      false,
    ),
    "dist/demo-fallback-preview.webp",
  );

  assert.equal(
    resolveWebpDestination(
      {
        hasScreenMirrorClip: true,
        screenMirrorDurationSec: 5.0,
        hasFileDropClip: true,
        fileDropDurationSec: 5.0,
        hasDesktopRailDarkAsset: false,
      },
      false,
    ),
    "docs/media/demo.webp",
  );

  assert.equal(
    resolveWebpDestination(
      {
        hasScreenMirrorClip: false,
        screenMirrorDurationSec: 0,
        hasFileDropClip: false,
        fileDropDurationSec: 0,
        hasDesktopRailDarkAsset: false,
      },
      true,
    ),
    "docs/media/demo.webp",
  );
});

test("normalizeClipManifest safely rejects malformed fields and short durations", () => {
  assert.deepEqual(normalizeClipManifest(null), {
    hasScreenMirrorClip: false,
    screenMirrorDurationSec: 0,
    hasFileDropClip: false,
    fileDropDurationSec: 0,
    hasDesktopRailDarkAsset: false,
  });

  assert.deepEqual(
    normalizeClipManifest({
      hasScreenMirrorClip: true,
      screenMirrorDurationSec: 0.4,
      hasFileDropClip: "yes",
      fileDropDurationSec: 5.0,
      hasDesktopRailDarkAsset: true,
    }),
    {
      hasScreenMirrorClip: false,
      screenMirrorDurationSec: 0,
      hasFileDropClip: false,
      fileDropDurationSec: 0,
      hasDesktopRailDarkAsset: true,
    },
  );

  assert.deepEqual(
    normalizeClipManifest({
      hasScreenMirrorClip: true,
      screenMirrorDurationSec: 5.0,
      hasFileDropClip: true,
      fileDropDurationSec: 4.8,
      hasDesktopRailDarkAsset: false,
    }),
    {
      hasScreenMirrorClip: true,
      screenMirrorDurationSec: 5.0,
      hasFileDropClip: true,
      fileDropDurationSec: 4.8,
      hasDesktopRailDarkAsset: false,
    },
  );
});
