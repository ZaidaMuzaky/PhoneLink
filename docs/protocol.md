# PhoneLink Wire Protocol Specification (v1)

**Status:** Active (Phase 3, Plan 2)  
**Single Source of Truth:** Every wire message, frame format, pairing formula, and discovery record MUST match this document and `shared/test-vectors/`.

---

## 1. Transport & TLS 1.3 Security

- **Port:** `54870/tcp` (single port for pairing, control channel, media channel, and transfer channel).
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

- `channel`: `"control"`, `"media"`, or `"transfer"`.
- Must arrive within `handshake_timeout` (`10s` default) after mTLS handshake.

### `ping` / `pong` (Heartbeat)

- `ping`: `{}`
- `pong`: `{}`

---

## 3b. Plan 2 Control Message Payloads

Plan 2 extends the authenticated `control` channel with device status, lock state, quick toggles, Now Playing media controls, notifications, and per-app notification filtering. Plan 2 clients advertise `["notifications", "device_status", "quick_toggles", "media", "screen"]` in `hello.capabilities`.

### 1. `device_status` (Android → Desktop)

```json
{"battery_pct":85,"charging":true,"wifi_connected":true,"wifi_ssid":"Home · 5GHz","wifi_signal":3,"dnd_enabled":false,"ringer_mode":"normal","dnd_access":true}
```

- Key order: `battery_pct`, `charging`, `wifi_connected`, `wifi_ssid`, `wifi_signal`, `dnd_enabled`, `ringer_mode`, `dnd_access`.
- `battery_pct`: integer `-1..100` (`-1` when unavailable).
- `charging`: boolean.
- `wifi_connected`: boolean.
- `wifi_ssid`: string (empty `""` when disconnected or unavailable).
- `wifi_signal`: integer `0..4`.
- `dnd_enabled`: boolean.
- `ringer_mode`: `"normal" | "vibrate" | "silent"`.
- `dnd_access`: boolean (whether Android `ACCESS_NOTIFICATION_POLICY` is granted).

### 2. `lock_state` (Android → Desktop)

```json
{"locked":false,"screen_on":true}
```

- Key order: `locked`, `screen_on`.
- `locked`: boolean (`KeyguardManager.isKeyguardLocked`).
- `screen_on`: boolean.

### 3. `quick_toggle` (Desktop → Android)

```json
{"target":"dnd","value":"on"}
```

- Key order: `target`, `value`.
- `target`: `"dnd" | "ringer"`.
- `value`:
  - For `target == "dnd"`: `"on" | "off"`.
  - For `target == "ringer"`: `"normal" | "vibrate" | "silent"`.

### 4. `quick_toggle_state` (Android → Desktop)

```json
{"target":"dnd","applied":true,"reason":"ok","dnd_enabled":true,"ringer_mode":"normal","dnd_access":true}
```

- Key order: `target`, `applied`, `reason`, `dnd_enabled`, `ringer_mode`, `dnd_access`.
- `target`: `"dnd" | "ringer"`.
- `applied`: boolean.
- `reason`: `"ok" | "missing_dnd_access" | "unsupported" | "error"`.
- `dnd_enabled`: boolean (actual current DND state on phone).
- `ringer_mode`: `"normal" | "vibrate" | "silent"` (actual current ringer mode on phone).
- `dnd_access`: boolean.

### 5. `media_metadata` (Android → Desktop)

```json
{"active":true,"package_name":"com.spotify.music","app_name":"Spotify","title":"夜に駆ける","artist":"YOASOBI","album":"THE BOOK","playback_state":"playing","can_play_pause":true,"can_next":true,"can_previous":true}
```

- Key order: `active`, `package_name`, `app_name`, `title`, `artist`, `album`, `playback_state`, `can_play_pause`, `can_next`, `can_previous`.
- `playback_state`: `"playing" | "paused" | "stopped" | "buffering" | "none"`.
- When no media session is active, send `active: false`, empty strings, `playback_state: "none"`, and `false` capability flags.

### 6. `media_action` (Desktop → Android)

```json
{"action":"play_pause","package_name":"com.spotify.music"}
```

- Key order: `action`, `package_name`.
- `action`: `"play" | "pause" | "play_pause" | "next" | "previous"`.
- `package_name`: string (target session package name, or `""` for the active default session).

### 7. `notification_sync` (Android → Desktop)

```json
{"notifications":[{"key":"0|com.whatsapp|101|null|1001","package_name":"com.whatsapp","app_name":"WhatsApp","title":"Alice","body":"Dinner at 7? 🍜","post_time":1733068795000,"clearable":true,"ongoing":false,"can_reply":true,"reply_label":"Reply","icon_png_b64":""}]}
```

- Up to `100` items; `icon_png_b64` MUST be `""` in bulk `notification_sync` frames.
- Notification item object key order: `key`, `package_name`, `app_name`, `title`, `body`, `post_time`, `clearable`, `ongoing`, `can_reply`, `reply_label`, `icon_png_b64`.
- `key`: non-blank Android `StatusBarNotification.key`.
- `post_time`: integer Unix timestamp in milliseconds.
- Size budgets: `title <= 512` chars, `body <= 2048` chars.
- **Silent Sync Rule:** `notification_sync` is silent on Desktop — it replaces the sidebar notification list and withdraws vanished notifications without raising GNOME `GNotification` popups.

### 8. `notification_post` (Android → Desktop)

```json
{"notification":{"key":"0|com.whatsapp|102|null|1001","package_name":"com.whatsapp","app_name":"WhatsApp","title":"Bob","body":"On my way 🍜","post_time":1733068800015,"clearable":true,"ongoing":false,"can_reply":true,"reply_label":"Reply","icon_png_b64":"<base64>"}}
```

- Uses the identical notification item key order and text limits (`title <= 512` chars, `body <= 2048` chars).
- `icon_png_b64`: optional 32×32 PNG encoded as standard Base64 (`<= 8_192` raw PNG bytes generated by Android; receivers enforce a `<= 32_768` decoded byte safety limit and reject non-PNG bytes).

### 9. `notification_dismiss` (Desktop ↔ Android)

```json
{"key":"0|com.whatsapp|101|null|1001","source":"desktop"}
```

- Key order: `key`, `source`.
- `key`: non-blank notification key.
- `source`: `"desktop" | "android"`.
- **Idempotency & Echo Suppression:** Dismissing an already-absent key is a no-op on both sides, and receivers suppress echoing a dismiss back to the sender (`source`).

### 10. `notification_reply` (Desktop → Android)

```json
{"key":"0|com.whatsapp|102|null|1001","text":"See you soon! 🍜"}
```

- Key order: `key`, `text`.
- `key`: non-blank notification key.
- `text`: non-blank UTF-8 reply string delivered via Android `RemoteInput`.

### 11. `notification_apps` (Android → Desktop)

```json
{"default_allow":true,"apps":[{"package_name":"com.instagram.android","app_name":"Instagram","allowed":false,"icon_png_b64":""},{"package_name":"com.whatsapp","app_name":"WhatsApp","allowed":true,"icon_png_b64":""}]}
```

- Outer key order: `default_allow`, `apps`.
- App entry key order: `package_name`, `app_name`, `allowed`, `icon_png_b64`.
- Size budgets: `<= 8_192` raw PNG bytes per 32×32 icon and total serialized frame `<= 768_000` bytes (strictly under `MAX_FRAME_BYTES = 1_048_576`). When the catalog would exceed `768_000` bytes, Android drops `icon_png_b64` to `""` on overflow entries while preserving all app entries.

### 12. `notification_filter_update` (Desktop ↔ Android)

```json
{"default_allow":true,"overrides":{"com.instagram.android":false,"com.whatsapp":true}}
```

- Outer key order: `default_allow`, `overrides`.
- `overrides`: map of `package_name` (string) → `allowed` (boolean). Keys MUST be sorted alphabetically in canonical wire JSON.

### Notification Filtering & Hygiene Rules

- **Self-package exclusion:** Both `notification_apps` and `notification_post` / `notification_sync` ignore self-package `dev.phonelink.companion` unconditionally.
- **Noise exclusion:** `FLAG_GROUP_SUMMARY` notifications and non-clearable ongoing notifications (`ongoing && !clearable`) are excluded before transmission.
- **Idempotent dismiss & echo suppression:** `notification_dismiss` is idempotent on both sides and tracks forwarded/dismissed keys to prevent echo loops.

---

## 3c. Plan 3 Control Message Payloads (Screen Mirroring & Remote Control)

Plan 3 extends the authenticated `control` channel with screen mirroring lifecycle, codec configuration updates, keyframe requests, and normalized remote input injection.

### 1. `screen_start` (Desktop → Android)

```json
{"max_size":1080,"fps":30,"bitrate_bps":4000000}
```

- Key order: `max_size`, `fps`, `bitrate_bps`.
- `max_size`: integer `360..2160` (longest edge target in pixels).
- `fps`: integer `15..60`.
- `bitrate_bps`: integer `500_000..12_000_000`.

### 2. `screen_stop` (Desktop ↔ Android)

```json
{"reason":"user_stopped"}
```

- Key order: `reason`.
- `reason`: `"user_stopped" | "projection_stopped" | "permission_denied" | "phone_locked" | "encoder_error" | "disconnected"`.

### 3. `screen_config` (Android → Desktop)

```json
{"active":true,"width":720,"height":1600,"rotation":0,"accessibility_enabled":true,"state":"streaming","reason":""}
```

- Key order: `active`, `width`, `height`, `rotation`, `accessibility_enabled`, `state`, `reason`.
- `active`: boolean.
- `width`: integer `0..4320`.
- `height`: integer `0..4320`.
- `rotation`: integer in `{0, 90, 180, 270}`.
- `accessibility_enabled`: boolean.
- `state`: `"idle" | "awaiting_permission" | "streaming" | "stopped" | "error"`.
- `reason`: string (empty `""` when no error/stop reason applies).

### 4. `request_keyframe` (Desktop → Android)

```json
{}
```

- Empty JSON object. Requests an immediate IDR keyframe from the Android `MediaCodec` encoder.

### 5. `input_event` (Desktop → Android)

All coordinate values are normalized integers in `0..10000` (representing `0.0%..100.0%` of the mirrored video frame). Delta values (`dx`, `dy`) are normalized integers in `-10000..10000`.

- **`tap`:**
  ```json
  {"kind":"tap","x":5000,"y":5000,"duration_ms":50}
  ```
  - Key order: `kind`, `x`, `y`, `duration_ms`.
  - `x`, `y`: integer `0..10000`.
  - `duration_ms`: integer `10..2000`.

- **`swipe`:**
  ```json
  {"kind":"swipe","x":5000,"y":8000,"end_x":5000,"end_y":2000,"duration_ms":250}
  ```
  - Key order: `kind`, `x`, `y`, `end_x`, `end_y`, `duration_ms`.
  - `x`, `y`, `end_x`, `end_y`: integer `0..10000`.
  - `duration_ms`: integer `20..2000`.

- **`scroll`:**
  ```json
  {"kind":"scroll","x":5000,"y":5000,"dx":0,"dy":-1500,"duration_ms":150}
  ```
  - Key order: `kind`, `x`, `y`, `dx`, `dy`, `duration_ms`.
  - `x`, `y`: integer `0..10000`.
  - `dx`, `dy`: integer `-10000..10000`.
  - `duration_ms`: integer `20..2000`.

- **`nav_action`:**
  ```json
  {"kind":"nav_action","action":"back"}
  ```
  - Key order: `kind`, `action`.
  - `action`: `"back" | "home" | "recents"`.

- **`text_input`:**
  ```json
  {"kind":"text_input","text":"Hello 你好","key":""}
  ```
  - Key order: `kind`, `text`, `key`.
  - `text`: string, `len(text) <= 512` characters (UTF-8, non-ASCII allowed).
  - `key`: `"" | "backspace" | "enter" | "tab"`.
  - **XOR Rule:** Exactly one of `text` or `key` MUST be non-empty.

---

## 3d. Phase 2 Plan 1 Control Message Payloads (File Transfer)

Phase 2 Plan 1 extends the authenticated `control` channel with file/image transfer negotiation, cancellation, and completion reporting, paired with the binary `transfer` channel (§6b). Clients supporting file transfer advertise `"files"` in `hello.capabilities` (e.g., `["notifications", "device_status", "quick_toggles", "media", "screen", "files"]`).

### 1. `transfer_offer` (Android ↔ Desktop)

```json
{"transfer_id":"tx-2026-001","direction":"phone_to_desktop","purpose":"file","filename":"旅行写真 2026.jpg","mime_type":"image/jpeg","size_bytes":1048576,"photo_id":""}
```

- Key order: `transfer_id`, `direction`, `purpose`, `filename`, `mime_type`, `size_bytes`, `photo_id`.
- `transfer_id`: string matching `^[A-Za-z0-9_-]{1,128}$`.
- `direction`: `"phone_to_desktop" | "desktop_to_phone"`.
- `purpose`: `"file" | "clipboard_image" | "photo"`.
- `filename`: non-blank UTF-8 filename (receivers MUST sanitize directory components, control chars, leading dots/whitespace, and truncate to `<= 255` UTF-8 bytes preserving extension before writing to storage).
- `mime_type`: string (may be `""`).
- `size_bytes`: integer `0..4_294_967_296` (per-purpose caps: `"file"` `4_294_967_296` (4 GiB), `"clipboard_image"` `20_971_520` (20 MiB), `"photo"` `104_857_600` (100 MiB)).
- `photo_id`: string (empty `""` unless `purpose == "photo"`).

### 2. `transfer_accept` (Android ↔ Desktop)

```json
{"transfer_id":"tx-2026-001","accepted":true,"reason":"ok"}
```

- Key order: `transfer_id`, `accepted`, `reason`.
- `transfer_id`: string matching `^[A-Za-z0-9_-]{1,128}$`.
- `accepted`: boolean.
- `reason`: `"ok" | "rejected" | "too_large" | "busy" | "unsupported" | "storage_error" | "not_found"`.

### 3. `transfer_cancel` (Android ↔ Desktop)

```json
{"transfer_id":"tx-2026-001","reason":"user_cancelled"}
```

- Key order: `transfer_id`, `reason`.
- `transfer_id`: string matching `^[A-Za-z0-9_-]{1,128}$`.
- `reason`: `"user_cancelled" | "disconnected" | "io_error" | "checksum_mismatch" | "timeout"`.

### 4. `transfer_complete` (Android ↔ Desktop)

```json
{"transfer_id":"tx-2026-001","status":"completed","bytes_transferred":1048576,"sha256":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","saved_name":"旅行写真 2026.jpg","error":""}
```

- Key order: `transfer_id`, `status`, `bytes_transferred`, `sha256`, `saved_name`, `error`.
- `transfer_id`: string matching `^[A-Za-z0-9_-]{1,128}$`.
- `status`: `"completed" | "failed" | "cancelled"`.
- `bytes_transferred`: integer `0..4_294_967_296`.
- `sha256`: 64-char lowercase hexadecimal SHA-256 digest (or `""` when not completed).
- `saved_name`: sanitized final saved filename (or `""` when nothing was saved).
- `error`: string (empty `""` on success).

---

## 3e. Phase 2 Plan 2 Control Message Payloads (Shared Clipboard)

Phase 2 Plan 2 extends the authenticated `control` channel with bidirectional text and image clipboard synchronization, reusing the binary `transfer` channel (§6b) with `purpose="clipboard_image"` for image bytes. Clients supporting shared clipboard advertise `"clipboard"` in `hello.capabilities` (e.g., `["notifications", "device_status", "quick_toggles", "media", "screen", "files", "clipboard"]`).

### 1. `clipboard_sync` (Android ↔ Desktop)

```json
{"content_type":"text","text":"Hello 你好 📋","mime_type":"text/plain","size_bytes":17,"content_hash":"f822536adabd2cf4115a82655cd38fbe3f367a58077a2528ca6f6023b5a3ffb2","transfer_id":"","source":"android"}
```

```json
{"content_type":"image","text":"","mime_type":"image/png","size_bytes":65536,"content_hash":"a91182022aac34e39ff2132ae455568083a349e9c639d8c4691225be2a37f64a","transfer_id":"tx-clip-001","source":"desktop"}
```

- Key order: `content_type`, `text`, `mime_type`, `size_bytes`, `content_hash`, `transfer_id`, `source`.
- `content_type`: `"text" | "image"`.
- `text`:
  - For `content_type == "text"`: UTF-8 string whose UTF-8 byte length is `<= 262_144` bytes (256 KiB).
  - For `content_type == "image"`: MUST be `""`.
- `mime_type`:
  - For `content_type == "text"`: MUST be `"text/plain"`.
  - For `content_type == "image"`: `"image/png" | "image/jpeg" | "image/webp"`.
- `size_bytes`:
  - For `content_type == "text"`: integer `0..262_144`, MUST equal the exact UTF-8 byte length of `text`.
  - For `content_type == "image"`: integer `1..20_971_520` (20 MiB).
- `content_hash`: 64-char lowercase hexadecimal SHA-256 digest (`^[0-9a-f]{64}\z`).
  - For `content_type == "text"`: MUST equal `sha256(text.encode("utf-8")).hexdigest()`.
  - For `content_type == "image"`: SHA-256 digest of the raw image bytes (verified on transfer completion).
- `transfer_id`:
  - For `content_type == "text"`: MUST be `""`.
  - For `content_type == "image"`: valid transfer ID matching `^[A-Za-z0-9_-]{1,128}$` referencing the paired `transfer_offer(purpose="clipboard_image")`.
- `source`: `"desktop" | "android"`.
- **Loop & Privacy Rules:**
  - Receivers MUST suppress echoing a clip whose SHA-256 matches the last received remote clip (unless explicitly force-sent by the user) or the last sent clip within the duplicate window.
  - Senders MUST skip clips flagged sensitive (e.g., Android `ClipDescription.EXTRA_IS_SENSITIVE`).
  - Image bytes MUST be sniffed against PNG (`\x89PNG\r\n\x1a\n`), JPEG (`\xff\xd8\xff`), or WebP (`RIFF....WEBP`) magic bytes before offering or accepting into the clipboard.

---

## 3f. Phase 2 Plan 3 Control Message Payloads (Photos Gallery)

Phase 2 Plan 3 extends the authenticated `control` channel with recent-photos gallery listing, on-demand JPEG/PNG thumbnail fetching, full-resolution photo download requests (fulfilled via the existing binary `transfer` channel §6b with `purpose="photo"`), and live library/permission change notifications. Clients supporting the photos gallery advertise `"photos"` in `hello.capabilities` (e.g., `["notifications", "device_status", "quick_toggles", "media", "screen", "files", "clipboard", "photos"]`).

### 1. `photos_list_request` (Desktop → Android)

```json
{"limit":40,"cursor":"1733068000:42"}
```

- Key order: `limit`, `cursor`.
- `limit`: integer `1..100`.
- `cursor`: `""` (start from newest) or `<nonneg_int>:<nonneg_int>` (`<date_added_sec>:<id>` ASCII digits only).

### 2. `photos_list_response` (Android → Desktop)

```json
{"permission_granted":true,"partial_access":false,"photos":[{"photo_id":"42","filename":"旅行写真 2026.jpg","mime_type":"image/jpeg","size_bytes":2048576,"width":4032,"height":3024,"date_taken_ms":1733068000000}],"next_cursor":"1733067999:41","has_more":true}
```

- Outer key order: `permission_granted`, `partial_access`, `photos`, `next_cursor`, `has_more`.
- Photo item key order: `photo_id`, `filename`, `mime_type`, `size_bytes`, `width`, `height`, `date_taken_ms`.
- `permission_granted`, `partial_access`, `has_more`: boolean.
- `photos`: JSON array of photo items (up to `100` items per page).
- `photo_id`: non-blank string.
- `filename`, `mime_type`: string (UTF-8 non-ASCII allowed in `filename`).
- `size_bytes`, `width`, `height`, `date_taken_ms`: integer `>= 0`.
- `next_cursor`: `""` or `<nonneg_int>:<nonneg_int>` ASCII digits only.

### 3. `photo_thumbnail_request` (Desktop → Android)

```json
{"photo_ids":["42","41"],"max_dim":256}
```

- Key order: `photo_ids`, `max_dim`.
- `photo_ids`: JSON array of `1..20` items, each a non-blank string.
- `max_dim`: integer `96..512` (longest edge target in pixels).

### 4. `photo_thumbnail_response` (Android → Desktop)

```json
{"photo_id":"42","mime_type":"image/jpeg","width":256,"height":192,"data_b64":"/9j/4AAQSkZJRgABAQAAAQABAAD/2Q==","error":""}
```

- Key order: `photo_id`, `mime_type`, `width`, `height`, `data_b64`, `error`.
- `photo_id`: non-blank string.
- `mime_type`: string (e.g., `"image/jpeg"`, or `""` on error).
- `width`, `height`: integer `>= 0`.
- `data_b64`: strict RFC 4648 standard Base64 string whose decoded byte length is `<= 49_152` bytes (48 KiB). MUST be `""` when `error != ""`.
- `error`: `"" | "not_found" | "permission_denied" | "decode_error"`.

### 5. `photo_download_request` (Desktop → Android)

```json
{"transfer_id":"tx-photo-001","photo_id":"42"}
```

- Key order: `transfer_id`, `photo_id`.
- `transfer_id`: string matching `^[A-Za-z0-9_-]{1,128}$`.
- `photo_id`: non-blank string.
- Android fulfills the request by sending `transfer_offer(direction="phone_to_desktop", purpose="photo", photo_id=...)` on the control channel and streaming full-resolution bytes over `channel="transfer"` (§6b).

### 6. `photos_changed` (Android → Desktop)

```json
{"reason":"media_store_changed"}
```

- Key order: `reason`.
- `reason`: `"media_store_changed" | "permission_changed"`.

---

## 3g. Phase 3 Plan 1 Control Message Payloads (SMS Messages & Contacts)

Phase 3 Plan 1 extends the authenticated `control` channel with SMS thread browsing, read-only MMS/group-MMS metadata placeholders, Contacts search, dual-SIM-aware outgoing SMS sending, and live incoming/store/permission change notifications. Clients supporting SMS and Contacts advertise `"sms"` in `hello.capabilities` (e.g., `["notifications", "device_status", "quick_toggles", "media", "screen", "files", "clipboard", "photos", "sms"]`).

### Shared Constants & Rules

- **MMS Placeholder Body:** `"[MMS attachment — view on phone]"` (used for MMS snippets and message bodies; MMS attachments remain read-only on PhoneLink).
- **Cursor Format:** `""` (start from newest) or `<nonneg_int>:<nonneg_int>` matching `^[0-9]+:[0-9]+\z` (strict ASCII digits `0-9`, each component a non-negative signed 64-bit integer `0..9_223_372_036_854_775_807`).
- **Request ID Format:** `^[A-Za-z0-9_-]{1,128}\z` (strict ASCII).
- **SIM Subscription ID (`sub_id`):** integer `>= -1` (`-1` means default SMS subscription).

### 1. `sms_threads_request` (Desktop → Android)

```json
{"limit":30,"cursor":"1733068795000:12"}
```

- Key order: `limit`, `cursor`.
- `limit`: integer `1..100`.
- `cursor`: `""` or `<timestamp_ms>:<thread_id>` (ASCII non-negative 64-bit integers).

### 2. `sms_threads_response` (Android → Desktop)

```json
{"permission_granted":true,"sims":[{"sub_id":1,"display_name":"SIM 1","slot_index":0,"is_default":true}],"threads":[{"thread_id":"12","address":"+15551234567","display_name":"Alice","snippet":"晚餐 7 点见 🍜","timestamp_ms":1733068795000,"is_mms":false,"is_group":false,"unread_hint":true,"sub_id":1},{"thread_id":"15","address":"+15551234567,+15559876543","display_name":"Alice, Bob","snippet":"[MMS attachment — view on phone]","timestamp_ms":1733068700000,"is_mms":true,"is_group":true,"unread_hint":false,"sub_id":1}],"next_cursor":"1733068700000:15","has_more":true}
```

- Outer key order: `permission_granted`, `sims`, `threads`, `next_cursor`, `has_more`.
- `permission_granted`, `has_more`: boolean.
- `sims`: JSON array of up to `8` items. Item key order: `sub_id`, `display_name`, `slot_index`, `is_default`.
  - `sub_id`: integer `>= -1`.
  - `display_name`: string.
  - `slot_index`: integer `>= -1`.
  - `is_default`: boolean.
- `threads`: JSON array of up to `100` items. Item key order: `thread_id`, `address`, `display_name`, `snippet`, `timestamp_ms`, `is_mms`, `is_group`, `unread_hint`, `sub_id`.
  - `thread_id`: non-blank string.
  - `address`, `display_name`, `snippet`: string (UTF-8 non-ASCII allowed).
  - `timestamp_ms`: integer `>= 0`.
  - `is_mms`, `is_group`, `unread_hint`: boolean.
  - `sub_id`: integer `>= -1`.
- `next_cursor`: `""` or `<timestamp_ms>:<thread_id>` (ASCII non-negative 64-bit integers).

### 3. `sms_messages_request` (Desktop → Android)

```json
{"thread_id":"12","limit":50,"cursor":"1733068795000:101"}
```

- Key order: `thread_id`, `limit`, `cursor`.
- `thread_id`: non-blank string.
- `limit`: integer `1..100`.
- `cursor`: `""` or `<timestamp_ms>:<msg_id>` (ASCII non-negative 64-bit integers).

### 4. `sms_messages_response` (Android → Desktop)

```json
{"permission_granted":true,"thread_id":"12","messages":[{"msg_id":"101","thread_id":"12","direction":"incoming","body":"晚餐 7 点见 🍜","timestamp_ms":1733068795000,"is_mms":false,"status":"received","sub_id":1}],"next_cursor":"","has_more":false}
```

- Outer key order: `permission_granted`, `thread_id`, `messages`, `next_cursor`, `has_more`.
- `permission_granted`, `has_more`: boolean.
- `thread_id`: non-blank string.
- `messages`: JSON array of up to `100` items. Item key order: `msg_id`, `thread_id`, `direction`, `body`, `timestamp_ms`, `is_mms`, `status`, `sub_id` (strictly 8 wire keys).
  - `msg_id`, `thread_id`: non-blank string.
  - `direction`: `"incoming" | "outgoing"`.
  - `body`: string (MMS items use `"[MMS attachment — view on phone]"`).
  - `timestamp_ms`: integer `>= 0`.
  - `is_mms`: boolean.
  - `status`: `"received" | "sending" | "sent" | "delivered" | "failed"`.
  - `sub_id`: integer `>= -1`.
- `next_cursor`: `""` or `<timestamp_ms>:<msg_id>` (ASCII non-negative 64-bit integers).

### 5. `sms_send_request` (Desktop → Android)

```json
{"request_id":"sms-2026-001","address":"+15551234567","body":"好的，晚餐 7 点见 🍜","sub_id":1}
```

- Key order: `request_id`, `address`, `body`, `sub_id`.
- `request_id`: string matching `^[A-Za-z0-9_-]{1,128}\z`.
- `address`: non-blank string.
- `body`: non-empty string (`1..2_000` characters).
- `sub_id`: integer `>= -1` (default `-1`).

### 6. `sms_send_result` (Android → Desktop)

```json
{"request_id":"sms-2026-001","status":"sent","error":"","msg_id":"102","thread_id":"12"}
```

- Key order: `request_id`, `status`, `error`, `msg_id`, `thread_id`.
- `request_id`: string matching `^[A-Za-z0-9_-]{1,128}\z`.
- `status`: `"sent" | "delivered" | "failed"`.
- `error`: `"" | "permission_denied" | "invalid_address" | "no_service" | "radio_off" | "send_error"`.
  - Pairing rule: `error` MUST be non-empty when `status == "failed"`, and `""` otherwise (`"sent"` or `"delivered"`).
- `msg_id`, `thread_id`: string.

### 7. `contacts_search_request` (Desktop → Android)

```json
{"query":"Alice","limit":20}
```

- Key order: `query`, `limit`.
- `query`: string (`<= 128` characters).
- `limit`: integer `1..50`.

### 8. `contacts_search_response` (Android → Desktop)

```json
{"permission_granted":true,"contacts":[{"contact_id":"c-1","display_name":"Alice · 小明","phone_number":"+15551234567","phone_label":"Mobile"}]}
```

- Outer key order: `permission_granted`, `contacts`.
- `permission_granted`: boolean.
- `contacts`: JSON array of up to `50` items. Item key order: `contact_id`, `display_name`, `phone_number`, `phone_label`.
  - `contact_id`: non-blank string.
  - `display_name`, `phone_number`, `phone_label`: string.

### 9. `sms_changed` (Android → Desktop)

```json
{"reason":"sms_received","thread_id":"12","sender":"+15551234567","display_name":"Alice","body_preview":"晚餐 7 点见 🍜"}
```

- Key order: `reason`, `thread_id`, `sender`, `display_name`, `body_preview`.
- `reason`: `"sms_received" | "sms_store_changed" | "permission_changed"`.
- `thread_id`, `sender`, `display_name`: string.
- `body_preview`: string (`<= 512` characters).

---

## 3h. Phase 3 Plan 2 Control Message Payloads (Phone Calls & Bluetooth HFP)

Phase 3 Plan 2 extends the authenticated `control` channel with live call state, call control actions, recent call log browsing, and call log/permission change notifications. Voice audio rides over Bluetooth HFP (`hfp_hf` via native PipeWire/WirePlumber) when connected, with graceful `"Audio on phone"` fallback over Wi-Fi call control. Clients supporting calls advertise `"calls"` in `hello.capabilities` (e.g., `["notifications", "device_status", "quick_toggles", "media", "screen", "files", "clipboard", "photos", "sms", "calls"]`).

### Shared Constants & Rules

- **Cursor Format:** `""` (start from newest) or `<nonneg_int>:<nonneg_int>` matching `^[0-9]+:[0-9]+\z` (strict ASCII digits `0-9`, each component a non-negative signed 64-bit integer `0..9_223_372_036_854_775_807`).
- **SIM Subscription ID (`sub_id`):** integer `>= -1` (`-1` means default subscription).
- **DTMF Digits:** single character from `"0123456789*#"`.

### 1. `call_state` (Android → Desktop)

```json
{"state":"ringing","call_id":"call-2026-001","number":"+15551234567","display_name":"Alice · 小明","direction":"incoming","started_at_ms":1733068800601,"muted":false,"bt_hfp_active":true}
```

- Key order: `state`, `call_id`, `number`, `display_name`, `direction`, `started_at_ms`, `muted`, `bt_hfp_active`.
- `state`: `"idle" | "ringing" | "dialing" | "active"`.
- `call_id`: string (`""` when `state == "idle"`, `<= 128` characters).
- `number`, `display_name`: string (UTF-8 non-ASCII allowed).
- `direction`: `"" | "incoming" | "outgoing"` (MUST be `""` when `state == "idle"`).
- `started_at_ms`: integer `>= 0`.
- `muted`, `bt_hfp_active`: boolean.

### 2. `call_action` (Desktop → Android)

```json
{"action":"dial","number":"+15551234567","digit":"","sub_id":1}
```

```json
{"action":"dtmf","number":"","digit":"#","sub_id":-1}
```

- Key order: `action`, `number`, `digit`, `sub_id`.
- `action`: `"answer" | "decline" | "hangup" | "mute" | "unmute" | "dial" | "dtmf"`.
- `number`: non-blank string (`<= 64` characters) iff `action == "dial"`, MUST be `""` otherwise.
- `digit`: single character in `"0123456789*#"` iff `action == "dtmf"`, MUST be `""` otherwise.
- `sub_id`: integer `>= -1` (default `-1`).

### 3. `call_action_result` (Android → Desktop)

```json
{"action":"dial","accepted":true,"reason":"ok"}
```

- Key order: `action`, `accepted`, `reason`.
- `action`: `"answer" | "decline" | "hangup" | "mute" | "unmute" | "dial" | "dtmf"`.
- `accepted`: boolean.
- `reason`: `"ok" | "permission_denied" | "no_active_call" | "unsupported" | "error"`.
  - Pairing rule: `reason` MUST be `"ok"` iff `accepted == true`.

### 4. `call_log_request` (Desktop → Android)

```json
{"limit":40,"cursor":"1733068700000:201"}
```

- Key order: `limit`, `cursor`.
- `limit`: integer `1..100`.
- `cursor`: `""` or `<timestamp_ms>:<entry_id>` (ASCII non-negative 64-bit integers).

### 5. `call_log_response` (Android → Desktop)

```json
{"permission_granted":true,"entries":[{"entry_id":"201","number":"+15551234567","display_name":"Alice · 小明","call_type":"incoming","timestamp_ms":1733068700000,"duration_sec":125,"sub_id":1},{"entry_id":"200","number":"+15559876543","display_name":"Bob","call_type":"missed","timestamp_ms":1733068600000,"duration_sec":0,"sub_id":1}],"next_cursor":"1733068600000:200","has_more":true}
```

- Outer key order: `permission_granted`, `entries`, `next_cursor`, `has_more`.
- `permission_granted`, `has_more`: boolean.
- `entries`: JSON array of up to `100` items. Item key order: `entry_id`, `number`, `display_name`, `call_type`, `timestamp_ms`, `duration_sec`, `sub_id`.
  - `entry_id`: non-blank string.
  - `number`, `display_name`: string (UTF-8 non-ASCII allowed).
  - `call_type`: `"incoming" | "outgoing" | "missed" | "rejected" | "blocked" | "voicemail" | "unknown"`.
  - `timestamp_ms`, `duration_sec`: integer `>= 0`.
  - `sub_id`: integer `>= -1`.
- `next_cursor`: `""` or `<timestamp_ms>:<entry_id>` (ASCII non-negative 64-bit integers).

### 6. `calls_changed` (Android → Desktop)

```json
{"reason":"call_log_changed"}
```

- Key order: `reason`.
- `reason`: `"call_log_changed" | "permission_changed"`.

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

## 6. Media-Channel Binary Framing (Active — Plan 3)

After completing mTLS and sending `hello` with `"channel": "media"` on port `54870`, the media stream switches from JSON control framing to binary H.264 Annex-B NAL framing:

```text
+------------+----------+------------+-------------------+
| u32_be len | u8 flags | u64_be pts | H.264 NAL bytes   |
| (4 bytes)  | (1 byte) | (8 bytes)  | (`len - 9` bytes) |
+------------+----------+------------+-------------------+
```

- **`HEADER_OVERHEAD`:** `9` bytes (`1` byte `flags` + `8` bytes `u64_be pts_us`).
- **`min_len`:** `10` bytes (`9` header bytes + at least `1` byte of H.264 NAL payload).
- **`MAX_MEDIA_FRAME_BYTES`:** `4_194_304` (4 MiB).
- **Length validation:** Receivers MUST check `10 <= length <= 4_194_304` **before** allocating payload buffers.
  - Lengths `0`, `< 10`, `> 4_194_304`, or `>= 2_147_483_648` (`0x80000000`, which reads negative in JVM signed `Int`) MUST raise `ProtocolError` / `ProtocolException` and close the socket immediately.
- **`flags` (`u8`):**
  - Bit 0 (`0x01`): keyframe (IDR slice)
  - Bit 1 (`0x02`): codec configuration (`SPS`/`PPS`)
  - Bits 2..7 (`~0x03`): reserved — MUST be `0`. Receivers MUST validate `(flags & ~0x03) == 0` **before** allocating the payload buffer.
- **`pts_us` (`u64_be`):** Presentation timestamp in microseconds (`>= 0`).
- Codec target: H.264 Constrained Baseline profile, `KEY_MAX_B_FRAMES = 0` for stock Fedora `openh264dec` compatibility.

---

## 6b. Transfer-Channel Binary Framing (Active — Phase 2, Plan 1)

After completing mTLS and sending `hello` with `"channel": "transfer"` on port `54870`, the transfer stream switches from JSON control framing to binary chunk framing:

```text
+------------+----------+---------------+-------------------+
| u32_be len | u8 flags | u64_be offset | payload bytes     |
| (4 bytes)  | (1 byte) | (8 bytes)     | (`len - 9` bytes) |
+------------+----------+---------------+-------------------+
```

- **`HEADER_OVERHEAD`:** `9` bytes (`1` byte `flags` + `8` bytes `u64_be offset`).
- **`MIN_TRANSFER_FRAME_BYTES`:** `9` bytes (`9` header bytes + `0` payload bytes for `FLAG_ABORT`).
- **`MAX_TRANSFER_FRAME_BYTES`:** `1_048_576` bytes (1 MiB).
- **`DEFAULT_TRANSFER_CHUNK_BYTES`:** `65_536` bytes (64 KiB).
- **Length validation:** Receivers MUST check `9 <= length <= 1_048_576` **before** allocating payload buffers.
  - Lengths `0`, `< 9`, `> 1_048_576`, or `>= 2_147_483_648` (`0x80000000`, which reads negative in JVM signed `Int`) MUST raise `ProtocolError` / `ProtocolException` and close the socket immediately.
- **`flags` (`u8`):**
  - `0x00` (`FLAG_DATA`): file data chunk; payload length MUST be `>= 1` (`len >= 10`).
  - `0x01` (`FLAG_EOF`): end of stream carrying the 32-byte raw SHA-256 digest; payload length MUST equal `32` (`len == 41`).
  - `0x02` (`FLAG_ABORT`): stream abort; payload length MUST equal `0` (`len == 9`).
  - Bits 2..7 (`~0x03`): reserved — MUST be `0`.
  - `0x03` (`FLAG_EOF | FLAG_ABORT`): invalid — MUST be rejected.
  - Receivers MUST validate `(flags & ~0x03) == 0`, `flags != 0x03`, and the exact payload length rules **before** allocating payload buffers.
- **`offset` (`u64_be`):** Byte offset in the file (`>= 0`).

---

## 7. Control Message Types Summary

- **Plan 1 (Core & Pairing):** `pair_request`, `pair_confirm`, `pair_result`, `hello`, `ping`, `pong`.
- **Plan 2 (Status, Media, Notifications & Filters):** `device_status`, `lock_state`, `quick_toggle`, `quick_toggle_state`, `media_metadata`, `media_action`, `notification_sync`, `notification_post`, `notification_dismiss`, `notification_reply`, `notification_apps`, `notification_filter_update`.
- **Plan 3 (Screen Mirroring & Remote Control):** `screen_start`, `screen_stop`, `screen_config`, `request_keyframe`, `input_event` (`tap`, `swipe`, `scroll`, `nav_action`, `text_input`).
- **Phase 2 Plan 1 (File Transfer):** `transfer_offer`, `transfer_accept`, `transfer_cancel`, `transfer_complete`.
- **Phase 2 Plan 2 (Shared Clipboard):** `clipboard_sync`.
- **Phase 2 Plan 3 (Photos Gallery):** `photos_list_request`, `photos_list_response`, `photo_thumbnail_request`, `photo_thumbnail_response`, `photo_download_request`, `photos_changed`.
- **Phase 3 Plan 1 (SMS Messages & Contacts):** `sms_threads_request`, `sms_threads_response`, `sms_messages_request`, `sms_messages_response`, `sms_send_request`, `sms_send_result`, `contacts_search_request`, `contacts_search_response`, `sms_changed`.
- **Phase 3 Plan 2 (Phone Calls & Bluetooth HFP):** `call_state`, `call_action`, `call_action_result`, `call_log_request`, `call_log_response`, `calls_changed`.

---

## 8. Shared Test Vectors

- `shared/test-vectors/control_frames.json`: Canonical Plan 1, Plan 2, Plan 3, Phase 2 Plan 1, Phase 2 Plan 2, Phase 2 Plan 3, Phase 3 Plan 1, and Phase 3 Plan 2 control frame byte parity (56 valid vectors including non-ASCII UTF-8 strings) and invalid frame lengths (`0`, `1048577`, `2147483648`).
- `shared/test-vectors/media_frames.json`: Canonical Plan 3 binary media frame vectors (`config_sps_pps`, `keyframe_idr`, `delta_slice`), invalid frame lengths (`0`, `9`, `4194305`, `2147483648`), and invalid flags (`4`, `255`).
- `shared/test-vectors/transfer_frames.json`: Canonical Phase 2 Plan 1 binary transfer frame vectors (`data_chunk`, `eof_sha256`, `abort_stream`), invalid frame lengths (`0`, `8`, `1048577`, `2147483648`), invalid flags (`3`, `4`, `255`), and invalid per-flag payload lengths (`DATA`: `[0]`, `EOF`: `[0, 31, 33]`, `ABORT`: `[1]`).
- `shared/test-vectors/pairing_payload.json`: Valid/invalid QR pairing payloads and canonical SAS test vectors.
