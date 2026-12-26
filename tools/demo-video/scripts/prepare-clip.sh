#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 4 ]]; then
  echo "Usage: $0 <raw_input.mp4> <screen-mirror|file-drop> [start_sec=0.5] [duration_sec=5.0]" >&2
  exit 2
fi

RAW_IN="$1"
CLIP_NAME="$2"
START_SEC="${3:-0.5}"
DURATION_SEC="${4:-5.0}"

if [[ "$CLIP_NAME" != "screen-mirror" && "$CLIP_NAME" != "file-drop" ]]; then
  echo "ERROR: clip name must be 'screen-mirror' or 'file-drop', got '$CLIP_NAME'" >&2
  exit 2
fi

if [[ ! -f "$RAW_IN" ]]; then
  echo "ERROR: input file not found: $RAW_IN" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$PROJECT_DIR/../.." && pwd)"
CLIPS_DIR="$PROJECT_DIR/public/clips"
DIST_DIR="$REPO_ROOT/dist"

mkdir -p "$CLIPS_DIR" "$DIST_DIR"

HAS_VIDEO="$(ffprobe -v error -select_streams v:0 -show_entries stream=codec_type -of csv=p=0 "$RAW_IN" 2>/dev/null || true)"
if [[ "$HAS_VIDEO" != "video" ]]; then
  echo "ERROR: no video stream in $RAW_IN" >&2
  exit 1
fi

RAW_DUR="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$RAW_IN")"
if awk -v r="$RAW_DUR" 'BEGIN { exit !(r < 1.0) }'; then
  echo "ERROR: raw clip too short (${RAW_DUR}s < 1.0s) — window may have been static or closed early." >&2
  exit 1
fi
START_SEC="$(awk -v s="$START_SEC" -v d="$DURATION_SEC" -v r="$RAW_DUR" 'BEGIN {
  if (r <= d) { print "0"; }
  else if (s + d > r) { printf "%.3f", r - d; }
  else { printf "%.3f", s; }
}')"

OUT_MP4="$CLIPS_DIR/${CLIP_NAME}.mp4"
PRIVACY_PNG="$DIST_DIR/privacy-check-${CLIP_NAME}.png"

# Auto-crop Mutter window-capture black padding if present (e.g., 1040x700 inside 2560x1440)
DETECTED_CROP="$(ffmpeg -ss "$START_SEC" -i "$RAW_IN" -t 2 -vf "cropdetect=24:2:0" -f null - 2>&1 \
  | grep -oE "crop=[0-9]+:[0-9]+:[0-9]+:[0-9]+" \
  | sort | uniq -c | sort -rn | head -n 1 | awk '{print $2}' || true)"

VF_CHAIN="scale=trunc(iw/2)*2:trunc(ih/2)*2,fps=60"
if [[ -n "$DETECTED_CROP" ]]; then
  echo "==> Detected non-black window crop: $DETECTED_CROP"
  VF_CHAIN="${DETECTED_CROP},scale=trunc(iw/2)*2:trunc(ih/2)*2,fps=60"
fi

echo "==> Normalizing $RAW_IN (start=${START_SEC}s dur=${DURATION_SEC}s) -> $OUT_MP4"
ffmpeg -y -v error \
  -ss "$START_SEC" -i "$RAW_IN" -t "$DURATION_SEC" \
  -vf "$VF_CHAIN" \
  -c:v libx264 -profile:v high -pix_fmt yuv420p -crf 18 \
  -movflags +faststart -an \
  "$OUT_MP4"

CLIP_DUR="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT_MP4")"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

# 4 evenly spaced privacy-check timestamps
for i in 0 1 2 3; do
  TS="$(awk -v i="$i" -v d="$CLIP_DUR" 'BEGIN { printf "%.3f", d * (0.10 + i * 0.26) }')"
  ffmpeg -y -v error -ss "$TS" -i "$OUT_MP4" \
    -frames:v 1 -vf "scale=640:-2:flags=lanczos" \
    "$TMP_DIR/p_${i}.png"
done

ffmpeg -y -v error \
  -i "$TMP_DIR/p_0.png" \
  -i "$TMP_DIR/p_1.png" \
  -i "$TMP_DIR/p_2.png" \
  -i "$TMP_DIR/p_3.png" \
  -filter_complex "xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0" \
  "$PRIVACY_PNG"

echo "--- Prepared Clip ($OUT_MP4) ---"
ffprobe -v error -show_entries format=duration,size \
  -show_entries stream=codec_name,width,height,pix_fmt,r_frame_rate \
  -of default=noprint_wrappers=1 "$OUT_MP4"
echo "--- Privacy Strip ($PRIVACY_PNG) ---"
ls -lh "$PRIVACY_PNG"
