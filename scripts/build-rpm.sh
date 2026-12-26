#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SPEC_FILE="$REPO_ROOT/packaging/phonelink-desktop.spec"
DIST_DIR="$REPO_ROOT/dist"

if ! command -v rpmbuild >/dev/null 2>&1; then
    echo "Error: rpmbuild not found. Install with: sudo dnf install rpm-build python3-devel desktop-file-utils" >&2
    exit 1
fi

VERSION="$(awk '/^Version:/ { print $2; exit }' "$SPEC_FILE")"
if [[ -z "$VERSION" ]]; then
    echo "Error: Could not read Version from $SPEC_FILE" >&2
    exit 1
fi

TOPDIR="$(mktemp -d -t phonelink-rpmbuild-XXXXXX)"
cleanup() {
    rm -rf "$TOPDIR"
}
trap cleanup EXIT

mkdir -p "$TOPDIR"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS} "$DIST_DIR"

TARBALL="$TOPDIR/SOURCES/phonelink-desktop-${VERSION}.tar.gz"
git -C "$REPO_ROOT" archive \
    --format=tar.gz \
    --prefix="phonelink-desktop-${VERSION}/" \
    HEAD > "$TARBALL"

cp "$SPEC_FILE" "$TOPDIR/SPECS/phonelink-desktop.spec"

rpmbuild --define "_topdir $TOPDIR" -bb "$TOPDIR/SPECS/phonelink-desktop.spec"

RPM_PATH="$(find "$TOPDIR/RPMS/noarch" -maxdepth 1 -name "phonelink-desktop-${VERSION}-*.noarch.rpm" | head -n 1)"
if [[ -z "$RPM_PATH" || ! -f "$RPM_PATH" ]]; then
    echo "Error: Expected noarch RPM was not produced under $TOPDIR/RPMS/noarch" >&2
    exit 1
fi

OUT_RPM="$DIST_DIR/$(basename "$RPM_PATH")"
cp -f "$RPM_PATH" "$OUT_RPM"
(
    cd "$DIST_DIR"
    sha256sum "$(basename "$OUT_RPM")" > "$(basename "$OUT_RPM").sha256"
)

echo "Built RPM: $OUT_RPM"
echo "Checksum:  ${OUT_RPM}.sha256"
