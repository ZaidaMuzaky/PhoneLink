# Phase 1, Plan 1: Foundation, Protocol & Encrypted Wi-Fi Pairing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish the repository foundation (`AGENTS.md`, `PROGRESS.md`, `docs/protocol.md`, shared JSON test vectors, Fedora/Android dev toolchains) and build + verify encrypted local Wi-Fi pairing (QR code + manual IP/6-digit code with both-side SAS confirmation), mutual-TLS 1.3 control channel, Avahi/NSD LAN discovery, and the HyperOS 3 onboarding shell between Fedora Workstation 45 and Xiaomi 12.

**Architecture:** A monorepo with a native Python 3 + GTK4/Libadwaita desktop app (`desktop/`, pure Fedora 45 system RPMs + `Gio.DBus`) and a native Kotlin + Jetpack Compose Android app (`android/`, `AndroidKeyStore` ECDSA P-256) communicating over a single port (`54870`) using canonical length-prefixed JSON frames over TLS 1.3. Desktop uses one live `CERT_OPTIONAL` `SSLContext` loaded with pinned phone PEMs (accepting cert-less sockets strictly for `pair_*` frames during active pairing, then closing and requiring full mTLS on reconnect). Fedora advertises `_phonelink._tcp` via Avahi `Gio.DBus`; Android tries last-known IP first, falls back to scoped `MulticastLock` + `NsdManager`, and runs inside a `connectedDevice` foreground service with `RECEIVE_BOOT_COMPLETED` recovery.

**Tech Stack:**
- **Desktop (Fedora Workstation 45, Python 3.15+):** System RPMs only (`python3-gobject` GTK4/Libadwaita/`Gio.DBus`, `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`, `avahi-tools`, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`). Zero `pip`/venv, zero `dbus-next`, zero Pillow.
- **Android (Xiaomi 12 / HyperOS 3):** Kotlin 2.0+, AGP 8.7+, Jetpack Compose BOM, Gradle 8.10+ Wrapper (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`), `kotlinx.serialization`, `AndroidKeyStore` (ECDSA P-256, no BouncyCastle), pure-FOSS `CameraX` + `com.google.zxing:core` (QR), JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-01-phonelink-design.md`

---

## Global Constraints

- **Target Platforms:** Fedora Workstation 45 (GNOME / Wayland, `firewalld`, PipeWire) and Xiaomi 12 running HyperOS 3 (Android 15–16).
- **Zero Cost (\$0):** All libraries, certificates, and APK sideloading are free and open source; no cloud relay or Play Store dependency.
- **No Runtime ADB / Developer Options:** Temporary `adb install` and `adb logcat` are allowed strictly during development/testing; runtime apps have zero ADB dependency.
- **Lightweight Desktop & Mobile:** No Chromium/WebKit browser engine on desktop; Android background sync must use `connectedDevice` FGS (never `dataSync`, which hits Android 15's 6-hour daily cap).
- **Protocol Single Source of Truth:** Every wire message and field name must be defined in `docs/protocol.md` and validated against `shared/test-vectors/` by both Python and Kotlin test suites.
- **Progress Tracking:** Update `PROGRESS.md` after every completed task with what passed, hardware verification status, gotchas discovered, and the exact next task.
- **Stock GNOME Wayland Lifecycle:** Desktop installs `~/.local/bin/phonelink-desktop`, `~/.local/share/applications/dev.phonelink.Desktop.desktop` (`DBusActivatable=true`), and `~/.local/share/dbus-1/services/dev.phonelink.Desktop.service` matching `application_id = "dev.phonelink.Desktop"`. Window hides on close (`PairingWindow.set_hide_on_close(True)`), `PhoneLinkApp` calls `self.hold()` in `do_startup()`, and `Ctrl+Q` quits cleanly. (Login autostart toggle in `~/.config/autostart/` is deferred to Plan 2.)

## Review Focus

1. **Corrupted, oversized, or signed-Int-overflow TLS frames:** A length prefix of `0`, `> 1_048_576`, or `0x80000000` (`2147483648`, which reads negative in JVM `DataInputStream.readInt()`), invalid UTF-8, `v != 1`, or non-object JSON/payload must cleanly raise `ProtocolError`/`ProtocolException` and close the socket without OOM or crash.
2. **Multi-interface Fedora LAN IP selection:** Virtual/loopback/link-local interfaces (`lo`, `virbr*`, `docker*`, `podman*`, `br-*`, `veth*`, `169.254.*`) must be excluded from QR `ips`, and an empty LAN list must show an inline Adw banner instead of crashing.
3. **Pairing security (expiry, lockout, race, both-side SAS MITM defense):** Pairing sessions expire after 180s, lock out after 5 failed attempts (with 500ms failure backoff and `hmac.compare_digest`), bind `PENDING_CONFIRM` to a single `(conn_id, client_fp, cert_pem)` (rejecting concurrent attempts), close the pairing socket immediately after `pair_result`, and require **both-side SAS confirmation** (user taps **Codes Match** on Android AND clicks **Confirm** on Fedora) before either side pins certificates on manual pairing.
4. **Mutual-TLS unpinned certificate rejection:** Outside an active pairing session, any TLS client with no cert or an unpinned cert must be rejected immediately (tested with real `ssl` sockets and freshly generated client certs).
5. **Laptop suspend/resume, phone Wi-Fi handoff & duplicate connections:** Both sides enforce a **90s idle timeout** (desktop sends `ping` every **30s**, configurable for fast tests); `PrepareForSleep` (desktop) and `NetworkCallback` (Android) act as fast-path reconnect triggers; Fedora enforces a **newest-wins single-connection rule per `(device_id, channel)`** with `if self._active[key] is conn` cleanup guard.

---

## File Structure

```text
PhoneLink/
├── AGENTS.md
├── PROGRESS.md
├── docs/
│   ├── protocol.md
│   └── superpowers/
│       ├── specs/2026-12-01-phonelink-design.md
│       └── plans/2026-12-01-phase1-plan1-foundation-and-pairing.md
├── shared/
│   └── test-vectors/
│       ├── control_frames.json
│       └── pairing_payload.json
├── scripts/
│   ├── setup-fedora.sh
│   └── setup-android-toolchain.sh
├── desktop/
│   ├── pyproject.toml
│   ├── data/
│   │   ├── dev.phonelink.Desktop.desktop
│   │   └── dev.phonelink.Desktop.service
│   ├── phonelink/
│   │   ├── __init__.py
│   │   ├── app.py
│   │   ├── protocol/
│   │   │   ├── __init__.py
│   │   │   └── framing.py
│   │   ├── security/
│   │   │   ├── __init__.py
│   │   │   ├── identity.py
│   │   │   └── pairing.py
│   │   ├── net/
│   │   │   ├── __init__.py
│   │   │   ├── server.py
│   │   │   ├── avahi.py
│   │   │   └── sleep_monitor.py
│   │   └── ui/
│   │       ├── __init__.py
│   │       └── pairing_window.py
│   └── tests/
│       ├── test_vectors.py
│       ├── test_identity.py
│       ├── test_pairing.py
│       ├── test_framing.py
│       ├── test_server.py
│       └── test_desktop_packaging.py
└── android/
    ├── settings.gradle.kts
    ├── build.gradle.kts
    ├── gradle/wrapper/...
    └── app/
        ├── build.gradle.kts
        └── src/
            ├── main/
            │   ├── AndroidManifest.xml
            │   └── java/dev/phonelink/companion/
            │       ├── MainActivity.kt
            │       ├── protocol/
            │       │   ├── ProtocolException.kt
            │       │   ├── Messages.kt
            │       │   └── FrameCodec.kt
            │       ├── security/
            │       │   ├── IdentityStore.kt
            │       │   └── PairingPayload.kt
            │       ├── net/
            │       │   ├── DiscoveryClient.kt
            │       │   └── ControlClient.kt
            │       ├── service/
            │       │   ├── ConnectionForegroundService.kt
            │       │   └── BootReceiver.kt
            │       └── ui/
            │           ├── PermissionChecker.kt
            │           ├── OnboardingScreen.kt
            │           └── PairingScreen.kt
            └── test/java/dev/phonelink/companion/
                ├── FrameCodecTest.kt
                ├── PairingPayloadTest.kt
                └── PermissionCheckerTest.kt
```

---

## Tasks

### Task 0: Fedora & Android Dev Toolchain Bootstrap

**Files:**
- Create: `scripts/setup-fedora.sh`
- Create: `scripts/setup-android-toolchain.sh`

**Interfaces:**
- Consumes: Fedora Workstation 45 host
- Produces:
  - Installed Fedora 45 system RPMs (`python3-gobject`, `gtk4`, `libadwaita`, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`, `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`, `avahi-tools`).
  - Active `firewalld` rule on the Wi-Fi interface's zone (only if port `54870/tcp` or `mdns` is not already allowed), applied both runtime and `--permanent`.
  - Installed `~/.local/bin/phonelink-desktop`, `~/.local/share/applications/dev.phonelink.Desktop.desktop`, and `~/.local/share/dbus-1/services/dev.phonelink.Desktop.service` (installed once Task 4 creates the data files; `setup-fedora.sh` skips missing launcher templates cleanly on initial run).
  - Installed JDK 21 (`java-21-openjdk-devel`), dev-only `android-tools` (`adb`), Android SDK (`~/Android/Sdk` with `platforms;android-35`, `build-tools;35.0.0`, `platform-tools`), and Gradle 8.10+ for wrapper generation.

- [ ] **Step 1: Write `scripts/setup-fedora.sh` and `scripts/setup-android-toolchain.sh`**

  - `setup-fedora.sh`: Reject `EUID == 0` (so `~/.local/share/` never lands in `/root`); install Fedora RPMs via `sudo dnf install -y ...`; verify `gst-inspect-1.0 openh264dec` and `gst-inspect-1.0 gtk4paintablesink` exit 0; check `avahi-daemon` active; detect active Wi-Fi zone with `firewall-cmd --get-zone-of-interface=<if>` and add `54870/tcp` + `mdns` runtime & `--permanent` only if not already permitted; install `~/.local/bin/phonelink-desktop` (sets `PYTHONPATH=<repo>/desktop` and `exec python3 -m phonelink.app "$@"`), `.desktop`, `.service`, and run `update-desktop-database ~/.local/share/applications` when template files exist.
  - `setup-android-toolchain.sh`: Reject `EUID == 0`; install `java-21-openjdk-devel` and `android-tools`; download Android `commandlinetools-linux` to `~/Android/Sdk/cmdline-tools/latest`; accept licenses and install `platforms;android-35`, `build-tools;35.0.0`, `platform-tools`; download Gradle 8.10.2 to `~/.local/opt/gradle` if `gradle` is missing; write `sdk.dir=$HOME/Android/Sdk` to `android/local.properties` when `android/` exists.

- [ ] **Step 2: Syntax-check and run both scripts**

Run: `bash -n scripts/setup-fedora.sh && bash -n scripts/setup-android-toolchain.sh && ./scripts/setup-fedora.sh && ./scripts/setup-android-toolchain.sh`
Expected: Both scripts exit 0; `python3 -m pytest --version`, `gst-inspect-1.0 openh264dec >/dev/null`, `gst-inspect-1.0 gtk4paintablesink >/dev/null`, `javac -version`, and `adb --version` all succeed.

---

### Task 1: Repo Foundation, Anti-Hallucination Docs, `docs/protocol.md` & Shared Test Vectors

**Files:**
- Create: `AGENTS.md`
- Create: `PROGRESS.md`
- Create: `docs/protocol.md`
- Create: `shared/test-vectors/control_frames.json`
- Create: `shared/test-vectors/pairing_payload.json`
- Create: `desktop/pyproject.toml`
- Test: `desktop/tests/test_vectors.py`

**Interfaces:**
- Consumes: `docs/superpowers/specs/2026-12-01-phonelink-design.md`
- Produces:
  - Protocol version `1`, default TLS 1.3 port `54870`, framing `[uint32_be length][utf8 canonical JSON]` (`MAX_FRAME_BYTES = 1_048_576`).
  - Canonical wire JSON: UTF-8 (`ensure_ascii=False`), compact separators (`,` and `:`), integers only (no floats), fixed envelope key order `v, id, type, ts, payload`.
  - Envelope schema: `{"v":1,"id":"<uuid>","type":"<str>","ts":<unix_ms>,"payload":{...}}`.
  - Exact Plan 1 `payload` schemas:
    - `pair_request`: `{"mode":"qr"|"manual","credential":"<token_or_6digit>","device_id":"<client_cert_sha256>","device_name":"<str>","client_cert_pem":"<pem>"}`
    - `pair_confirm`: `{"verification_code":"<6_digits>","device_name":"<str>"}`
    - `pair_result`: `{"accepted":true|false,"reason":"<str>","host_name":"<str>"}`
    - `hello`: `{"channel":"control"|"media","session_id":"<str>","device_id":"<cert_sha256>","device_name":"<str>","app_version":"<str>","capabilities":["notifications","screen"]}`
    - `ping`: `{}`
    - `pong`: `{}`
  - Reserved media-channel binary framing on port `54870` (after `hello{channel:"media"}`): `[u32_be len][u8 flags (bit0=keyframe, bit1=config)][u64_be pts_us][H.264 NAL bytes]`.
  - QR payload JSON schema: `{"v":1,"ips":["192.168.1.42"],"port":54870,"token":"<hex32>","cert_sha256":"<hex64_lower>","host":"<hostname>"}`.
  - Canonical SAS formula: `int.from_bytes(sha256(f"phonelink-v1-sas:{desktop_fp.lower()}:{client_fp.lower()}".encode("ascii")).digest()[:4], "big") % 1_000_000` formatted as 6 zero-padded digits (`"{:06d}"`).
  - `shared/test-vectors/control_frames.json` structure: `{"valid":[{"name":"...","message":{...},"frame_hex":"..."}, ...], "invalid_frame_lengths":[0, 1048577, 2147483648]}` (includes a non-ASCII UTF-8 `device_name` vector).
  - `shared/test-vectors/pairing_payload.json` structure: `{"valid":[{"name":"...","raw_json":"...","payload":{...}}], "invalid":[{"name":"...","raw_json":"..."}], "sas_vectors":[{"desktop_fp":"...","client_fp":"...","expected_code":"..."}]}`.

- [ ] **Step 1: Initialize git repository on `main` and commit approved design spec + setup scripts**

Run: `git init -b main && git add docs/superpowers/ scripts/ && git commit -m "docs: add approved design spec, Plan 1, and toolchain setup scripts"`
Expected: Clean initial commit on `main`.

- [ ] **Step 2: Write failing shared-vector validation test in `desktop/tests/test_vectors.py`**

```python
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def test_control_frames_vectors_schema_and_non_ascii():
    vectors = json.loads((ROOT / "shared/test-vectors/control_frames.json").read_text(encoding="utf-8"))
    assert len(vectors["valid"]) >= 6
    assert any(not case["message"]["payload"].get("device_name", "").isascii() for case in vectors["valid"])
    for case in vectors["valid"]:
        assert set(case.keys()) == {"name", "message", "frame_hex"}
        assert list(case["message"].keys()) == ["v", "id", "type", "ts", "payload"]
        assert case["message"]["v"] == 1
    assert set(vectors["invalid_frame_lengths"]) >= {0, 1_048_577, 2_147_483_648}

def test_pairing_and_sas_vectors_schema():
    vectors = json.loads((ROOT / "shared/test-vectors/pairing_payload.json").read_text(encoding="utf-8"))
    valid = vectors["valid"][0]["payload"]
    assert set(valid.keys()) == {"v", "ips", "port", "token", "cert_sha256", "host"}
    assert len(valid["cert_sha256"]) == 64
    assert len(vectors["invalid"]) >= 3
    assert len(vectors["sas_vectors"]) >= 1
    assert len(vectors["sas_vectors"][0]["expected_code"]) == 6
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd desktop && python3 -m pytest tests/test_vectors.py -v`
Expected: FAIL (`FileNotFoundError`).

- [ ] **Step 4: Create `AGENTS.md`, `PROGRESS.md`, `docs/protocol.md`, `shared/test-vectors/*.json`, and `desktop/pyproject.toml`**

- `AGENTS.md` (<90 lines): read `PROGRESS.md` & `docs/protocol.md` first; never change wire schemas without updating `docs/protocol.md` + `shared/test-vectors/`; stay on pure Fedora RPMs + `Gio.DBus` + Kotlin (no ADB at runtime, no browser engine); run tests before marking done; update `PROGRESS.md` after every task.
- `desktop/pyproject.toml`: `[tool.pytest.ini_options] pythonpath = ["."]` and `asyncio_mode = "auto"`.
- `docs/protocol.md`: Full specification of every interface listed above, plus heartbeat (30s ping / 90s idle timeout), newest-wins per `(device_id, channel)`, Avahi TXT (`v=1`, `host=<hostname>`, `fp=<first 16 hex>`), and reserved Phase 1 message types for Plans 2–3.
- `shared/test-vectors/control_frames.json` & `pairing_payload.json`: Generated programmatically with exact canonical UTF-8 bytes and hex strings.
- `PROGRESS.md`: Initialized with Plan 1 Tasks 0–7 checklist.

- [ ] **Step 5: Run test to verify it passes**

Run: `cd desktop && python3 -m pytest tests/test_vectors.py -v`
Expected: PASS (2 passed).

- [ ] **Step 6: Commit & update `PROGRESS.md`**

```bash
git add AGENTS.md PROGRESS.md docs/protocol.md shared/test-vectors/ desktop/pyproject.toml desktop/tests/test_vectors.py
git commit -m "chore: add repo rules, protocol spec, and shared test vectors"
```

---

### Task 2: Fedora TLS Identity, Certificate Pinning & Pairing State Machine

**Files:**
- Create: `desktop/phonelink/__init__.py`
- Create: `desktop/phonelink/security/__init__.py`
- Create: `desktop/phonelink/security/identity.py`
- Create: `desktop/phonelink/security/pairing.py`
- Test: `desktop/tests/test_identity.py`
- Test: `desktop/tests/test_pairing.py`

**Interfaces:**
- Consumes: `shared/test-vectors/pairing_payload.json`
- Produces:
  - `DeviceIdentity(cert_pem: bytes, key_pem: bytes, sha256_hex: str)` (`sha256_hex` = lowercase 64-char SHA-256 of DER cert; persisted as `cert.pem` + `key.pem` `0600`)
  - `load_or_create_identity(config_dir: Path) -> DeviceIdentity` (ECDSA P-256, `BasicConstraints(ca=False)`, EKU `CLIENT_AUTH` + `SERVER_AUTH`, valid 10 years)
  - `cert_pem_to_sha256_hex(cert_pem: bytes) -> str`
  - `TrustStore(path: Path)` storing `{"device_id", "name", "sha256_hex", "cert_pem", "paired_at"}` with `is_trusted(sha256_hex: str) -> bool`, `pin(device_id: str, name: str, cert_pem: bytes) -> str`, `unpin(device_id: str) -> None`, `list_devices() -> list[dict]`, `all_pinned_pems() -> str`
  - `list_candidate_lan_ips(interfaces: dict[str, list[str]] | None = None) -> list[str]` (when `None`, parses `ip -j addr` via stdlib `subprocess`)
  - `derive_verification_code(desktop_fp_hex: str, client_fp_hex: str) -> str`
  - `PairingState` enum (`IDLE`, `ACTIVE`, `PENDING_CONFIRM`, `COMPLETED`, `LOCKED`, `EXPIRED`)
  - `PairingBundle(qr_json: str, manual_code: str, expires_at: float)`
  - `PairingSession` with `start(identity: DeviceIdentity, port: int, host: str, ips: list[str], ttl_seconds: int = 180, max_attempts: int = 5, now: float | None = None) -> PairingBundle`, `begin_qr_pairing(conn_id: str, token: str, client_cert_pem: bytes, now: float) -> tuple[bool, str]`, `begin_manual_pairing(conn_id: str, code: str, client_cert_pem: bytes, now: float) -> tuple[bool, str | None]` (returns `(ok, sas_code)` and locks state to `PENDING_CONFIRM` bound to `(conn_id, client_fp, client_cert_pem)`), `complete_pairing(trust_store: TrustStore, conn_id: str, device_id: str, name: str, desktop_confirmed: bool, now: float) -> bool`

- [ ] **Step 1: Write failing tests in `desktop/tests/test_identity.py` and `desktop/tests/test_pairing.py`**

```python
# test_identity.py
from pathlib import Path
from phonelink.security.identity import load_or_create_identity, TrustStore

def test_load_or_create_identity_persists_ecdsa_cert_with_0600_key(tmp_path: Path):
    id1 = load_or_create_identity(tmp_path)
    id2 = load_or_create_identity(tmp_path)
    assert id1.sha256_hex == id2.sha256_hex
    assert len(id1.sha256_hex) == 64
    assert (tmp_path / "key.pem").stat().st_mode & 0o777 == 0o600

def test_trust_store_pins_pem_and_rejects_unknown(tmp_path: Path):
    client = load_or_create_identity(tmp_path / "client")
    store = TrustStore(tmp_path / "trusted_devices.json")
    assert not store.is_trusted(client.sha256_hex)
    fp = store.pin(client.sha256_hex, "Xiaomi 12", client.cert_pem)
    assert fp == client.sha256_hex
    assert store.is_trusted(client.sha256_hex)
    assert "BEGIN CERTIFICATE" in store.all_pinned_pems()
```

```python
# test_pairing.py
import json
from pathlib import Path
from phonelink.security.identity import load_or_create_identity, TrustStore
from phonelink.security.pairing import list_candidate_lan_ips, derive_verification_code, PairingSession

ROOT = Path(__file__).resolve().parents[2]

def test_sas_matches_shared_test_vectors():
    vectors = json.loads((ROOT / "shared/test-vectors/pairing_payload.json").read_text())["sas_vectors"]
    for v in vectors:
        assert derive_verification_code(v["desktop_fp"], v["client_fp"]) == v["expected_code"]

def test_candidate_lan_ips_filters_virtual_and_link_local():
    ifaces = {"lo": ["127.0.0.1"], "virbr0": ["192.168.122.1"], "docker0": ["172.17.0.1"], "wlp2s0": ["169.254.1.2", "192.168.1.42"]}
    assert list_candidate_lan_ips(ifaces) == ["192.168.1.42"]

def test_pairing_locks_after_5_failures_and_expires_after_180s(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    client = load_or_create_identity(tmp_path / "c")
    session = PairingSession()
    bundle = session.start(desktop, 54870, "fedora", ["192.168.1.42"], ttl_seconds=180, max_attempts=5, now=1000.0)
    for i in range(5):
        ok, _ = session.begin_manual_pairing(f"c{i}", "000000", client.cert_pem, now=1010.0 + i)
        assert not ok
    ok, _ = session.begin_manual_pairing("c6", bundle.manual_code, client.cert_pem, now=1020.0)
    assert not ok

def test_manual_pairing_binds_connection_blocks_concurrent_and_is_single_use(tmp_path: Path):
    desktop = load_or_create_identity(tmp_path / "d")
    c1 = load_or_create_identity(tmp_path / "c1")
    c2 = load_or_create_identity(tmp_path / "c2")
    store = TrustStore(tmp_path / "trusted.json")
    session = PairingSession()
    bundle = session.start(desktop, 54870, "fedora", ["192.168.1.42"], now=1000.0)
    assert not session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1005.0)
    ok, sas = session.begin_manual_pairing("conn1", bundle.manual_code, c1.cert_pem, now=1006.0)
    assert ok and sas == derive_verification_code(desktop.sha256_hex, c1.sha256_hex)
    ok2, _ = session.begin_manual_pairing("conn2", bundle.manual_code, c2.cert_pem, now=1007.0)
    assert not ok2
    assert not session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=False, now=1008.0)
    assert session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1009.0)
    assert store.is_trusted(c1.sha256_hex)
    assert not session.complete_pairing(store, "conn1", c1.sha256_hex, "Xiaomi 12", desktop_confirmed=True, now=1010.0)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd desktop && python3 -m pytest tests/test_identity.py tests/test_pairing.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `identity.py` and `pairing.py`**

Use `hmac.compare_digest` for token and manual code checks; filter `lo`, `virbr*`, `docker*`, `podman*`, `br-*`, `veth*`, and `169.254.*`; keep `QR` path auto-confirming after `begin_qr_pairing` succeeds.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd desktop && python3 -m pytest tests/test_identity.py tests/test_pairing.py -v`
Expected: PASS (all tests green).

- [ ] **Step 5: Commit & update `PROGRESS.md`**

```bash
git add desktop/phonelink/ desktop/tests/test_identity.py desktop/tests/test_pairing.py PROGRESS.md
git commit -m "feat(desktop): add ECDSA TLS identity, cert pinning, and pairing state machine"
```

---

### Task 3: Fedora Framed TLS 1.3 Server, Heartbeat, Avahi `Gio.DBus` & `PrepareForSleep`

**Files:**
- Create: `desktop/phonelink/protocol/__init__.py`
- Create: `desktop/phonelink/protocol/framing.py`
- Create: `desktop/phonelink/net/__init__.py`
- Create: `desktop/phonelink/net/server.py`
- Create: `desktop/phonelink/net/avahi.py`
- Create: `desktop/phonelink/net/sleep_monitor.py`
- Test: `desktop/tests/test_framing.py`
- Test: `desktop/tests/test_server.py`

**Interfaces:**
- Consumes: `DeviceIdentity`, `TrustStore`, `PairingSession`, `shared/test-vectors/control_frames.json`
- Produces:
  - `ProtocolError(Exception)`
  - `encode_frame(message: dict) -> bytes` (canonical UTF-8, `separators=(",", ":")`, `ensure_ascii=False`, fixed key order `v, id, type, ts, payload`)
  - `async def read_frame(reader: asyncio.StreamReader, max_bytes: int = 1_048_576) -> dict` (validates `1 <= length <= max_bytes`, UTF-8, JSON object, `v == 1`, object `payload`)
  - `ControlServer(identity: DeviceIdentity, trust_store: TrustStore, pairing: PairingSession, on_message: Callable[[dict], Awaitable[None]], on_connection_change: Callable[[bool, str | None], Awaitable[None]], on_manual_confirm_request: Callable[[str, str, str], Awaitable[bool]], ping_interval: float = 30.0, idle_timeout: float = 90.0, handshake_timeout: float = 10.0)` with `async def start(host: str = "0.0.0.0", port: int = 54870) -> int`, `async def send(message: dict) -> None`, `async def reset_connections() -> None`, `async def stop() -> None`
  - `AvahiPublisher(service_name: str, port: int, txt_records: list[bytes])` with `start() -> None`, `stop() -> None` (uses `Gio.DBus` system bus `org.freedesktop.Avahi`, `AddService` + `Commit()`, handles `COLLISION`, `Free()` on stop)
  - `SleepMonitor(loop: asyncio.AbstractEventLoop, on_sleep_or_wake: Callable[[bool], Awaitable[None]])` with `start() -> None`, `stop() -> None` (uses `Gio.DBus` system bus `PrepareForSleep` marshaled via `asyncio.run_coroutine_threadsafe`)

- [ ] **Step 1: Write failing tests in `desktop/tests/test_framing.py` and `desktop/tests/test_server.py`**

- `test_framing.py`: Assert `encode_frame(case["message"]).hex() == case["frame_hex"]` and `await read_frame(...) == case["message"]` for every valid case in `shared/test-vectors/control_frames.json`; assert `ProtocolError` for every `invalid_frame_lengths` (`0`, `1_048_577`, `2_147_483_648`), truncated EOF, invalid UTF-8, and `v != 1`.
- `test_server.py` (using real `ssl.SSLContext` client sockets with freshly generated ECDSA certs, `ping_interval=0.1`, `idle_timeout=0.3`):
  - `test_server_rejects_unpinned_client_cert_and_certless_when_not_pairing`
  - `test_server_qr_pairing_pins_live_context_closes_pairing_socket_and_reconnects_mtls`
  - `test_server_manual_pairing_waits_for_desktop_confirm`
  - `test_server_idle_timeout_disconnects_dead_client`
  - `test_server_newest_wins_replaces_old_connection_without_finally_clobber`
  - `test_server_reset_connections_closes_active_socket_on_sleep`

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd desktop && python3 -m pytest tests/test_framing.py tests/test_server.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `framing.py`, `server.py`, `avahi.py`, and `sleep_monitor.py`**

- Single `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)` with `minimum_version = ssl.TLSVersion.TLSv1_3`, `verify_mode = ssl.CERT_OPTIONAL`, loaded with `trust_store.all_pinned_pems()` (reloaded via `ctx.load_verify_locations(cadata=new_pem)` immediately on pin).
- When `peer_der is None`: allow ONLY `pair_*` frames while `pairing.state in (ACTIVE, PENDING_CONFIRM)`, enforce 500ms failure backoff, and **always close** the pairing socket immediately after sending `pair_result`.
- When `peer_der is not None`: verify `sha256(peer_der).hexdigest()` in `trust_store` before reading any frame; enforce `handshake_timeout` on first `hello` frame; track active connections by `(device_id, channel)` with newest-wins replacement and `if self._active[key] is conn` cleanup guard; guard all socket writes with per-connection `asyncio.Lock`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd desktop && python3 -m pytest tests/test_framing.py tests/test_server.py -v`
Expected: PASS (all tests green).

- [ ] **Step 5: Commit & update `PROGRESS.md`**

```bash
git add desktop/phonelink/protocol/ desktop/phonelink/net/ desktop/tests/test_framing.py desktop/tests/test_server.py PROGRESS.md
git commit -m "feat(desktop): add framed TLS 1.3 server, Avahi Gio.DBus, and sleep monitor"
```

---

### Task 4: Fedora Minimal GTK4 Pairing UI & GNOME D-Bus Packaging

**Files:**
- Create: `desktop/phonelink/app.py`
- Create: `desktop/phonelink/ui/__init__.py`
- Create: `desktop/phonelink/ui/pairing_window.py`
- Create: `desktop/data/dev.phonelink.Desktop.desktop`
- Create: `desktop/data/dev.phonelink.Desktop.service`
- Test: `desktop/tests/test_desktop_packaging.py`

**Interfaces:**
- Consumes: `load_or_create_identity`, `TrustStore`, `PairingSession`, `ControlServer`, `AvahiPublisher`, `SleepMonitor`
- Produces:
  - `main() -> int` entry point in `desktop/phonelink/app.py`
  - `PhoneLinkApp(Adw.Application)` with `application_id = "dev.phonelink.Desktop"`, `self.hold()` in `do_startup()`, `set_accels_for_action("app.quit", ["<Primary>q"])`, single-instance `do_activate()` re-presenting existing window, dedicated asyncio thread with `GLib.idle_add` (asyncio→GTK) and `asyncio.run_coroutine_threadsafe` (GTK→asyncio), bounded graceful shutdown in `do_shutdown()`
  - `PairingWindow(Adw.ApplicationWindow)` with `self.set_hide_on_close(True)`, pure `qrcode.QRCode().get_matrix()` → `Gdk.MemoryTexture` (R8G8B8, zero Pillow), manual IP + 6-digit code display, explicit Confirm/Reject `Adw.AlertDialog` for manual pairing SAS, inline Adw banner when `list_candidate_lan_ips()` is empty, and live Connected/Waiting status banner.

- [ ] **Step 1: Write failing packaging & QR-matrix test in `desktop/tests/test_desktop_packaging.py`**

```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def test_desktop_and_dbus_service_files_match_app_id():
    desktop_file = (ROOT / "desktop/data/dev.phonelink.Desktop.desktop").read_text()
    service_file = (ROOT / "desktop/data/dev.phonelink.Desktop.service").read_text()
    assert "DBusActivatable=true" in desktop_file
    assert "StartupWMClass=dev.phonelink.Desktop" in desktop_file
    assert "Name=dev.phonelink.Desktop" in service_file
    assert "--gapplication-service" in service_file
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd desktop && python3 -m pytest tests/test_desktop_packaging.py -v`
Expected: FAIL (`FileNotFoundError`).

- [ ] **Step 3: Implement `app.py`, `pairing_window.py`, `dev.phonelink.Desktop.desktop`, and `dev.phonelink.Desktop.service`**

Publish Avahi TXT records `[b"v=1", f"host={hostname}".encode(), f"fp={identity.sha256_hex[:16]}".encode()]`.

- [ ] **Step 4: Run tests, desktop validation, and install launchers via `setup-fedora.sh`**

Run: `cd desktop && python3 -m pytest -v && desktop-file-validate data/dev.phonelink.Desktop.desktop && cd .. && ./scripts/setup-fedora.sh`
Expected: All pytest suites PASS; `desktop-file-validate` and `setup-fedora.sh` exit 0.

- [ ] **Step 5: Commit & update `PROGRESS.md`**

```bash
git add desktop/phonelink/app.py desktop/phonelink/ui/ desktop/data/ desktop/tests/test_desktop_packaging.py PROGRESS.md
git commit -m "feat(desktop): add GTK4 pairing UI and GNOME D-Bus desktop packaging"
```

---

### Task 5: Android Project Skeleton, Shared-Vector Codec, KeyStore mTLS Client & Discovery

**Files:**
- Create: `android/settings.gradle.kts`, `android/build.gradle.kts`, `android/app/build.gradle.kts`, `android/gradle/wrapper/...`
- Create: `android/app/src/main/AndroidManifest.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/ProtocolException.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/Messages.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/protocol/FrameCodec.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/security/IdentityStore.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/security/PairingPayload.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/net/DiscoveryClient.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/net/ControlClient.kt`
- Test: `android/app/src/test/java/dev/phonelink/companion/FrameCodecTest.kt`
- Test: `android/app/src/test/java/dev/phonelink/companion/PairingPayloadTest.kt`

**Interfaces:**
- Consumes: `docs/protocol.md`, `shared/test-vectors/` (mounted via `sourceSets["test"].resources.srcDir("../../shared/test-vectors")` in `android/app/build.gradle.kts`)
- Produces:
  - `dev.phonelink.companion.protocol.ProtocolException`
  - `Envelope(v: Int, id: String, type: String, ts: Long, payload: JsonObject)`
  - `FrameCodec.encode(envelope: Envelope): ByteArray` and `FrameCodec.read(input: InputStream, maxBytes: Int = 1_048_576): Envelope` (checks `len <= 0 || len > maxBytes`, `v == 1`, valid UTF-8, object `payload`)
  - `PairingPayload.parse(rawJson: String): Result<PairingPayload>` and `deriveVerificationCode(desktopFpHex: String, clientFpHex: String): String`
  - `IdentityStore` with `getOrCreateClientIdentity(): ClientIdentity` (`AndroidKeyStore` ECDSA P-256, `PURPOSE_SIGN`, `DIGEST_SHA256/384/512`, no BouncyCastle), `getPinnedDesktop(): PinnedDesktop?`, `pinDesktop(host: String, port: Int, hostName: String, sha256Hex: String)`, `clearPairing()`, `isPaired(): Boolean`
  - `ConnectionState` sealed interface (`Disconnected`, `Connecting`, `Connected(val hostName: String)`, `Error(val message: String)`)
  - `ControlClient` with `pairWithQr(payload: PairingPayload): Result<Unit>`, `pairManually(ip: String, port: Int, code: String, onVerificationCode: suspend (String) -> Boolean): Result<Unit>` (suspends until user taps **Codes Match** on Android before pinning `desktopFp`), `connect(host: String, port: Int, network: Network? = null): Flow<ConnectionState>`, `suspend fun send(envelope: Envelope)`
  - `DiscoveryClient` with `discover(expectedFpPrefix: String): Flow<DiscoveredHost>`, `observeWifiOrVpnNetwork(): Flow<Network?>`

- [ ] **Step 1: Bootstrap Gradle Kotlin/Compose project (`minSdk = 31`, `compileSdk = 35`, `targetSdk = 35`) and generate real Gradle wrapper**

Declare manifest permissions: `INTERNET`, `ACCESS_NETWORK_STATE`, `CHANGE_NETWORK_STATE`, `CHANGE_WIFI_MULTICAST_STATE`, `RECEIVE_BOOT_COMPLETED`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_CONNECTED_DEVICE`, `POST_NOTIFICATIONS`, `ACCESS_NOTIFICATION_POLICY`, `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, `QUERY_ALL_PACKAGES`, `CAMERA`.

- [ ] **Step 2: Write failing JUnit 4 tests in `FrameCodecTest.kt` and `PairingPayloadTest.kt`**

Load `control_frames.json` and `pairing_payload.json` via classloader; assert exact byte-for-byte hex parity on all valid frames, `ProtocolException` on `0`, `1_048_577`, and `2_147_483_648`, and exact SAS match on `sas_vectors`.

- [ ] **Step 3: Run unit tests to verify they fail**

Run: `cd android && ./gradlew testDebugUnitTest`
Expected: FAIL (unimplemented classes).

- [ ] **Step 4: Implement `ProtocolException.kt`, `Messages.kt`, `FrameCodec.kt`, `IdentityStore.kt`, `PairingPayload.kt`, `DiscoveryClient.kt`, and `ControlClient.kt`**

- During `pairWithQr` / `pairManually`: pass `keyManagers = null` so Fedora's `CERT_OPTIONAL` accepts the pairing socket without a client cert; close the pairing socket immediately after `pair_result`, then reconnect with a custom `X509ExtendedKeyManager` unconditionally returning `"phonelink_client"` for `EC` key types.
- During `pairManually`: use session-scoped TOFU `X509TrustManager` capturing server leaf cert SHA-256, compute SAS, and persist `desktopFp` **only** if both `onVerificationCode(sas)` returns `true` AND `pair_result.accepted == true`.
- Set `soTimeout = 90_000` (matching 30s desktop ping / 90s idle timeout); serialize writes with `Mutex`; try last-known IP first (3s connect timeout) before bounded 15s NSD browse under `MulticastLock(setReferenceCounted=false)`; use `registerServiceInfoCallback` on API 34+ and mutex-serialized `resolveService` on API 31–33; bind sockets via `network.socketFactory` (preferring IPv4).

- [ ] **Step 5: Run unit tests to verify they pass**

Run: `cd android && ./gradlew testDebugUnitTest`
Expected: PASS (all JUnit 4 tests green).

- [ ] **Step 6: Commit & update `PROGRESS.md`**

```bash
git add android/ PROGRESS.md
git commit -m "feat(android): add Kotlin project, shared-vector codec, mTLS client, and discovery"
```

---

### Task 6: Android `connectedDevice` FGS, `BootReceiver`, HyperOS 3 Onboarding & Pure-FOSS QR UI

**Files:**
- Create: `android/app/src/main/java/dev/phonelink/companion/service/ConnectionForegroundService.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/service/BootReceiver.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/PermissionChecker.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/OnboardingScreen.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/PairingScreen.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Test: `android/app/src/test/java/dev/phonelink/companion/PermissionCheckerTest.kt`

**Interfaces:**
- Consumes: `ControlClient`, `DiscoveryClient`, `IdentityStore`, `PairingPayload`
- Produces:
  - `ConnectionForegroundService` (`android:foregroundServiceType="connectedDevice"`, `android:stopWithTask="false"`, `START_STICKY`, `IMPORTANCE_LOW` notification channel, `ServiceCompat.startForeground(...)`)
  - `BootReceiver` (`RECEIVE_BOOT_COMPLETED`, starts `ConnectionForegroundService` only if `identityStore.isPaired()`, wrapped in `try/catch (ForegroundServiceStartNotAllowedException)`)
  - `OnboardingStatus(postNotifications: Boolean, dndAccess: Boolean, batteryUnrestricted: Boolean, paired: Boolean)` with `isReadyForPhase1Pairing(): Boolean` (requires only `postNotifications` so pairing is never blocked by Plan 2/3 services or unqueryable HyperOS settings) and `missingSteps(): List<OnboardingStep>`
  - `OnboardingScreen` showing live badges for queryable permissions + informational/manual-attested rows (with `try/catch` Xiaomi MIUI deep-links falling back to App Info) for Restricted Settings, Autostart, Battery "No restrictions", and Background Pop-up, plus "Coming in Plan 2/3" badges for Notification Access & Accessibility
  - `PairingScreen` with pure-FOSS `CameraX` (`ImageAnalysis`) + `com.google.zxing:core` (`BarcodeFormat.QR_CODE` only) scanner and manual IP + 6-digit code entry with explicit **Codes Match** SAS confirmation button.

- [ ] **Step 1: Write failing unit test in `PermissionCheckerTest.kt`**

Assert `OnboardingStatus(postNotifications=false, ...).isReadyForPhase1Pairing() == false`, `OnboardingStatus(postNotifications=true, ...).isReadyForPhase1Pairing() == true`, and exact ordered `missingSteps()`.

- [ ] **Step 2: Run unit test to verify it fails**

Run: `cd android && ./gradlew testDebugUnitTest`
Expected: FAIL (`Unresolved reference: PermissionChecker`).

- [ ] **Step 3: Implement `ConnectionForegroundService.kt`, `BootReceiver.kt`, `PermissionChecker.kt`, `OnboardingScreen.kt`, `PairingScreen.kt`, and `MainActivity.kt`**

Include explicit **Disconnect** and **Unpair** actions on the main screen when paired.

- [ ] **Step 4: Run unit tests and assemble debug APK**

Run: `cd android && ./gradlew testDebugUnitTest assembleDebug`
Expected: PASS and `android/app/build/outputs/apk/debug/app-debug.apk` built cleanly.

- [ ] **Step 5: Commit & update `PROGRESS.md`**

```bash
git add android/ PROGRESS.md
git commit -m "feat(android): add connectedDevice FGS, BootReceiver, HyperOS 3 onboarding, and QR UI"
```

---

### Task 7: End-to-End Real-Hardware Verification (Fedora 45 + Xiaomi 12 HyperOS 3)

**Files:**
- Modify: `PROGRESS.md`

**Interfaces:**
- Consumes: Fedora desktop app (`~/.local/bin/phonelink-desktop`) + Android debug APK (`android/app/build/outputs/apk/debug/app-debug.apk`)
- Produces: Verified Plan 1 milestone recorded in `PROGRESS.md`.

- [ ] **Step 1: Launch Fedora desktop app and verify Avahi advertisement**

Run: `~/.local/bin/phonelink-desktop &` and `avahi-browse -rt _phonelink._tcp`
Expected: GTK4 Pairing window opens showing QR code and manual IP + 6-digit code; Avahi shows `_phonelink._tcp` with `v=1`, `host=...`, and `fp=...`.

- [ ] **Step 2: Install Android APK on Xiaomi 12**

Run: `adb install -r android/app/build/outputs/apk/debug/app-debug.apk` *(Note: if HyperOS blocks USB install without a Mi account, copy `app-debug.apk` over LAN/USB and install via Xiaomi Files app.)*
Expected: App installs cleanly; onboarding checklist displays live badges and opens HyperOS settings cleanly.

- [ ] **Step 3: Verify all 5 real-hardware scenarios**

1. **QR Pairing:** Scan QR code → mutual TLS 1.3 connects within 2s; both apps show `Connected`.
2. **Manual Both-Side SAS Pairing:** Unpair → enter IP + 6-digit code → both phone and desktop show the exact same 6-digit SAS code → connection completes only after confirming on **both** devices.
3. **Wi-Fi Toggle Reconnect:** Toggle Wi-Fi off/on on Xiaomi 12 → reconnects automatically without re-pairing.
4. **Phone Reboot Reconnect:** Reboot Xiaomi 12 (with HyperOS Autostart + Battery "No restrictions" set) → `BootReceiver` starts `ConnectionForegroundService` and reconnects automatically.
5. **GNOME Lifecycle & Suspend/Resume:** Close Fedora window → reopen from GNOME Dash (single instance, still connected) → suspend/resume laptop → reconnects cleanly → `Ctrl+Q` quits completely.

- [ ] **Step 4: Update `PROGRESS.md` with Plan 1 completion and any hardware gotchas, then commit**

```bash
git add PROGRESS.md
git commit -m "docs: mark Phase 1 Plan 1 verified on Fedora 45 and Xiaomi 12"
```
