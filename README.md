<div align="center">
  <img src="desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg" width="96" alt="PhoneLink logo" />
  <h1>PhoneLink</h1>
  <p><strong>Private, local Wi-Fi Android companion for Fedora GNOME / Wayland.</strong></p>
  <p>No cloud relays. No accounts. No ADB. Pure native GTK4 / Libadwaita + Kotlin Jetpack Compose.</p>

  <p>
    <a href="https://github.com/ZaidaMuzaky/PhoneLink/releases"><img src="https://img.shields.io/badge/release-v1.0.0-0284C7?style=flat-square" alt="Release v1.0.0" /></a>
    <img src="https://img.shields.io/badge/Fedora-45%20%C2%B7%20GNOME%2FWayland-3C6EB4?style=flat-square&logo=fedora&logoColor=white" alt="Fedora 45 GNOME/Wayland" />
    <img src="https://img.shields.io/badge/Android-12%E2%80%9316-3DDC84?style=flat-square&logo=android&logoColor=white" alt="Android 12-16" />
    <img src="https://img.shields.io/badge/security-TLS%201.3%20mTLS-0C4A6E?style=flat-square" alt="TLS 1.3 mTLS" />
    <img src="https://img.shields.io/badge/privacy-No%20Cloud%20%C2%B7%20No%20ADB-0F766E?style=flat-square" alt="No Cloud No ADB" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22D3EE?style=flat-square" alt="MIT License" /></a>
  </p>
</div>

---

## Demo

<div align="center">
  <img src="docs/media/demo.webp" width="860" alt="PhoneLink hybrid demo showing live H.264 screen mirroring, LAN file transfer, minimizable Fedora sidebar, and Dark/Light themes" />
  <br />
  <sub><em>Connect in seconds, mirror your phone screen and transfer files over encrypted local Wi-Fi, and collapse the Fedora sidebar to a 64px rail.</em></sub>
</div>
<!-- Optional HD upgrade: drag dist/phonelink-demo-1080p60.mp4 into the GitHub README web editor to replace the <img> above with a native inline <video> player. -->

## Screenshots

### Fedora Desktop (GTK4 / Libadwaita)

| Expanded Sidebar · Dark | Minimized 64px Rail · Light |
| :---: | :---: |
| <img src="docs/media/desktop-dark.png" alt="PhoneLink Fedora desktop dark theme with expanded 255px sidebar" /> | <img src="docs/media/desktop-rail-light.png" alt="PhoneLink Fedora desktop light theme with minimized 64px icon rail" /> |

### Android Companion (Material 3 Expressive Bento)

| Connect-First Welcome | Bento Home · Dark | Bento Home · Light |
| :---: | :---: | :---: |
| <img src="docs/media/android-welcome-dark.png" width="240" alt="PhoneLink Android Connect-First welcome screen" /> | <img src="docs/media/android-home-dark.png" width="240" alt="PhoneLink Android Bento Home in dark mode" /> | <img src="docs/media/android-home-light.png" width="240" alt="PhoneLink Android Bento Home in light mode" /> |

---

## Features at a Glance

| Feature | What you get |
| :--- | :--- |
| **Notifications & Media** | Live GNOME `GNotification` mirroring, inline replies, per-app filter catalog with icons, Now Playing controls, and two-way DND / Ringer toggles. |
| **Screen Mirroring** | Low-latency H.264 mirroring (`openh264dec` / `vah264dec` → `gtk4paintablesink`), live portrait/landscape rotation, and remote touch/scroll/keyboard control via Accessibility Service. |
| **SMS & Contacts** | Threaded conversations, search, MMS viewing, contact lookup, dual-SIM picker, and live SMS alerts without needing `ROLE_SMS`. |
| **Phone Calls & HFP Audio** | Incoming/active call banner, answer/decline/mute/hang-up, call-log pagination, contacts dialer, dual-SIM dialing, and native PipeWire Bluetooth HFP audio + DTMF tones. |
| **Photos Gallery** | Paginated phone photo grid, thumbnail cache, lightbox preview, save-as, copy-to-clipboard, and drag-out export. |
| **File Transfer** | Fast LAN multi-file transfers (drag-and-drop, picker, Android Share Sheet) with SHA-256 verification and mid-flight cancellation. |
| **Shared Clipboard** | Bidirectional UTF-8 text & image clipboard sync with echo-loop protection and automatic `EXTRA_IS_SENSITIVE` skipping. |
| **Modern, Focused UI** | Unified **Synced Link — Ocean** branding, Fedora minimizable sidebar (`0` top tabs), and Android Connect-First Bento layout in dark & light themes. |

---

## Architecture & Security

```mermaid
flowchart LR
  subgraph Phone["Android 12-16 (Kotlin + Compose)"]
    AUI["Bento Home & Share Sheet"]
    FGS["connectedDevice FGS<br/>AndroidKeyStore ECDSA P-256"]
  end

  subgraph LAN["Local Wi-Fi Only (No Cloud · No ADB)"]
    TLS["TLS 1.3 mTLS · Port 54870/tcp<br/>Control · Media · Transfer"]
    MDNS["mDNS (_phonelink._tcp)"]
    HFP["Bluetooth HFP (Optional)<br/>PipeWire AudioGateway1"]
  end

  subgraph Desktop["Fedora 45 (GTK4 / Libadwaita)"]
    SRV["ControlServer & TransferManager"]
    DUI["Unified Sidebar UI & GStreamer"]
  end

  AUI --> FGS
  FGS <--> TLS <--> SRV
  FGS -. discovery .-> MDNS -.-> SRV
  FGS <-. call audio & DTMF .-> HFP <-.-> DUI
  SRV --> DUI
```

- **Zero cloud, zero accounts:** All traffic stays on your local network.
- **Zero runtime ADB:** No Developer Options or USB debugging required.
- **Mutual TLS 1.3:** Both devices generate ECDSA P-256 certificates (stored in `AndroidKeyStore` on Android), pair via QR or 6-digit code with mutual SAS verification, and pin each other's SHA-256 fingerprint.
- **Pure native stack:** Fedora uses system RPMs only (zero `pip`, zero Chromium/Electron); Android uses native Kotlin + Jetpack Compose with zero BouncyCastle or proprietary trackers.

---

## Quick Start

### Option 1 — Prebuilt Release (`v1.0.0`)

1. **Fedora Workstation:** Download `phonelink-desktop-1.0.0-1.fc45.noarch.rpm` from [Releases](https://github.com/ZaidaMuzaky/PhoneLink/releases) and install:
   ```bash
   sudo dnf install ./phonelink-desktop-1.0.0-1.fc45.noarch.rpm
   ```
   Open port `54870/tcp` and `mdns` in `firewalld` if needed:
   ```bash
   sudo firewall-cmd --permanent --add-port=54870/tcp --add-service=mdns
   sudo firewall-cmd --reload
   ```
2. **Android:** Download `PhoneLink-v1.0.0.apk` from [Releases](https://github.com/ZaidaMuzaky/PhoneLink/releases) and install it on Android 12–16 (`minSdk 31`).

### Option 2 — Install from Source

```bash
git clone https://github.com/ZaidaMuzaky/PhoneLink.git
cd PhoneLink

# Fedora desktop dependencies, firewalld rules, icon & launcher
./scripts/setup-fedora.sh

# Optional: Android JDK 21 + SDK setup and build
./scripts/setup-android-toolchain.sh
cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew assembleDebug
```

To remove a source installation cleanly:

```bash
./scripts/uninstall-fedora.sh            # keep pairing config
./scripts/uninstall-fedora.sh --purge-config
```

### Connect in 10 Seconds

1. Launch **PhoneLink** from the Fedora app grid (or run `phonelink-desktop`).
2. Open **PhoneLink** on Android and tap **Scan QR Code** (or **Enter 6-Digit Code**).
3. Confirm the matching **6-digit verification code** on both screens — you're connected.

---

## Tips & Troubleshooting

<details>
<summary><strong>Android 13+ "Restricted settings" greyed out for Notification or Accessibility access</strong></summary>

For sideloaded APKs, Android hides Notification Listener and Accessibility toggles until unlocked once: open **App Info → ⋮ (top right) → Allow restricted settings**, then return to PhoneLink's Home screen and enable the tile. The hint banner disappears automatically after your first grant.
</details>

<details>
<summary><strong>Xiaomi / Redmi / POCO (HyperOS / MIUI) background tips</strong></summary>

PhoneLink automatically detects Xiaomi/Redmi/POCO devices and shows two extra persisted shortcuts inside **Background & Battery → Xiaomi / HyperOS Tips**:
- **Background Autostart** — ensures notification listener binding and reconnects after reboot.
- **Background Pop-up Windows** — allows screen-sharing prompts and reply sheets while PhoneLink is backgrounded.
</details>

<details>
<summary><strong>Bluetooth HFP call audio & DTMF on Fedora (PipeWire / WirePlumber)</strong></summary>

Calls, call log, and dual-SIM dialing work over Wi-Fi alone (showing **Audio on phone**). For laptop speaker/microphone audio and live keypad DTMF tones, pair your phone over Bluetooth with Fedora's PipeWire `hfp_hf` role enabled; PhoneLink picks up `org.pipewire.Telephony` automatically.
</details>

---

## Building Releases & Running Tests

```bash
# Desktop test suite (Fedora 45)
cd desktop && python3 -m pytest -v

# Android unit tests
cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew testDebugUnitTest

# Build Fedora noarch RPM -> dist/
./scripts/build-rpm.sh
```

For signed Android release APKs, copy `android/keystore.properties.example` to `android/keystore.properties` (gitignored), fill in your keystore details (or set `PHONELINK_KEYSTORE_*` env vars), and run `./gradlew assembleRelease`.

- Wire protocol specification: [docs/protocol.md](docs/protocol.md)
- Release notes: [CHANGELOG.md](CHANGELOG.md)

## License

Released under the [MIT License](LICENSE).
