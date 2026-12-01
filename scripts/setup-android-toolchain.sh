#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
    echo "Error: Do not run this script as root or with sudo. It uses sudo internally for system packages and installs SDK/Gradle under \$HOME." >&2
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Installing JDK 21 and Android platform tools..."
PKGS=(java-21-openjdk-devel android-tools)
if ! command -v unzip >/dev/null 2>&1; then
    PKGS+=(unzip)
fi
if ! command -v curl >/dev/null 2>&1; then
    PKGS+=(curl)
fi
sudo dnf install -y "${PKGS[@]}"

SDK_ROOT="${ANDROID_HOME:-$HOME/Android/Sdk}"
CMDLINE_DIR="$SDK_ROOT/cmdline-tools"
SDKMANAGER="$CMDLINE_DIR/latest/bin/sdkmanager"

if [[ ! -x "$SDKMANAGER" ]]; then
    echo "Downloading Android command-line tools to $CMDLINE_DIR/latest..."
    mkdir -p "$CMDLINE_DIR"
    TMP_SDK_DIR="$(mktemp -d)"
    trap 'rm -rf "$TMP_SDK_DIR"' EXIT
    CMDLINE_ZIP="$TMP_SDK_DIR/commandlinetools-linux-11076708_latest.zip"
    curl -fSL "https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip" -o "$CMDLINE_ZIP"
    unzip -q "$CMDLINE_ZIP" -d "$TMP_SDK_DIR/extract"
    rm -rf "$CMDLINE_DIR/latest"
    mv "$TMP_SDK_DIR/extract/cmdline-tools" "$CMDLINE_DIR/latest"
    rm -rf "$TMP_SDK_DIR"
    trap - EXIT
fi

echo "Accepting Android SDK licenses and installing SDK components..."
{ yes || true; } | "$SDKMANAGER" --sdk_root="$SDK_ROOT" --licenses >/dev/null
"$SDKMANAGER" --sdk_root="$SDK_ROOT" "platforms;android-35" "build-tools;35.0.0" "platform-tools"

GRADLE_BIN="$HOME/.local/opt/gradle/gradle-8.10.2/bin/gradle"
if ! command -v gradle >/dev/null 2>&1; then
    if [[ ! -x "$GRADLE_BIN" ]]; then
        echo "Downloading Gradle 8.10.2 to $HOME/.local/opt/gradle..."
        mkdir -p "$HOME/.local/opt/gradle"
        TMP_GRADLE_DIR="$(mktemp -d)"
        trap 'rm -rf "$TMP_GRADLE_DIR"' EXIT
        GRADLE_ZIP="$TMP_GRADLE_DIR/gradle-8.10.2-bin.zip"
        curl -fSL "https://services.gradle.org/distributions/gradle-8.10.2-bin.zip" -o "$GRADLE_ZIP"
        unzip -q "$GRADLE_ZIP" -d "$HOME/.local/opt/gradle"
        rm -rf "$TMP_GRADLE_DIR"
        trap - EXIT
    fi
    mkdir -p "$HOME/.local/bin"
    ln -sf "$GRADLE_BIN" "$HOME/.local/bin/gradle"
    echo "Linked Gradle to $HOME/.local/bin/gradle"
fi

if [[ -d "$REPO_ROOT/android" ]]; then
    printf 'sdk.dir=%s\n' "$SDK_ROOT" > "$REPO_ROOT/android/local.properties"
    echo "Wrote $REPO_ROOT/android/local.properties"
else
    echo "Skipping android/local.properties: $REPO_ROOT/android does not exist yet."
fi

echo "Android toolchain setup complete."
