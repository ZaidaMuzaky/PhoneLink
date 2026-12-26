#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$PROJECT_DIR/../.." && pwd)"

PUBLISH_FLAG=false
WEBP_ONLY=false
for arg in "$@"; do
  case "$arg" in
    --publish) PUBLISH_FLAG=true ;;
    --webp-only) WEBP_ONLY=true ;;
  esac
done

ASSETS_DIR="$PROJECT_DIR/public/assets"
CLIPS_DIR="$PROJECT_DIR/public/clips"
OUT_DIR="$PROJECT_DIR/out"
DIST_DIR="$REPO_ROOT/dist"
MANIFEST_TS="$PROJECT_DIR/src/clipManifest.generated.ts"
MASTER_MP4="$DIST_DIR/phonelink-demo-1080p60.mp4"
QA_SHEET="$DIST_DIR/demo-storyboard-check.png"
MAX_WEBP_BYTES=6291456 # 6.0 MiB

mkdir -p "$ASSETS_DIR" "$CLIPS_DIR" "$OUT_DIR" "$DIST_DIR"

echo "==> [1/6] Syncing static brand and screenshot assets"
cp -f "$REPO_ROOT/docs/media/"*.png "$ASSETS_DIR/"
cp -f "$REPO_ROOT/desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg" "$ASSETS_DIR/"

probe_clip_duration() {
  local path="$1"
  if [[ ! -f "$path" ]]; then
    echo "0"
    return
  fi
  local has_video
  has_video="$(ffprobe -v error -select_streams v:0 -show_entries stream=codec_type -of csv=p=0 "$path" 2>/dev/null || true)"
  if [[ "$has_video" != "video" ]]; then
    echo "0"
    return
  fi
  local dur
  dur="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$path" 2>/dev/null || echo "0")"
  if [[ -z "$dur" || "$dur" == "N/A" ]]; then
    echo "0"
    return
  fi
  awk -v d="$dur" 'BEGIN { if (d > 0.5) printf "%.3f", d; else print "0" }'
}

echo "==> [2/6] Probing optional live clips and writing manifest"
SM_PATH="$CLIPS_DIR/screen-mirror.mp4"
FD_PATH="$CLIPS_DIR/file-drop.mp4"
SM_DUR="$(probe_clip_duration "$SM_PATH")"
FD_DUR="$(probe_clip_duration "$FD_PATH")"

HAS_SM=false
HAS_FD=false
HAS_RAIL_DARK=false

awk -v d="$SM_DUR" 'BEGIN { exit !(d > 0.5) }' && HAS_SM=true || true
awk -v d="$FD_DUR" 'BEGIN { exit !(d > 0.5) }' && HAS_FD=true || true
[[ -f "$ASSETS_DIR/desktop-rail-dark.png" ]] && HAS_RAIL_DARK=true || true

cat > "$MANIFEST_TS" <<EOF
import type { ClipManifest } from "./timing";

export const CLIP_MANIFEST: ClipManifest = {
  hasScreenMirrorClip: $HAS_SM,
  screenMirrorDurationSec: $SM_DUR,
  hasFileDropClip: $HAS_FD,
  fileDropDurationSec: $FD_DUR,
  hasDesktopRailDarkAsset: $HAS_RAIL_DARK,
};
EOF

echo "    screen-mirror.mp4 : $HAS_SM (${SM_DUR}s)"
echo "    file-drop.mp4     : $HAS_FD (${FD_DUR}s)"
echo "    desktop-rail-dark : $HAS_RAIL_DARK"

WEBP_OUT="$DIST_DIR/demo-fallback-preview.webp"
if [[ "$PUBLISH_FLAG" == "true" ]] || { [[ "$HAS_SM" == "true" ]] && [[ "$HAS_FD" == "true" ]]; }; then
  WEBP_OUT="$REPO_ROOT/docs/media/demo.webp"
fi
echo "    WebP output target: $WEBP_OUT"

if [[ "$WEBP_ONLY" == "true" ]]; then
  if [[ ! -f "$MASTER_MP4" ]]; then
    echo "ERROR: --webp-only requires existing $MASTER_MP4" >&2
    exit 1
  fi
  echo "==> [3/6] Skipping Remotion render (--webp-only)"
  echo "==> [4/6] Reusing existing master MP4: $MASTER_MP4"
else
  echo "==> [3/6] Rendering single-pass 1080p60 video via Remotion (lossless PNG frames, CRF 14)"
  cd "$PROJECT_DIR"
  npx remotion browser ensure
  npx remotion render src/index.ts PhoneLinkDemo "$OUT_DIR/raw.mp4" \
    --codec=h264 \
    --image-format=png \
    --crf=14 \
    --pixel-format=yuv420p \
    --muted \
    --gl=swangle

  echo "==> [4/6] Remuxing master H.264 MP4 (faststart, zero double-encode) -> $MASTER_MP4"
  ffmpeg -y -v error -i "$OUT_DIR/raw.mp4" \
    -c:v copy -movflags +faststart -an \
    "$MASTER_MP4"

  MAX_MP4_BYTES=10485760 # 10 MiB
  MP4_BYTES="$(stat -c%s "$MASTER_MP4")"
  echo "    master MP4 size: $((MP4_BYTES / 1024)) KiB ($MP4_BYTES bytes)"
  if (( MP4_BYTES > MAX_MP4_BYTES )); then
    echo "    exceeds 10 MiB — falling back to single re-encode at CRF 16"
    ffmpeg -y -v error -i "$OUT_DIR/raw.mp4" \
      -c:v libx264 -profile:v high -level 4.2 \
      -pix_fmt yuv420p -crf 16 \
      -movflags +faststart -an \
      "$MASTER_MP4"
    MP4_BYTES="$(stat -c%s "$MASTER_MP4")"
    echo "    re-encoded MP4 size: $((MP4_BYTES / 1024)) KiB ($MP4_BYTES bytes)"
  fi
fi

echo "==> [5/6] Encoding native 1920x1080 animated WebP (-preset text, <= 6.0 MiB) -> $WEBP_OUT"
ENCODED_OK=false
for q in 90 86 82 78; do
  ffmpeg -y -v error -i "$MASTER_MP4" \
    -vf "fps=12" \
    -c:v libwebp_anim -lossless 0 -compression_level 6 -q:v "$q" \
    -loop 0 -preset text -an \
    "$WEBP_OUT"
  BYTES="$(stat -c%s "$WEBP_OUT")"
  echo "    try 1080p fps=12 q=$q -> $((BYTES / 1024)) KiB ($BYTES bytes)"
  if (( BYTES <= MAX_WEBP_BYTES )); then
    ENCODED_OK=true
    break
  fi
done

if [[ "$ENCODED_OK" != "true" ]]; then
  for q in 90 85 80; do
    ffmpeg -y -v error -i "$MASTER_MP4" \
      -vf "fps=10" \
      -c:v libwebp_anim -lossless 0 -compression_level 6 -q:v "$q" \
      -loop 0 -preset text -an \
      "$WEBP_OUT"
    BYTES="$(stat -c%s "$WEBP_OUT")"
    echo "    try 1080p fps=10 q=$q -> $((BYTES / 1024)) KiB ($BYTES bytes)"
    if (( BYTES <= MAX_WEBP_BYTES )); then
      ENCODED_OK=true
      break
    fi
  done
fi

if [[ "$ENCODED_OK" != "true" ]]; then
  echo "ERROR: WebP output exceeds 6.0 MiB budget!" >&2
  exit 1
fi

echo "==> [6/6] Generating 6-panel visual QA storyboard -> $QA_SHEET"
TMP_QA_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_QA_DIR"' EXIT
MIDPOINTS=(1.0 4.0 8.5 13.5 18.0 21.5)
for i in "${!MIDPOINTS[@]}"; do
  ffmpeg -y -v error -ss "${MIDPOINTS[$i]}" -i "$MASTER_MP4" \
    -frames:v 1 -vf "scale=640:360:flags=lanczos" \
    "$TMP_QA_DIR/panel_${i}.png"
done
ffmpeg -y -v error \
  -i "$TMP_QA_DIR/panel_0.png" \
  -i "$TMP_QA_DIR/panel_1.png" \
  -i "$TMP_QA_DIR/panel_2.png" \
  -i "$TMP_QA_DIR/panel_3.png" \
  -i "$TMP_QA_DIR/panel_4.png" \
  -i "$TMP_QA_DIR/panel_5.png" \
  -filter_complex "xstack=inputs=6:layout=0_0|w0_0|w0+w1_0|0_h0|w0_h0|w0+w1_h0" \
  "$QA_SHEET"

echo ""
echo "==> Verification Summary"
echo "--- Master MP4 ($MASTER_MP4) ---"
ffprobe -v error -show_entries format=duration,size \
  -show_entries stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate \
  -of default=noprint_wrappers=1 "$MASTER_MP4"
echo "--- Animated WebP ($WEBP_OUT) ---"
ls -lh "$WEBP_OUT"
python3 - "$WEBP_OUT" <<'PY'
import sys
with open(sys.argv[1], "rb") as f:
    hdr = f.read(30)
if hdr[:4] == b"RIFF" and hdr[8:12] == b"WEBP" and hdr[12:16] == b"VP8X":
    w = 1 + int.from_bytes(hdr[24:27], "little")
    h = 1 + int.from_bytes(hdr[27:30], "little")
    animated = bool(hdr[20] & 2)
    print(f"codec=webp width={w} height={h} animated={animated}")
else:
    print("codec=webp (unrecognized header)")
PY
echo "--- Storyboard QA ($QA_SHEET) ---"
ls -lh "$QA_SHEET"
