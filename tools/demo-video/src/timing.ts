export const FPS = 60;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const TOTAL_FRAMES = 1380; // 23.0s @ 60fps
export const MIN_CLIP_DURATION_SEC = 0.5;
export const MAX_WEBP_BYTES = 6 * 1024 * 1024; // 6.0 MiB

export type SceneId =
  | "hero"
  | "connect"
  | "screenMirror"
  | "fileTransfer"
  | "focusedUi"
  | "outro";

export interface SceneSpec {
  readonly id: SceneId;
  readonly start: number;
  readonly duration: number;
}

export const SCENES: readonly SceneSpec[] = [
  { id: "hero", start: 0, duration: 120 }, // 0.0s - 2.0s
  { id: "connect", start: 120, duration: 240 }, // 2.0s - 6.0s
  { id: "screenMirror", start: 360, duration: 300 }, // 6.0s - 11.0s
  { id: "fileTransfer", start: 660, duration: 300 }, // 11.0s - 16.0s
  { id: "focusedUi", start: 960, duration: 240 }, // 16.0s - 20.0s
  { id: "outro", start: 1200, duration: 180 }, // 20.0s - 23.0s
];

export interface ClipManifest {
  hasScreenMirrorClip: boolean;
  screenMirrorDurationSec: number;
  hasFileDropClip: boolean;
  fileDropDurationSec: number;
  hasDesktopRailDarkAsset: boolean;
}

export const EMPTY_CLIP_MANIFEST: ClipManifest = {
  hasScreenMirrorClip: false,
  screenMirrorDurationSec: 0,
  hasFileDropClip: false,
  fileDropDurationSec: 0,
  hasDesktopRailDarkAsset: false,
};

export function getScene(id: SceneId): SceneSpec {
  const found = SCENES.find((s) => s.id === id);
  if (!found) {
    throw new Error(`Unknown scene id: ${id}`);
  }
  return found;
}

export function getSceneMidpointSeconds(): number[] {
  return SCENES.map((s) => (s.start + s.duration / 2) / FPS);
}

export function normalizeClipManifest(raw: unknown): ClipManifest {
  if (typeof raw !== "object" || raw === null) {
    return { ...EMPTY_CLIP_MANIFEST };
  }
  const obj = raw as Record<string, unknown>;

  const smDur =
    typeof obj.screenMirrorDurationSec === "number" &&
    Number.isFinite(obj.screenMirrorDurationSec)
      ? obj.screenMirrorDurationSec
      : 0;
  const smOk =
    obj.hasScreenMirrorClip === true && smDur > MIN_CLIP_DURATION_SEC;

  const fdDur =
    typeof obj.fileDropDurationSec === "number" &&
    Number.isFinite(obj.fileDropDurationSec)
      ? obj.fileDropDurationSec
      : 0;
  const fdOk = obj.hasFileDropClip === true && fdDur > MIN_CLIP_DURATION_SEC;

  return {
    hasScreenMirrorClip: smOk,
    screenMirrorDurationSec: smOk ? smDur : 0,
    hasFileDropClip: fdOk,
    fileDropDurationSec: fdOk ? fdDur : 0,
    hasDesktopRailDarkAsset: obj.hasDesktopRailDarkAsset === true,
  };
}

export function resolveWebpDestination(
  manifest: ClipManifest,
  publishFlag: boolean,
): "docs/media/demo.webp" | "dist/demo-fallback-preview.webp" {
  const normalized = normalizeClipManifest(manifest);
  if (
    publishFlag ||
    (normalized.hasScreenMirrorClip && normalized.hasFileDropClip)
  ) {
    return "docs/media/demo.webp";
  }
  return "dist/demo-fallback-preview.webp";
}
