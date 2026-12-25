#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
    echo "Error: Do not run this script as root or with sudo. It uses sudo internally for system steps and installs user files under \$HOME." >&2
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Installing Fedora desktop dependencies..."
sudo dnf install -y \
    python3-gobject \
    gtk4 \
    libadwaita \
    gstreamer1-plugin-gtk4 \
    gstreamer1-plugin-openh264 \
    python3-cryptography \
    python3-qrcode \
    python3-pytest \
    python3-pytest-asyncio \
    desktop-file-utils \
    avahi-tools

echo "Verifying required GStreamer plugins..."
if ! gst-inspect-1.0 openh264dec >/dev/null 2>&1; then
    echo "Error: GStreamer plugin 'openh264dec' not found. Ensure the Fedora Cisco OpenH264 repository is enabled." >&2
    exit 1
fi
if ! gst-inspect-1.0 gtk4paintablesink >/dev/null 2>&1; then
    echo "Error: GStreamer plugin 'gtk4paintablesink' not found." >&2
    exit 1
fi

if ! systemctl is-active --quiet avahi-daemon; then
    echo "Warning: avahi-daemon is not active. mDNS discovery will not work until avahi-daemon is running (sudo systemctl enable --now avahi-daemon)." >&2
fi

if command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active --quiet firewalld; then
    IFACE=""
    if command -v nmcli >/dev/null 2>&1; then
        IFACE="$(nmcli -t -f DEVICE,TYPE,STATE device status 2>/dev/null | awk -F: '$2 == "wifi" && $3 == "connected" { print $1; exit }' || true)"
    fi
    if [[ -z "$IFACE" ]]; then
        IFACE="$(ip route show default 2>/dev/null | awk '{for (i = 1; i <= NF; i++) if ($i == "dev") { print $(i + 1); exit }}' || true)"
    fi

    ZONE=""
    if [[ -n "$IFACE" ]]; then
        ZONE="$(sudo firewall-cmd --get-zone-of-interface="$IFACE" 2>/dev/null || true)"
    fi
    if [[ -z "$ZONE" || "$ZONE" == "no zone" ]]; then
        ZONE="$(sudo firewall-cmd --get-default-zone)"
    fi

    echo "Checking firewalld zone '$ZONE' (interface: ${IFACE:-default})..."
    if ! sudo firewall-cmd --zone="$ZONE" --query-port=54870/tcp >/dev/null 2>&1; then
        sudo firewall-cmd --zone="$ZONE" --add-port=54870/tcp
    fi
    if ! sudo firewall-cmd --zone="$ZONE" --permanent --query-port=54870/tcp >/dev/null 2>&1; then
        sudo firewall-cmd --zone="$ZONE" --permanent --add-port=54870/tcp
    fi

    if ! sudo firewall-cmd --zone="$ZONE" --query-service=mdns >/dev/null 2>&1; then
        sudo firewall-cmd --zone="$ZONE" --add-service=mdns
    fi
    if ! sudo firewall-cmd --zone="$ZONE" --permanent --query-service=mdns >/dev/null 2>&1; then
        sudo firewall-cmd --zone="$ZONE" --permanent --add-service=mdns
    fi
else
    echo "Warning: firewalld is not active; skipping firewall rules for 54870/tcp and mdns." >&2
fi

LOCAL_BIN="$HOME/.local/bin"
EXEC_PATH="$LOCAL_BIN/phonelink-desktop"
mkdir -p "$LOCAL_BIN"

cat > "$EXEC_PATH" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$REPO_ROOT/desktop\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m phonelink.app "\$@"
EOF
chmod +x "$EXEC_PATH"
echo "Installed launcher wrapper at $EXEC_PATH"

DESKTOP_SRC="$REPO_ROOT/desktop/data/dev.phonelink.Desktop.desktop"
SERVICE_SRC="$REPO_ROOT/desktop/data/dev.phonelink.Desktop.service"
ICON_SRC="$REPO_ROOT/desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg"
APP_DIR="$HOME/.local/share/applications"
DBUS_DIR="$HOME/.local/share/dbus-1/services"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"

if [[ -f "$DESKTOP_SRC" && -f "$SERVICE_SRC" ]]; then
    mkdir -p "$APP_DIR" "$DBUS_DIR"
    sed "s|@EXEC_PATH@|$EXEC_PATH|g" "$DESKTOP_SRC" > "$APP_DIR/dev.phonelink.Desktop.desktop"
    sed "s|@EXEC_PATH@|$EXEC_PATH|g" "$SERVICE_SRC" > "$DBUS_DIR/dev.phonelink.Desktop.service"
    if [[ -f "$ICON_SRC" ]]; then
        mkdir -p "$ICON_DIR"
        cp "$ICON_SRC" "$ICON_DIR/dev.phonelink.Desktop.svg"
        if command -v gtk-update-icon-cache >/dev/null 2>&1; then
            gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
        fi
    fi
    update-desktop-database "$APP_DIR"
    echo "Installed desktop entry, icon, and D-Bus service."
else
    echo "Skipping desktop launcher & D-Bus service installation (desktop/data/ templates not present yet)."
fi

echo "Fedora desktop setup complete."
