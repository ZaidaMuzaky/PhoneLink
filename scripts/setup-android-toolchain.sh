#!/usr/bin/env bash
set -euo pipefail

if [[ "$EUID" -eq 0 ]]; then
    echo "Error: Do not run this script as root or with sudo. It uses sudo internally for system packages and installs SDK/Gradle under \$HOME." >&2
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Installing Android platform tools (adb)..."
PKGS=(android-tools)
if ! command -v unzip >/dev/null 2>&1; then
    PKGS+=(unzip)
fi
if ! command -v curl >/dev/null 2>&1; then
    PKGS+=(curl)
fi
if ! command -v tar >/dev/null 2>&1; then
    PKGS+=(tar)
fi
sudo dnf install -y "${PKGS[@]}"

JDK_DIR="$HOME/.local/opt/jdk-21"
if [[ ! -x "$JDK_DIR/bin/javac" ]]; then
    echo "Installing portable Eclipse Temurin JDK 21 to $JDK_DIR (required for Gradle 8.10 + AGP 8.7 on Fedora 45)..."
    mkdir -p "$HOME/.local/opt"
    TMP_JDK_DIR="$(mktemp -d)"
    trap 'rm -rf "$TMP_JDK_DIR"' EXIT
    JDK_TAR="$TMP_JDK_DIR/temurin-21.tar.gz"
    curl -fSL "https://api.adoptium.net/v3/binary/latest/21/ga/linux/x64/jdk/hotspot/normal/eclipse" -o "$JDK_TAR"
    mkdir -p "$TMP_JDK_DIR/extract"
    tar -xzf "$JDK_TAR" -C "$TMP_JDK_DIR/extract"
    EXTRACTED_JDK="$(find "$TMP_JDK_DIR/extract" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
    rm -rf "$JDK_DIR"
    mv "$EXTRACTED_JDK" "$JDK_DIR"
    rm -rf "$TMP_JDK_DIR"
    trap - EXIT
fi
export JAVA_HOME="$JDK_DIR"
export PATH="$JAVA_HOME/bin:$PATH"
echo "Using JDK: $("$JAVA_HOME/bin/javac" -version 2>&1)"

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
