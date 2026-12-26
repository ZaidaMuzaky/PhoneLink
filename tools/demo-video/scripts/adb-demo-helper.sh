#!/usr/bin/env bash
set -euo pipefail

ADB_BIN="${ADB:-$HOME/Android/Sdk/platform-tools/adb}"
ADB_ARGS=()
if [[ -n "${ADB_SERIAL:-}" ]]; then
  ADB_ARGS=(-s "$ADB_SERIAL")
fi

adb_cmd() {
  "$ADB_BIN" "${ADB_ARGS[@]}" "$@"
}

DEVICE_STAGE_DIR="/sdcard/Download/PhoneLinkDemo"
LOCAL_STAGE_DIR="/tmp/phonelink-demo-files"

make_dummy_files() {
  mkdir -p "$LOCAL_STAGE_DIR"
  python3 - "$LOCAL_STAGE_DIR" <<'PY'
import pathlib, sys
root = pathlib.Path(sys.argv[1])

pdf_path = root / "release-notes.pdf"
pdf_hdr = b"%PDF-1.4\n% PhoneLink Demo Synthetic Payload\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
pdf_target = 28 * 1024 * 1024
with pdf_path.open("wb") as f:
    f.write(pdf_hdr)
    remaining = pdf_target - len(pdf_hdr)
    chunk = b"PhoneLink v1.0.0 LAN transfer demo payload line.\n" * 2048
    while remaining > 0:
        n = min(remaining, len(chunk))
        f.write(chunk[:n])
        remaining -= n

png_path = root / "architecture-diagram.png"
png_hdr = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)
png_target = 34 * 1024 * 1024
with png_path.open("wb") as f:
    f.write(png_hdr)
    remaining = png_target - len(png_hdr)
    chunk = b"\x00" * (1024 * 1024)
    while remaining > 0:
        n = min(remaining, len(chunk))
        f.write(chunk[:n])
        remaining -= n

print(f"Generated {pdf_path.name} ({pdf_path.stat().st_size} bytes) and {png_path.name} ({png_path.stat().st_size} bytes)")
PY
}

resolve_mediastore_uri() {
  local display_name="$1"
  local full_path="${DEVICE_STAGE_DIR}/${display_name}"
  local scanned
  scanned="$(adb_cmd shell "content call --uri content://media --method scan_file --arg '${full_path}'" 2>/dev/null | tr -d '\r' || true)"
  local uri
  uri="$(sed -n 's/.*\(content:\/\/media\/[^, }]*\).*/\1/p' <<< "$scanned" | head -n 1)"
  if [[ -n "$uri" ]]; then
    echo "$uri"
    return
  fi

  # Fallback: broadcast scan + query MediaStore
  adb_cmd shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d "file://${full_path}" >/dev/null || true
  sleep 1.0
  local row
  row="$(adb_cmd shell "content query --uri content://media/external/file --projection _id:_display_name --where \"_display_name='${display_name}'\"" | tr -d '\r' | tail -n 1 || true)"
  local id
  id="$(sed -n 's/.*_id=\([0-9][0-9]*\).*/\1/p' <<< "$row")"
  if [[ -n "$id" ]]; then
    echo "content://media/external/file/${id}"
  fi
}

cmd="${1:-}"
case "$cmd" in
  demo-on)
    adb_cmd shell settings put global sysui_demo_allowed 1
    adb_cmd shell am broadcast -a com.android.systemui.demo -e command enter >/dev/null
    adb_cmd shell am broadcast -a com.android.systemui.demo -e command clock -e hhmm 1000 >/dev/null
    adb_cmd shell am broadcast -a com.android.systemui.demo -e command network -e wifi show -e level 4 -e fully true >/dev/null
    adb_cmd shell am broadcast -a com.android.systemui.demo -e command network -e mobile hide >/dev/null
    adb_cmd shell am broadcast -a com.android.systemui.demo -e command battery -e level 84 -e plugged false >/dev/null
    adb_cmd shell am broadcast -a com.android.systemui.demo -e command notifications -e visible false >/dev/null
    echo "Android Demo Mode enabled."
    ;;
  demo-off)
    adb_cmd shell am broadcast -a com.android.systemui.demo -e command exit >/dev/null || true
    echo "Android Demo Mode exited."
    ;;
  focus-bento)
    adb_cmd shell input keyevent KEYCODE_WAKEUP >/dev/null || true
    adb_cmd shell am start -n dev.phonelink.companion/.MainActivity >/dev/null
    echo "Brought PhoneLink MainActivity to foreground."
    ;;
  scroll-demo)
    adb_cmd shell input swipe 540 1750 540 750 650
    sleep 0.55
    adb_cmd shell input swipe 540 1650 540 850 650
    sleep 0.55
    adb_cmd shell input swipe 540 850 540 1750 650
    echo "Scroll demo completed."
    ;;
  stage-files)
    make_dummy_files
    adb_cmd shell mkdir -p "$DEVICE_STAGE_DIR"
    adb_cmd push "$LOCAL_STAGE_DIR/release-notes.pdf" "$DEVICE_STAGE_DIR/release-notes.pdf"
    adb_cmd push "$LOCAL_STAGE_DIR/architecture-diagram.png" "$DEVICE_STAGE_DIR/architecture-diagram.png"

    URI1="$(resolve_mediastore_uri "release-notes.pdf")"
    URI2="$(resolve_mediastore_uri "architecture-diagram.png")"
    if [[ -z "$URI1" || -z "$URI2" ]]; then
      echo "ERROR: Could not resolve MediaStore content:// URIs (URI1='$URI1' URI2='$URI2')." >&2
      exit 1
    fi
    if [[ "$URI1" != content://* || "$URI2" != content://* ]]; then
      echo "ERROR: Refusing non-content URI (URI1='$URI1' URI2='$URI2')." >&2
      exit 1
    fi
    cat > "$LOCAL_STAGE_DIR/uris.env" <<EOF
URI1='$URI1'
URI2='$URI2'
EOF
    echo "Staged and indexed content URIs: $URI1 , $URI2"
    ;;
  trigger-share)
    if [[ ! -f "$LOCAL_STAGE_DIR/uris.env" ]]; then
      echo "ERROR: Missing $LOCAL_STAGE_DIR/uris.env — run stage-files first." >&2
      exit 1
    fi
    # shellcheck disable=SC1091
    source "$LOCAL_STAGE_DIR/uris.env"
    adb_cmd shell am start -a android.intent.action.SEND \
      -n dev.phonelink.companion/.transfer.ShareActivity \
      -t application/pdf \
      --eu android.intent.extra.STREAM "$URI1" \
      --grant-read-uri-permission
    sleep 0.25
    adb_cmd shell am start -a android.intent.action.SEND \
      -n dev.phonelink.companion/.transfer.ShareActivity \
      -t image/png \
      --eu android.intent.extra.STREAM "$URI2" \
      --grant-read-uri-permission
    echo "Triggered ShareActivity transfers."
    ;;
  stage-and-share)
    "$0" stage-files
    "$0" trigger-share
    ;;
  cleanup-staged)
    adb_cmd shell rm -rf "$DEVICE_STAGE_DIR" || true
    rm -rf "$LOCAL_STAGE_DIR" || true
    echo "Cleaned staged demo files."
    ;;
  *)
    echo "Usage: $0 {demo-on|demo-off|focus-bento|scroll-demo|stage-files|trigger-share|stage-and-share|cleanup-staged}" >&2
    exit 2
    ;;
esac
