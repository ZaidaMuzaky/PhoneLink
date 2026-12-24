# Phase 3: Communications (SMS + Contacts, Phone Calls + BlueZ/PipeWire HFP) — Design Document

**Date:** 2026-12-25  
**Status:** Approved (2026-12-25)  
**Scope Size:** Phase 3 — Modular Delivery (2 Decoupled Sequential Plans: Plan 1 SMS + Contacts → Pre-Plan-2 Host HFP Spike → Plan 2 Phone Calls + Bluetooth HFP)  
**Parent Spec:** `docs/superpowers/specs/2026-12-01-phonelink-design.md`

---

## 1. Intent & Why

Phases 1 and 2 delivered pairing, mTLS 1.3 transport, device status, quick toggles, Now Playing media controls, notification sync/reply/filtering, video-only screen mirroring with Accessibility remote control, bidirectional file transfer, shared clipboard (text + image), and a read-only Photos Gallery — all verified live on **Fedora Workstation 45 (GNOME / Wayland)** and **Xiaomi 12 (HyperOS 3 / Android 15–16)**.

Phase 3 completes **Microsoft Phone Link parity for everyday communications** between the two devices — at **\$0 cost**, using pure Fedora 45 system RPMs, native PipeWire/WirePlumber, and non-default Android companion APIs, without cloud relays, `ofono`, default-SMS/default-dialer hijacking, or runtime ADB.

Plan 1 (**SMS + Contacts**) and Plan 2 (**Phone Calls + Bluetooth HFP**) are intentionally decoupled so Plan 1 can ship and be verified independently over the existing Wi-Fi mTLS control channel while Fedora 45's native WirePlumber `hfp_hf` Hands-Free role is validated against the Xiaomi 12 in a focused host spike.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals

1. **Plan 1 — SMS + Contacts (`Messages` tab, Wi-Fi mTLS only):**
   - Browse recent SMS threads and paginated message history (`Telephony.Sms`) in a master-detail view.
   - Surface **read-only MMS placeholders** (`"[MMS attachment — view on phone]"`) via a metadata-only `Telephony.Mms` query so conversations with picture/group messages never display confusing gaps.
   - Resolve phone numbers to display names and search contacts (`ContactsContract`) to start new conversations or filter threads.
   - Receive live incoming SMS updates (`ContentObserver` + `SMS_RECEIVED` broadcast) and emit a native GNOME `GNotification` with a focus default action and `"Reply"` action button that raises `MainWindow` directly on that thread's composer (matching Phase 1's `GnomeNotificationBridge` pattern; stock `Gio.Notification` has no inline text-entry widget).
   - Selectively deduplicate incoming SMS popups against Android's default SMS-app notification so the user is never double-notified on SMS while **preserving RCS and rich MMS notifications** from Google/Xiaomi Messages.
   - Send SMS via `SmsManager` (including multipart handling) with explicit client `request_id` correlation and non-blocking `SENT` (immediate) / `DELIVERED` (optional follow-up) status callbacks. Desktop displays an optimistic outgoing bubble keyed by `request_id` and reconciles it against `Telephony.Sms` refreshes.
   - Surface **group MMS threads** as read-only (`is_group = true`, composer disabled with `"Group MMS is read-only — reply on phone"`) so replying never silently forks a 1:1 SMS.
   - **Adaptive dual-SIM support (`SubscriptionManager`):** carry an optional `subscription_id` (`-1` = default SIM) on the wire; automatically hide the SIM selector on single-SIM setups and display a compact SIM selector when 2 active SIMs are present.
   - Track Desktop unread badges locally (since Android forbids non-default SMS apps from toggling system `read` flags).

2. **Pre-Plan-2 Gate — Host BlueZ / PipeWire / WirePlumber `hfp_hf` Spike:**
   - Validate Fedora 45's native WirePlumber `hfp_hf` Hands-Free role with the Xiaomi 12 before writing Plan 2 implementation code (see §5).

3. **Plan 2 — Phone Calls + Bluetooth HFP (`Calls` tab, Hybrid Wi-Fi Control + BT Audio):**
   - **Control plane (Wi-Fi mTLS, `"calls"` capability):** Live call state (`TelephonyCallback.CallStateListener`), Recent Calls log (`CallLog.Calls`), Contacts search + Dialpad, `TelecomManager` (`placeCall`, `acceptRingingCall`, `endCall`), and mic mute (`AudioManager.isMicrophoneMute`).
   - Incoming call native GNOME `GNotification` with **Answer / Decline** actions and an in-app active/incoming call banner (**Answer / Decline / Hang Up / Mute / BT Audio status**).
   - **Audio plane (Bluetooth HFP Hands-Free on Fedora 45):** Native PipeWire + WirePlumber `hfp_hf` audio routing through the laptop mic and speakers when connected over Bluetooth, with graceful `"Audio on phone"` fallback whenever Bluetooth is disconnected.

### Non-Goals
- **Replacing Android default apps:** Will not request `ROLE_SMS` (default SMS app) or `ROLE_DIALER` (default Phone app).
- **Mutating Android system SMS / call history:** No marking system SMS read, deleting threads, or deleting call log entries.
- **Full MMS media download/send:** Excluded in Phase 3 (metadata-only read-only placeholders).
- **RCS messaging:** Excluded (no public third-party Android API).
- **Call recording & voice audio over Wi-Fi:** Excluded (blocked on non-rooted Android 15/16).
- **`ofono`, cloud relays, cross-platform desktop/iOS, Google Play distribution, Instant Hotspot:** Excluded / inherited non-goals.

### Anti-Goals (Failure Conditions)
- **Hijacking Google/Xiaomi Messages or Phone app:** Normal mobile SMS/RCS, spam filtering, and calling UX must remain untouched on the Xiaomi 12.
- **Double-notifying on incoming SMS:** Showing both a PhoneLink SMS `GNotification` and a forwarded notification from Android's default SMS app for the same incoming message is a failure condition.
- **Silently dropping or wedging sent SMS:** Pending sends must always resolve cleanly via `sms_send_result` (`sent`, `delivered`, or explicit error) — never hang indefinitely or silently fail on HyperOS SMS permission denial.
- **Breaking `control`, `media`, or `transfer` channels:** SQLite/ContentProvider queries, D-Bus calls, or Bluetooth state changes must never stall notifications, heartbeats, screen mirroring, file transfers, or photos.
- **Coupling SMS to Bluetooth or breaking call control without Bluetooth:** Plan 1 has zero Bluetooth dependency, and Plan 2 call history/control must stay functional (`"Audio on phone"`) when Bluetooth is off.
- **External dependency drift:** Zero `pip`/virtualenv, zero `ofono`, zero Pillow, zero `wl-clipboard`, zero BouncyCastle, zero Chromium/WebKit, zero runtime ADB.

---

## 3. Platform Constraints

### Fedora Workstation 45 (GNOME / Wayland / PipeWire)
- **Pure system RPMs only:** `python3-gobject` (GTK4 / Libadwaita / `Gio.DBus`), `python3-cryptography`, `python3-qrcode`, `python3-pytest`, `python3-pytest-asyncio`, `desktop-file-utils`, `avahi-tools`, `gstreamer1-plugin-gtk4`, `gstreamer1-plugin-openh264`, plus stock Fedora PipeWire + WirePlumber (no `ofono`, no `pip`).
- **Bluetooth HFP audio:** Configured via a small WirePlumber user drop-in (`~/.config/wireplumber/wireplumber.conf.d/51-phonelink-hfp.conf`) enabling native `hfp_hf` role. Desktop inspects Bluetooth connection/profile status asynchronously over `Gio.DBus` (`org.bluez.Device1`) without blocking the GTK4 main loop.
- **UI constraints:** Adding `Messages` (Plan 1) and `Calls` (Plan 2) brings `MainWindow`'s `Adw.ViewStack` to 5 then 6 tabs (`Screen | Photos | Messages | Calls | Files | Device`). Keep `use_markup=False` on all dynamic contact names, phone numbers, snippets, and SMS bodies, `GLib.idle_add` wrappers returning `False`, lazy `__getattr__` exports in `desktop/phonelink/ui/__init__.py`, and existing lifecycle (`application_id = "dev.phonelink.Desktop"`, `DBusActivatable=true`, `set_hide_on_close(True)`, `self.hold()`, `Ctrl+Q` to quit).

### Xiaomi 12 (HyperOS 3 / Android 15–16)
- **Sideloaded Restricted Settings & MIUI SMS permissions:** Sideloaded APKs require **"Allow restricted settings"** once in App Info before granting sensitive permissions (`READ_SMS`, `RECEIVE_SMS`, `SEND_SMS`, `READ_CONTACTS`, `READ_PHONE_STATE`, `READ_CALL_LOG`, `ANSWER_PHONE_CALLS`, `CALL_PHONE`). Additionally, HyperOS 3 gates `SEND_SMS` behind Xiaomi's per-app **"Send SMS" / "Service SMS"** toggle in MIUI Other Permissions; onboarding must surface clear guidance and actionable shortcuts.
- **Non-default SMS app boundary:** Android permits reading `Telephony.Sms` / `Telephony.Mms`, receiving `SMS_RECEIVED`, and sending via `SmsManager`, while reserving writes to the system `read` flag and deletions exclusively for the default SMS app.
- **Incoming caller ID & call state limits on non-default apps:** Android requires **both** `READ_PHONE_STATE` and `READ_CALL_LOG` to expose `EXTRA_INCOMING_NUMBER` on incoming calls. `TelephonyCallback.CallStateListener` only reports `IDLE`, `RINGING`, and `OFFHOOK` (it does not distinguish dialing vs. active or expose phone-initiated outgoing numbers on Android 12+); Plan 2 maps `OFFHOOK` → `"active"` (`"dialing"` only as an optional transient Desktop-initiated state before `OFFHOOK`) and displays `"Ongoing Call"` when Android hides the number.
- **Call notification deduplication:** While `"calls"` sync is active and permitted during ringing/active calls, Android suppresses forwarded dialer notifications tagged `Notification.CATEGORY_CALL` while preserving missed-call notifications (`CATEGORY_MISSED_CALL` / non-`CATEGORY_CALL`).
- **DTMF limitation for non-default dialers:** Non-default Android apps cannot inject cellular DTMF tones via `TelecomManager`. WirePlumber's native `hfp_hf` backend handles SCO audio and basic call state, but may not expose `AT+VTS` over D-Bus; the Pre-Plan-2 spike verifies whether in-call DTMF is available. If unavailable, the active-call card omits/disables DTMF send and keeps the keypad strictly for dialing.
- **Background service rule:** Reuse the existing `connectedDevice` foreground service (`ConnectionForegroundService`); never introduce `dataSync`. Dynamic `BroadcastReceiver`s register with `ContextCompat.RECEIVER_NOT_EXPORTED` where appropriate (system broadcasts like `SMS_RECEIVED` follow Android 14/15 rules).

---

## 4. Approaches Considered

### Plan 1 — SMS + Contacts
1. **Approach A (Selected by user) — Companion Wi-Fi mTLS Sync:** Extends `docs/protocol.md` (§3g) on the existing encrypted control channel (`"sms"` capability). Android reads `Telephony.Sms` + metadata-only `Telephony.Mms` + `ContactsContract`, observes live updates via `ContentObserver` + `SMS_RECEIVED`, and sends via `SmsManager` (`SENT`/`DELIVERED` callbacks). Keeps Google/Xiaomi Messages intact as the phone's default SMS app; Desktop tracks unread state locally and deduplicates SMS notifications.
2. **Approach B — Android Default SMS App (`ROLE_SMS`):** Unlocks modifying system `read` flags and deleting threads, but forces PhoneLink to replace Google/Xiaomi Messages (losing RCS, spam filtering, and normal mobile messaging UX). **Rejected.**

### Plan 2 — Phone Calls + Bluetooth HFP
1. **Approach A (Selected by user) — Hybrid Wi-Fi Call Control + Native PipeWire/WirePlumber `hfp_hf` Audio:** Uses the encrypted Wi-Fi control channel (`"calls"` capability) for Caller ID, Recent Calls, Contacts dialer, incoming `GNotification`, and `TelecomManager` / `AudioManager` controls, paired with Fedora 45's native PipeWire/WirePlumber `hfp_hf` role for laptop mic/speaker audio (falling back to `"Audio on phone"` when BT is disconnected). Gated behind a short host spike.
2. **Approach B — Pure Bluetooth HFP via `ofono`:** Requires installing and configuring `ofono` (which conflicts with WirePlumber's native HFP backend on Fedora 45) and loses call history/control whenever Bluetooth disconnects. **Rejected.**
3. **Approach C — Voice audio over Wi-Fi:** Blocked on non-rooted Android 15/16 (`CAPTURE_AUDIO_OUTPUT` is system-privileged only). **Ruled out.**

### Designer & Approved Technical Calls
- **Adaptive SIM handling:** Include `subscription_id` (`-1` = default SIM) on the wire and a `sims` list in `sms_threads_response`; hide the SIM selector completely when only 1 active SIM is present, and automatically show a compact dropdown when 2 active SIMs are present. *(Keeps UX minimal on single-SIM devices while supporting dual-SIM without protocol changes.)*
- **Local Desktop unread tracking:** Because non-default apps cannot mark system SMS read, Fedora maintains local unread state per `thread_id` (initialized from Android's `unread_hint`, cleared locally when the user opens the thread in `MessagesView`).
- **Selective SMS notification deduplication (approved):** Do **not** blanket-suppress `Telephony.Sms.getDefaultSmsPackage(context)` (which would silently black out RCS and rich MMS notifications from Google/Xiaomi Messages). Instead, record incoming `SMS_RECEIVED` entries (normalized sender digits + body in a `~10s` window) and suppress only default-SMS-app notifications matching a recent SMS.
- **Call notification deduplication preserving missed calls (approved):** Suppress forwarded dialer notifications tagged `Notification.CATEGORY_CALL` while `"calls"` is active and permitted, leaving missed-call notifications forwarded normally.
- **Read-only group MMS threads (approved):** Include `is_group: bool` on thread items (comma-joined participant names in `display_name`) and disable the reply composer with `"Group MMS is read-only — reply on phone"`.
- **Optimistic Desktop sent-SMS & non-blocking delivery reports (approved):** `sms_send_result` emits `"sent"` immediately on Android's `SENT` callback (`msg_id=""`, best-effort `thread_id`) and optionally emits a second `"delivered"` event if the carrier reports delivery (never blocking). Desktop tracks an optimistic outgoing bubble keyed by `request_id` and reconciles it against `Telephony.Sms` refreshes (keeping it in-session if an OEM omits it from `Telephony.Sms`).
- **Honest call state mapping (approved):** Map `OFFHOOK` → `"active"` (`"dialing"` only as an optional transient Desktop-initiated state) and show `"Ongoing Call"` when Android hides the number.
- **GNOME `GNotification` SMS Reply button (approved):** Uses stock `Gio.Notification` (default focus action + `"Reply"` button raising `MainWindow` directly on that thread's composer, matching Phase 1's `GnomeNotificationBridge`).

---

## 5. Architecture & Modular Plan Breakdown

### Shared Wire Protocol Progression (`docs/protocol.md` + `shared/test-vectors/`)

| Plan | `docs/protocol.md` Sections | Added Capability | New Control Messages | `control_frames.json` Vectors |
|---|---|---|---|---|
| Plan 1 | §3g, §7, §8 | `"sms"` | `sms_threads_request`, `sms_threads_response`, `sms_messages_request`, `sms_messages_response`, `sms_send_request`, `sms_send_result`, `contacts_search_request`, `contacts_search_response`, `sms_changed` | `40` → `~49` |
| Plan 2 | §3h, §7, §8 | `"calls"` | `call_state`, `call_action`, `call_action_result`, `call_log_request`, `call_log_response`, `calls_changed` | `~49` → `~56` |

*(No new binary transfer channel is introduced in Phase 3; MMS is read-only placeholder and call audio rides over Bluetooth HFP SCO.)*

#### Plan 1 Control Messages (`docs/protocol.md` §3g, `"sms"`)
- `sms_threads_request`: `limit`, `cursor` (keyset `"<timestamp_ms>:<thread_id>"` or `""`).
- `sms_threads_response`: `permission_granted`, `sims` (`[{sub_id, display_name, slot_index, is_default}]`), `threads` (`[{thread_id, address, display_name, snippet, timestamp_ms, is_mms, is_group, unread_hint, sub_id}]`), `next_cursor`, `has_more`.
- `sms_messages_request`: `thread_id`, `limit`, `cursor` (keyset `"<timestamp_ms>:<msg_id>"` or `""`).
- `sms_messages_response`: `permission_granted`, `thread_id`, `messages` (`[{msg_id, thread_id, direction, body, timestamp_ms, is_mms, status, sub_id}]`), `next_cursor`, `has_more`.
  - `direction`: `"incoming" | "outgoing"`.
  - `status`: `"received" | "sending" | "sent" | "delivered" | "failed"`.
  - For MMS items: `is_mms = true`, `body = "[MMS attachment — view on phone]"`.
- `sms_send_request`: `request_id`, `address`, `body`, `sub_id` (`-1` = default SIM).
- `sms_send_result`: `request_id`, `status` (`"sent" | "delivered" | "failed"`), `error` (`"" | "permission_denied" | "invalid_address" | "no_service" | "radio_off" | "send_error"`), `msg_id`, `thread_id`.
- `contacts_search_request`: `query`, `limit`.
- `contacts_search_response`: `permission_granted`, `contacts` (`[{contact_id, display_name, phone_number, phone_label}]`).
- `sms_changed`: `reason` (`"sms_received" | "sms_store_changed" | "permission_changed"`), `thread_id`, `sender`, `display_name`, `body_preview` (latter three populated on `reason="sms_received"` so Desktop can raise the GNOME `GNotification` immediately without an extra round-trip).

#### Plan 2 Control Messages (`docs/protocol.md` §3h, `"calls"`)
- `call_state`: `state` (`"idle" | "ringing" | "dialing" | "active"`), `call_id`, `number`, `display_name`, `direction` (`"" | "incoming" | "outgoing"`), `started_at_ms`, `muted`, `bt_hfp_active`.
- `call_action`: `action` (`"answer" | "decline" | "hangup" | "mute" | "unmute" | "dial" | "dtmf"`), `number`, `digit`, `sub_id`.
- `call_action_result`: `action`, `accepted`, `reason` (`"ok" | "permission_denied" | "no_active_call" | "unsupported" | "error"`).
- `call_log_request`: `limit`, `cursor`.
- `call_log_response`: `permission_granted`, `entries` (`[{entry_id, number, display_name, call_type, timestamp_ms, duration_sec, sub_id}]`), `next_cursor`, `has_more`.
- `calls_changed`: `reason` (`"call_log_changed" | "permission_changed"`).

### Pre-Plan-2 Host BlueZ / PipeWire / WirePlumber `hfp_hf` Spike (Gate for Plan 2 Plan)
Before writing the Plan 2 implementation plan, run a brief throwaway verification on **Fedora Workstation 45 + Xiaomi 12 HyperOS 3**:
1. Add user drop-in `~/.config/wireplumber/wireplumber.conf.d/51-phonelink-hfp.conf` enabling WirePlumber's native `hfp_hf` role (verify exact WirePlumber 0.5+ syntax on Fedora 45) and restart `wireplumber` / `pipewire`.
2. Pair Xiaomi 12 to Fedora 45 over Bluetooth and inspect `wpctl status` / `pactl list cards` to confirm the `hfp_hf` profile activates and SCO input/output nodes appear during a live call.
3. Verify bidirectional laptop mic/speaker call audio and clean return to normal audio after hang-up.
4. Check BlueZ D-Bus properties exposed via `Gio.DBus` (`org.bluez.Device1.Connected`, `UUIDs` containing HFP AG `0000111f-...`).
5. Confirm whether WirePlumber / BlueZ exposes in-call DTMF (`AT+VTS`) over D-Bus; record result to decide whether Plan 2 enables in-call DTMF or keeps the keypad dial-only.

**Go/No-Go Fallback (Approved — Option 1):** If native WirePlumber `hfp_hf` fails to deliver reliable bidirectional SCO audio between Fedora 45 and Xiaomi 12, Plan 2 still ships as **Wi-Fi call control + Recent Calls + Dialer (`"Audio on phone"`)** with Bluetooth audio deferred — preserving the no-`ofono` non-goal.

### UI Additions (Both Platforms)

**Fedora 45 `MainWindow` (`Adw.ViewStack`):**
- Plan 1 adds **`Messages`** (`mail-unread-symbolic` / `chat-message-new-symbolic`): `Screen | Photos | Messages | Files | Device`
  - Master-detail layout (`MessagesView`): left pane with **New Message**, contact search bar, and thread list (local unread dot, timestamp, plain-text snippet, MMS badge); right pane with message bubbles, `SENT`/`DELIVERED`/error indicators, composer, adaptive SIM selector (hidden when `len(sims) <= 1`), and **Send**.
  - Permission-denied `Adw.StatusPage` when `permission_granted == false`.
  - Native GNOME `GNotification` for incoming SMS with quick-reply / open-thread actions.
- Plan 2 adds **`Calls`** (`call-start-symbolic`): `Screen | Photos | Messages | Calls | Files | Device`
  - Active/incoming call banner with contact name/number, duration timer, **BT Audio Connected / Audio on phone** pill, **Answer / Decline / Hang Up / Mute** controls.
  - Recent Calls list + Contacts search + Dialpad (DTMF enabled only if spike confirms support).
  - Native GNOME `GNotification` for incoming calls with **Answer / Decline** actions.

**Android Companion App (Xiaomi 12 / HyperOS 3):**
- `OnboardingScreen`:
  - Plan 1 adds live **SMS Access** (`READ_SMS` + `RECEIVE_SMS` + `SEND_SMS`), **Contacts Access** (`READ_CONTACTS`), and HyperOS 3 **"Send SMS / Service SMS"** checklist hint.
  - Plan 2 adds live **Phone & Call Log Access** (`READ_PHONE_STATE`, `READ_CALL_LOG`, `CALL_PHONE`, `ANSWER_PHONE_CALLS`).
- `ConnectionForegroundService`:
  - Reuses the existing `connectedDevice` FGS to host `SmsRepository` (Plan 1) and `CallRepository` / `CallController` (Plan 2).
  - Plan 1 integrates selective `SmsNotificationDeduper` into `PhoneLinkNotificationListener` so only default-SMS-package notifications matching a recent `SMS_RECEIVED` event are suppressed (preserving RCS and rich MMS notifications).
  - Plan 2 suppresses `Notification.CATEGORY_CALL` dialer notifications during ringing/active calls while preserving missed-call notifications.
- `MainActivity`:
  - Adds runtime permission launchers and `onResume()` transition checks (reusing the Phase 2 Plan 3 pattern so permission upgrades in Android System Settings automatically emit `sms_changed("permission_changed")` / `calls_changed("permission_changed")`).

### Plan Files
- [2026-12-25-phase3-plan1-sms-contacts.md](file:///home/helel/Projects/PhoneLink/docs/superpowers/plans/2026-12-25-phase3-plan1-sms-contacts.md) — Plan 1: SMS Messages & Contacts *(ready for execution)*
- Plan 2 (Phone Calls + Bluetooth HFP) — to be written after the Pre-Plan-2 Host `hfp_hf` Spike.

### Execution & Verification Plan
Execute sequentially matching Phases 1–2 (dedicated branches, **Helium** implementer/reviewer workers, per-task review + final cross-platform review, TDD):
1. **Desktop tests:** `cd desktop && python3 -m pytest -v` (stubbing `app_mod.Adw` `do_startup`/`do_shutdown` and `app.hold` in any `PhoneLinkApp.do_startup()` unit tests to avoid host GTK4 segfaults).
2. **Android tests & host APK build:** `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug`
3. **Desktop file validation:** `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop`
4. **Live hardware verification:** Fedora Workstation 45 + Xiaomi 12 HyperOS 3 (`adb install -r` from host build, zero crashes in `adb logcat -b crash -d`), updating `PROGRESS.md` after each plan.

---

## 6. What's Left to the Builder
- Exact pagination page sizes (e.g., 30 threads / 50 messages per page) and `ContentObserver` debounce intervals (e.g., 400–750 ms).
- Multipart SMS splitting (`SmsManager.divideMessage` + `sendMultipartTextMessage`) and exact `SENT`/`DELIVERED` aggregation across parts.
- Phone number normalization / matching rules (e.g., E.164 / trailing-digit fallback when resolving `ContactsContract.PhoneLookup`).
- `Adw.ViewSwitcher` responsive policy/labels for 5–6 tabs at `980px` default width (compact switcher bar / narrow mode if needed).
- Exact PipeWire/WirePlumber 0.5+ config keys and optional user setup helper script for `51-phonelink-hfp.conf` (informed by the Pre-Plan-2 spike).
- Exact `sms_changed` reason enum naming finalized in `docs/protocol.md` §3g during Plan 1 Task 1.
