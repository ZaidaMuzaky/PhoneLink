# PhoneLink Wire Protocol Specification (v1)

**Status:** Active (Phase 1, Plan 1)  
**Single Source of Truth:** Every wire message, frame format, pairing formula, and discovery record MUST match this document and `shared/test-vectors/`.

---

## 1. Transport & TLS 1.3 Security

- **Port:** `54870/tcp` (single port for pairing, control channel, and media channel).
- **TLS Version:** TLS 1.3 minimum (`ssl.TLSVersion.TLSv1_3`).
- **Certificates:** ECDSA P-256 self-signed X.509 certificates (`BasicConstraints(ca=False)`, Extended Key Usage `clientAuth` + `serverAuth`, 10-year validity).
- **Fingerprint (`cert_sha256`):** Lowercase 64-character hexadecimal SHA-256 digest of the DER-encoded certificate (`sha256(der_bytes).hexdigest()`).
- **Server Verification Mode:** Desktop runs a single `CERT_OPTIONAL` `SSLContext` loaded with all pinned client certificate PEMs:
  - **Outside pairing:** Any client presenting no certificate or an unpinned certificate MUST be rejected immediately before reading frames.
  - **During active pairing (`ACTIVE` or `PENDING_CONFIRM`):** A cert-less socket is permitted **only** to exchange `pair_*` frames. Once `pair_result` is sent, the pairing socket MUST be closed immediately; subsequent connections require full mutual TLS 1.3.

---

## 2. Control Channel Framing

Every control message is sent as one length-prefixed UTF-8 JSON frame:

```text
+------------------+----------------------------------+
| uint32_be length | canonical UTF-8 JSON payload     |
| (4 bytes)        | (`length` bytes)                 |
+------------------+----------------------------------+
```

- **`MAX_FRAME_BYTES`:** `1_048_576` (1 MiB).
- **Length validation:** Receivers MUST check `1 <= length <= 1_048_576` **before** allocating frame buffers.
  - Lengths `0`, `> 1_048_576`, or `>= 2_147_483_648` (`0x80000000`, which reads negative in JVM `DataInputStream.readInt()`) MUST raise `ProtocolError` / `ProtocolException` and close the socket immediately.
- **Canonical Wire JSON:**
  - UTF-8 encoded (`ensure_ascii=False`, raw UTF-8 characters rather than `\uXXXX` escapes).
  - Compact separators `,` and `:` (no spaces or newlines).
  - Integers only on the wire (no floating-point numbers).
  - Envelope key order MUST be strictly: `v`, `id`, `type`, `ts`, `payload`.

### Envelope Schema

```json
{"v":1,"id":"<uuid>","type":"<str>","ts":1733068800000,"payload":{}}
```

| Field | Type | Constraints |
|---|---|---|
| `v` | integer | MUST equal `1` |
| `id` | string | UUID v4 string identifying the message |
| `type` | string | Non-empty message type identifier |
| `ts` | integer | Unix timestamp in milliseconds |
| `payload` | object | JSON object (`dict` / `JsonObject`), never `null` or array |

---

## 3. Plan 1 Control Message Payloads

### `pair_request` (Android → Desktop)

```json
{
  "mode": "qr",
  "credential": "<token_or_6digit>",
  "device_id": "<client_cert_sha256>",
  "device_name": "<str>",
  "client_cert_pem": "<pem>"
}
```

- `mode`: `"qr"` or `"manual"`.
- `credential`: 32-char hex `token` (QR) or 6-digit string (manual).
- `device_id`: 64-char lowercase SHA-256 hex fingerprint matching `client_cert_pem`.
- `device_name`: User-visible device name (UTF-8, may contain non-ASCII characters).
- `client_cert_pem`: PEM-encoded client certificate to pin upon pairing completion.

### `pair_confirm` (Desktop → Android, Manual Mode)

```json
{
  "verification_code": "123456",
  "device_name": "<host_name>"
}
```

- Sent when `pair_request` (`mode="manual"`) succeeds and the desktop enters `PENDING_CONFIRM`.
- `verification_code`: 6-digit SAS code derived from both fingerprints.

### `pair_result` (Desktop → Android)

```json
{
  "accepted": true,
  "reason": "paired",
  "host_name": "<host_name>"
}
```

- Sent at the conclusion of QR or manual pairing (success or rejection).
- Desktop closes the pairing socket immediately after flushing `pair_result`.

### `hello` (Android ↔ Desktop, First Frame on Authenticated mTLS Socket)

```json
{
  "channel": "control",
  "session_id": "<str>",
  "device_id": "<cert_sha256>",
  "device_name": "<str>",
  "app_version": "0.1.0",
  "capabilities": ["notifications", "screen"]
}
```

- `channel`: `"control"` or `"media"`.
- Must arrive within `handshake_timeout` (`10s` default) after mTLS handshake.

### `ping` / `pong` (Heartbeat)

- `ping`: `{}`
- `pong`: `{}`

---

## 4. QR Payload, SAS Formula & Pairing Security

### QR Code Payload JSON

```json
{
  "v": 1,
  "ips": ["192.168.1.42"],
  "port": 54870,
  "token": "<hex32>",
  "cert_sha256": "<hex64_lower>",
  "host": "<hostname>"
}
```

- `v`: integer `1`.
- `ips`: non-empty list of candidate IPv4 LAN addresses, excluding virtual/loopback/link-local interfaces (`lo`, `virbr*`, `docker*`, `podman*`, `br-*`, `veth*`, `169.254.*`).
- `port`: integer TCP port (`1..65535`, default `54870`).
- `token`: 32-char lowercase hex single-use secret.
- `cert_sha256`: 64-char lowercase hex SHA-256 of the desktop certificate.
- `host`: desktop hostname string.

### Canonical SAS Verification Code Formula

For manual pairing, both sides compute the identical 6-digit Short Authentication String (SAS):

```python
material = f"phonelink-v1-sas:{desktop_fp.lower()}:{client_fp.lower()}".encode("ascii")
code_int = int.from_bytes(hashlib.sha256(material).digest()[:4], "big") % 1_000_000
expected_code = f"{code_int:06d}"
```

### Pairing State & Security Rules

- **Session TTL:** `180` seconds (`EXPIRED` thereafter).
- **Rate Limiting & Lockout:** Maximum `5` failed attempts before `LOCKED` for the session; `500 ms` backoff on failed attempts; constant-time comparison (`hmac.compare_digest`) for tokens and manual codes.
- **QR Mode:** Android validates the TLS server certificate fingerprint against `cert_sha256` from the QR payload. Valid token + cert binds and pins immediately on both sides.
- **Manual Mode (Both-Side SAS):** Android connects using session-scoped TOFU to capture the server leaf `cert_sha256`, computes SAS, and sends `pair_request(mode="manual")`. Desktop locks `PENDING_CONFIRM` to a single `(conn_id, client_fp, client_cert_pem)` (rejecting concurrent attempts) and sends `pair_confirm`. **Both** the user on Android (**Codes Match**) and the user on Desktop (**Confirm**) must approve before either side pins certificates permanently.

---

## 5. Connection Lifecycle, Heartbeat & LAN Discovery

- **Heartbeat & Idle Timeout:** Desktop sends `ping` every `30s`; peer responds with `pong`. Both sides enforce a `90s` idle timeout (`soTimeout = 90_000` ms on Android).
- **Newest-Wins Rule:** Desktop tracks active authenticated connections keyed by `(device_id, channel)`. A new authenticated `hello` for the same `(device_id, channel)` supersedes and closes the older connection, guarded by identity check (`if self._active[key] is conn`) during cleanup.
- **Fast Reconnect Triggers:**
  - Desktop listens to `systemd-logind` `PrepareForSleep` via `Gio.DBus` to reset stale sockets on suspend/resume.
  - Android monitors Wi-Fi/VPN changes via `ConnectivityManager.NetworkCallback`, trying last-known IP first (3s timeout) before falling back to bounded NSD discovery.
- **Avahi / NSD Discovery:**
  - Service type: `_phonelink._tcp` on port `54870`.
  - TXT records:
    - `v=1`
    - `host=<hostname>`
    - `fp=<first 16 hex chars of lowercase desktop cert_sha256>`

---

## 6. Reserved Media-Channel Binary Framing (Plan 3)

After completing mTLS and sending `hello` with `"channel": "media"` on port `54870`, the media stream switches from JSON control framing to binary H.264 NAL framing:

```text
+------------+----------+------------+-------------------+
| u32_be len | u8 flags | u64_be pts | H.264 NAL bytes   |
| (4 bytes)  | (1 byte) | (8 bytes)  | (`len - 9` bytes) |
+------------+----------+------------+-------------------+
```

- `flags`:
  - Bit 0 (`0x01`): keyframe (IDR slice)
  - Bit 1 (`0x02`): codec configuration (`SPS`/`PPS`)
- Codec target: H.264 Constrained Baseline profile, `KEY_MAX_B_FRAMES = 0` for stock Fedora `openh264dec` compatibility.

---

## 7. Reserved Phase 1 Message Types (Plans 2–3)

Reserved `type` names for upcoming Phase 1 plans (exact payload schemas will be added here and in `shared/test-vectors/` before implementation):

- **Device Status & Lock State:** `device_status`, `lock_state`
- **Quick Toggles:** `quick_toggle`, `quick_toggle_state`
- **Now Playing Media:** `media_metadata`, `media_action`
- **Notifications & Filtering:** `notification_sync`, `notification_post`, `notification_dismiss`, `notification_reply`, `notification_apps`, `notification_filter_update`
- **Screen Mirroring & Remote Input:** `screen_start`, `screen_stop`, `screen_config`, `request_keyframe`, `input_event` (`tap`, `swipe`, `scroll`, `nav_action`, `text_input`)

---

## 8. Shared Test Vectors

- `shared/test-vectors/control_frames.json`: Canonical control frame byte parity (including non-ASCII UTF-8 `device_name`) and invalid frame lengths (`0`, `1048577`, `2147483648`).
- `shared/test-vectors/pairing_payload.json`: Valid/invalid QR pairing payloads and canonical SAS test vectors.
