#!/usr/bin/env bash
set -euo pipefail

PURGE_CONFIG=0
for arg in "$@"; do
    case "$arg" in
        --purge-config)
            PURGE_CONFIG=1
            ;;
        -h|--help)
            cat <<'EOF'
Usage: ./scripts/uninstall-fedora.sh [--purge-config]

Removes user-level PhoneLink desktop files installed by scripts/setup-fedora.sh.
Pass --purge-config to also delete ~/.config/phonelink and ~/.cache/phonelink.
EOF
            exit 0
            ;;
        *)
            echo "Error: Unknown option '$arg'. Use --help for usage." >&2
            exit 1
            ;;
    esac
done

rm -f \
    "$HOME/.local/bin/phonelink-desktop" \
    "$HOME/.local/share/applications/dev.phonelink.Desktop.desktop" \
    "$HOME/.local/share/dbus-1/services/dev.phonelink.Desktop.service" \
    "$HOME/.local/share/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg" \
    "$HOME/.config/autostart/dev.phonelink.Desktop.desktop"

if command -v update-desktop-database >/dev/null 2>&1 && [[ -d "$HOME/.local/share/applications" ]]; then
    update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1 && [[ -d "$HOME/.local/share/icons/hicolor" ]]; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

if [[ "$PURGE_CONFIG" -eq 1 ]]; then
    rm -rf "$HOME/.config/phonelink" "$HOME/.cache/phonelink"
    echo "Removed PhoneLink config and cache directories."
fi

echo "PhoneLink user-level desktop files removed."
