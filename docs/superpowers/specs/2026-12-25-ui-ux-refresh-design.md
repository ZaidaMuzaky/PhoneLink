# PhoneLink UI/UX Refresh & Unified Branding — Design Document

**Date:** 2026-12-25  
**Status:** Approved (2026-12-26)  
**Scope Size:** Full Cross-Platform UI/UX Polish (UI-only refresh — **zero wire protocol, networking, TLS, or Android service backend changes**)  
**Parent Specs:** `docs/superpowers/specs/2026-12-01-phonelink-design.md`, `docs/superpowers/specs/2026-12-22-phase2-design.md`, `docs/superpowers/specs/2026-12-25-phase3-design.md`

---

## 1. Intent & Why

Phases 1–3 delivered full Phone Link feature parity (pairing, notifications/reply/filter, device status/quick toggles/media, screen mirroring + remote control, file transfer, shared clipboard, photos, SMS + dual-SIM + contacts, and phone calls + native PipeWire HFP) — all merged on `main` (`c85ef0b`). Before tagging `v1.0.0`, three usability and branding gaps remain:

1. **Fedora Desktop:** The top header bar crowds 14 controls into one row (device badge, battery, Wi-Fi, 6 tabs, a misplaced `☰` menu caused by GTK4 `pack_end()` right-to-left stacking, Clipboard, Ringer, DND, and close), making it visually noisy and tiring to scan.
2. **Android Companion:** First launch drops users into a 13-card scrolling wall of technical permissions repeating *"Allow Restricted Settings"* 5 times before they can even scan a QR code, hardcodes `"Xiaomi 12"` / `"HyperOS 3"` wording even though the app uses standard Android 12–16 APIs, and renders a plain stacked-button dashboard.
3. **App Branding:** Desktop currently uses generic `Icon=phone` and Android declares no `android:icon` at all.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **Unified App Logo ("Synced Link — Ocean"):** Standardize one pure-vector brand mark across both platforms — the **Synced Link** silhouette (crisp laptop display + overlapping smartphone bridged by a diagonal sync arc) on the **Ocean Cyan** gradient (`#0C4A6E` → `#0284C7` → `#22D3EE`) — shipped as a Fedora hicolor SVG (`dev.phonelink.Desktop.svg`) and Android Adaptive Icon XML (`ic_launcher`, `ic_launcher_round`, `ic_launcher_monochrome` for Android 13+ themed icons).
2. **Fedora Desktop — Minimizable Unified Sidebar (`0` Top Tabs):** Replace the crowded 14-item top header bar with a clean Libadwaita sidebar (`255px` expanded ↔ `64px` always-open icon rail) containing the compact Device Card + Quick Controls (`DND`, `Ringer`, `Send Clipboard`), navigation rows (`Notifications` with live active-count badge, `Screen`, `Photos`, `Messages`, `Calls`, `Files`, and bottom `Device & Settings`), and an ultra-clean main header (`0` top tabs — only active page title + far-right `☰` menu when minimized + `✕`). Minimizing never hides navigation — it stays open as a `64px` icon rail with a 1-click Quick Controls `Gtk.Popover` on the battery/status pill.
3. **Android Companion — Material 3 Expressive Bento (Connect-First, Universal Android):** Rebuild the Android UI in pure Jetpack Compose (`compose-bom:2024.10.01`, zero new Gradle dependencies) with:
   - **Connect-First Unpaired Screen (~10s to connect):** Clean branded Welcome with the unified logo, `"Connect your Android phone to your desktop over private local Wi-Fi"`, primary **Scan QR Code** (triggers `POST_NOTIFICATIONS` on Android 13+ if needed, then opens QR scanner) and secondary **Enter 6-Digit Code**. Zero 13-card permission wall blocking pairing!
   - **M3 Expressive Bento Paired Home:** Ocean-cyan palette harmonized with the logo (supporting both dark & light themes), `28dp` Hero Connection Bento Card (3-state blueprint: `Connected` w/ live status dot, `Connecting…`, `Disconnected` w/ 1-tap inline `Reconnect`, collapsible IP/fingerprint details), single auto-hiding sideloaded `"Allow restricted settings"` tip banner, wide **Notifications & Media** bento card (Notification Access + compact DND pill), **2×2 shape-morphing bento tiles** (`Screen`, `Photos`, `SMS`, `Calls`, `26dp` rounded off → `20dp` ocean-bordered on), **Recent Transfers** (when non-empty), **Notification Filter** row, **Background & Battery** card, safe **Unpair Desktop** inside top `⋮` overflow menu (with existing confirmation `AlertDialog`), and a **thumb-first floating bottom action dock** (`Send Files` + `Clipboard`).
   - **Universal Android Copy + Auto-Detected Xiaomi/HyperOS Tips:** Remove hardcoded `"Xiaomi 12"` / `"HyperOS 3"` from generic copy on both Android and Desktop (`messages_view.py`, `calls_view.py`, `OnboardingScreen.kt`, `MainActivity.kt`). Detect Xiaomi/Redmi/POCO via `PermissionChecker.isXiaomiDevice()` (`Build.MANUFACTURER` / `Build.BRAND`) so extra MIUI tips (`Background Autostart`, `Background Pop-up Windows`) appear automatically only on Xiaomi devices, and persist manual checkmarks in `SharedPreferences` (fixing the `rememberSaveable` reset bug).

### Non-Goals
- Zero wire protocol changes (`docs/protocol.md` and `shared/test-vectors/*.json` stay untouched).
- Zero changes to networking/TLS/media/transfer/SMS/Calls/HFP backend logic (`ControlServer`, `BluetoothHfpMonitor`, `PhoneStateStore`, `ConnectionForegroundService`, `CallController`, `SmsRepository`, `PhotoRepository`, `TransferManager`).
- Zero new external dependencies (`compose-bom:2024.10.01` stays offline-compatible; Fedora uses pure system RPMs `python3-gobject` GTK4/Libadwaita/`Gtk.CssProvider`, zero `pip`, zero Pillow).
- Zero new Android permissions or default-app roles (`ROLE_SMS` / `ROLE_DIALER` remain excluded).

### Anti-Goals (Failure Conditions)
- Breaking existing `MainWindow` / `PhoneLinkApp` callbacks, keyboard shortcuts (`Ctrl+Q`, `Ctrl+Shift+V`), `set_hide_on_close(True)`, `use_markup=False`, `GLib.idle_add` returning `False`, or `Adw.Application.do_startup()` host test safety.
- Hiding the sidebar completely on minimize (user explicitly requires an **always-open `64px` icon rail** when minimized).
- Re-introducing Xiaomi-only wording on non-Xiaomi Android phones or losing Xiaomi HyperOS 3 deep links on Xiaomi devices.

---

## 3. Approaches Considered

### Unified App Logo
- Evaluated 6 pure-SVG concepts: `Infinity Bridge`, `Synced Link`, `Glass Duo`, `Orbit Sync`, `Signal Fold`, `Twin Portals`.
- **Selected by user:** **Synced Link (#2) silhouette** (crisp laptop display + overlapping phone bridged by a diagonal sync arc) on **Glass Duo (#3) Ocean Cyan gradient** (`#0C4A6E` → `#0284C7` → `#22D3EE`, with `#0C4A6E` fill inside the overlapping phone so it harmonizes seamlessly with the gradient).

### Fedora Desktop Shell
1. **Option A — Clean Top Bar w/ 6 Tabs:** Moved status/toggles to left sidebar, kept 6 tabs on top. *(Rejected by user — still too many buttons on top.)*
2. **Slim Left Icon Rail + Collapsible Notifications Column:** `0` top tabs, `64px` rail + separate `275px` notifications column.
3. **Unified GNOME Sidebar (`Adw.NavigationSplitView`):** `0` top tabs, single clean `255px` sidebar where `Notifications` is a view row.
4. **Minimal 4-Tab Header:** Grouped `Photos` + `Files` under `Media`.
- **Selected by user:** **Minimizable Unified Sidebar** — combines Option 3's single clean `255px` sidebar (`0` top tabs) with Option 2's always-open `64px` icon rail on 1-click minimize (`«` / `»`).

### Android Companion UI/UX
- **Onboarding Architecture:** Evaluated Guided Multi-Step Wizard, Hybrid interstitial, and **Connect-First + Progressive Feature Hub** (research team recommended Connect-First: cuts first-time connect from a 13-card wall / ~2 min down to ~10 seconds and collapses 5 repeated Restricted Settings warnings into 1 auto-hiding banner).
- **Visual Styles:** Evaluated 4 distinct Jetpack Compose styles: (1) **Material 3 Expressive Bento**, (2) Aurora Glass, (3) Monochrome Studio, (4) Soft One UI Calm.
- **Selected by user:** **Connect-First + Style 1: Material 3 Expressive Bento**, with universal Android copy and auto-detected Xiaomi/HyperOS tips.

---

## 4. Detailed Architecture & Component Contracts

### 4.1 Unified Branding Assets
- **Desktop SVG:** `desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg`
  - Pure SVG, `viewBox="0 0 100 100"`, rounded rect `rx="22"`, linear gradient `#0C4A6E` (0%) → `#0284C7` (55%) → `#22D3EE` (100%), white laptop frame (`stroke="#FFFFFF"`), diagonal sync arc (`stroke="#BAE6FD"` / `#7DD3FC`), overlapping phone (`fill="#0C4A6E"`, `stroke="#FFFFFF"`).
- **Desktop Entry & Installer:**
  - `desktop/data/dev.phonelink.Desktop.desktop`: `Icon=dev.phonelink.Desktop`.
  - `scripts/setup-fedora.sh`: installs `dev.phonelink.Desktop.svg` to `~/.local/share/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg` (and runs `gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor"` if available).
  - `desktop/phonelink/app.py` / `MainWindow`: adds `desktop/data/icons` to `Gtk.IconTheme.get_for_display(display)` search paths when running from repo checkout, and renders the logo in the expanded sidebar header, minimized rail header, and `PairingWindow`.
- **Android Adaptive Icons:**
  - `android/app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml` & `ic_launcher_round.xml` (referencing `@drawable/ic_launcher_background`, `@drawable/ic_launcher_foreground`, `@drawable/ic_launcher_monochrome`).
  - `res/drawable/ic_launcher_background.xml`: VectorDrawable linear gradient `#0C4A6E` → `#0284C7` → `#22D3EE` (`108dp × 108dp`).
  - `res/drawable/ic_launcher_foreground.xml`: Synced Link foreground scaled strictly inside the `66dp × 66dp` Adaptive Icon safe zone so circular/squircle OEM masks never clip it.
  - `res/drawable/ic_launcher_monochrome.xml`: Single-color vector for Android 13+ themed launcher icons.
  - `AndroidManifest.xml`: declares `android:icon="@mipmap/ic_launcher"` and `android:roundIcon="@mipmap/ic_launcher_round"`.
  - Compose `PhoneLinkLogo(size: Dp, modifier: Modifier = Modifier)` (`ui/components/PhoneLinkLogo.kt`) drawn with `Canvas` matching the exact vector geometry for crisp Welcome & Home headers.

### 4.2 Fedora Desktop (`desktop/phonelink/ui/`)
- **New `desktop/phonelink/ui/theme.py`:**
  - Lazy-imports `gi` (`Gtk`, `Gdk`) inside `install_theme()` (zero top-level `gi` import).
  - Loads a compact, idempotent `Gtk.CssProvider` onto `Gdk.Display.get_default()` using native Libadwaita named colors (`@accent_bg_color`, `@card_bg_color`, `@window_fg_color`, `@window_bg_color`, `@headerbar_bg_color`) so GNOME light/dark and user accent colors work automatically.
  - Defines `.phonelink-sidebar`, `.phonelink-nav-row`, `.phonelink-rail-btn`, `.phonelink-device-card`, `.phonelink-badge`, `.phonelink-quick-controls`.
- **Refactored `MainWindow` (`desktop/phonelink/ui/main_window.py`):**
  - **Root split layout:** Horizontal `Gtk.Box` containing:
    1. `_sidebar_stack` (`Gtk.Stack`, transition `CROSSFADE` or `NONE` for crisp layout) switching between:
       - `"expanded"` (`255px` fixed/min width):
         - Sidebar header (`48px`): `PhoneLinkLogo` (`22px`) + `"PhoneLink"` label + `☰` `Gtk.MenuButton` (bound to `Gio.Menu`) + Collapse button (`«`, `sidebar-show-symbolic` or `go-previous-symbolic`, tooltip `"Minimize sidebar"`).
         - Compact Device Card (`_conn_icon`, `_device_badge_label`, `_wifi_icon`, `_battery_icon`, `_battery_label`, horizontal separator, `_dnd_button`, `_ringer_button`, `_send_clipboard_button`).
         - Navigation rows (`Gtk.ListBox` with `navigation-sidebar` CSS class): `Notifications` (with live count pill `_notif_count_badge`), `Screen`, `Photos`, `Messages`, `Calls`, `Files`, and bottom separator + `Device & Settings`.
       - `"rail"` (`64px` fixed width — **always visible when minimized**):
         - Rail header (`48px`): `PhoneLinkLogo` (`26px`).
         - Expand button (`»`, tooltip `"Expand sidebar"`).
         - Compact status + battery button (`_rail_status_button`, showing green/offline dot + battery `%`) opening a `Gtk.Popover` with synced DND, Ringer, and Send Clipboard controls.
         - Vertical `44×44` icon buttons (`_rail_nav_buttons`) with tooltips, active pill highlight, and live count badge on `Notifications`. Bottom separator + `Device & Settings` icon button.
    2. Right main pane (`Adw.ToolbarView`):
       - **Ultra-clean `Adw.HeaderBar` (`0` top tabs!):** Active page title (`_page_title_label`) on start; on end, `☰` menu button **only visible when sidebar is minimized** (via `set_visible`, packed FIRST so it sits cleanly next to window controls — fixing the GTK4 `pack_end()` right-to-left bug!) + standard close button.
       - Global active/incoming call banner directly below header bar whenever `call_state.state != "idle"` and connected.
       - `_view_stack` (`Adw.ViewStack`) holding **7 named pages**: `["notifications", "screen", "photos", "messages", "calls", "files", "device"]`.
  - **Notifications page (`"notifications"`):** Hosts `NowPlayingBar` (above list when active) + `NotificationList` wrapped in `Adw.Clamp(maximum_size=760)` inside a `Gtk.ScrolledWindow`, giving Notifications a calm full-height feed while freeing maximum width for `Messages`, `Calls`, `Screen`, `Photos`, and `Files`.
  - **Sidebar state API:** `sidebar_minimized` property (`bool`), `set_sidebar_minimized(minimized: bool) -> None`, `toggle_sidebar() -> None`. Note: defaults to `False` (expanded `255px`).
  - **Backward Compatibility Contracts:**
    - Keep ALL existing `MainWindow.__init__` keyword args, public setters (`set_connection_status`, `set_device_status`, `set_lock_state`, `set_notifications`, `set_media_metadata`, `set_photos`, `set_sms_threads`, `set_sms_messages`, `set_contacts`, `set_call_state`, `set_bt_hfp_status`, `set_call_log`, `set_calls_sims`, `set_calls_contacts`, `set_transfers`, `set_clipboard_state`, `show_toast`, etc.), and `visible_tab_name` property unchanged.
    - Keep existing tested widget attributes (`_conn_icon`, `_device_badge_label`, `_battery_icon`, `_battery_label`, `_wifi_icon`, `_dnd_button`, `_ringer_button`, `_send_clipboard_button`, `_summary_wifi_row`, `_summary_lock_row`, `_summary_sound_row`, `_summary_bt_audio_row`, `_view_stack`, etc.) intact.
    - `focus_notification` and `focus_notification_reply` actions in `PhoneLinkApp` switch `_view_stack` to `"notifications"` before presenting the window; `focus_calls_tab()` switches to `"calls"`; `select_and_focus_sms_thread()` switches to `"messages"`.
    - Update existing `desktop/tests/test_ui_widgets.py` assertions for the 7-page `_view_stack` (`["notifications", "screen", "photos", "messages", "calls", "files", "device"]`), removed header `_view_switcher`, minimizable sidebar/rail behavior, and generic permission copy.
    - Strictly preserve `use_markup=False` on all dynamic text, `unrealize` timer cleanup, `set_hide_on_close(True)`, `app.send-clipboard` (`Ctrl+Shift+V`), `app.quit` (`Ctrl+Q`), and `Adw.Application.do_startup()` host pytest stubbing rules.
- **Generic Android Copy Updates:**
  - `desktop/phonelink/ui/messages_view.py`: update permission `Adw.StatusPage` description from `"On Xiaomi HyperOS 3…"` to `"On sideloaded installs, open App info → ⋮ → Allow restricted settings, then grant SMS (and Send SMS on some phones) in the PhoneLink Android app."`
  - `desktop/phonelink/ui/calls_view.py`: update permission `Adw.StatusPage` description to generic `"On sideloaded installs, open App info → ⋮ → Allow restricted settings, then grant Phone and Call Log permissions in the PhoneLink Android app."`

### 4.3 Android Companion (`android/app/src/main/java/dev/phonelink/companion/`)
- **New `ui/theme/PhoneLinkTheme.kt`:**
  - Pure Jetpack Compose Material 3 (`compose-bom:2024.10.01`, zero new deps).
  - Ocean-cyan dark & light `ColorScheme`s matching `#3 Glass Duo / Synced Link Ocean`:
    - Dark: `background = #0C1219`, `surface = #16202B`, `surfaceVariant = #1F2D3C`, `primary = #38BDF8`, `onPrimary = #06253A`, `primaryContainer = #0B4A6E`, `onPrimaryContainer = #E0F2FE`, `outline = #2C3F52`.
    - Light: `background = #F1F7FC`, `surface = #FFFFFF`, `surfaceVariant = #E2F0FB`, `primary = #0369A1`, `onPrimary = #FFFFFF`, `primaryContainer = #0284C7`, `onPrimaryContainer = #FFFFFF`, `outline = #C5D9EB`.
  - Respects `isSystemInDarkTheme()`.
  - Semantic status color composition local (`PhoneLinkStatusColors`: `connected` / `connectedContainer`, `warning` / `warningContainer`, `danger` / `dangerContainer`).
- **New `ui/UiPreferences.kt`:**
  - Wraps `SharedPreferences` (`"phonelink_ui_prefs"`):
    - `restrictedBannerDismissed: Boolean`
    - `autostartChecked: Boolean`
    - `backgroundPopupChecked: Boolean`
  - Fixes the old `rememberSaveable` reset bug so manual checkmarks survive app restarts.
- **`ui/PermissionChecker.kt` additions (pure JVM-testable):**
  - `isXiaomiManufacturer(manufacturer: String?, brand: String?): Boolean` (case-insensitive match for `"xiaomi"`, `"redmi"`, `"poco"`).
  - `isXiaomiDevice(): Boolean` (calls `isXiaomiManufacturer(Build.MANUFACTURER, Build.BRAND)`).
  - `hasAnyRestrictedPermission(status: OnboardingStatus): Boolean` (`notificationAccess || accessibilityEnabled || smsPermissionGranted || callsPermissionGranted`).
  - Keep `OnboardingStatus.missingSteps()` **completely unchanged** so existing `PermissionCheckerTest` assertions stay green.
- **Unpaired Landing (`ui/WelcomePairScreen.kt` + refreshed `ui/PairingScreen.kt`):**
  - Replaces `OnboardingScreen` as the initial unpaired screen in `MainActivity.kt`!
  - Displays `PhoneLinkLogo(size = 76.dp)`, `"PhoneLink"`, `"Connect your Android phone to your desktop over private local Wi-Fi."`, subtle privacy pill `"Private · No cloud · No ADB"`, primary **Scan QR Code** pill button, and secondary **Enter 6-Digit Code** outlined pill button.
  - Clicking **Scan QR Code** requests `POST_NOTIFICATIONS` on Android 13+ if not yet granted, then immediately opens `PairingScreen` with `initialMode = PairingMode.QR` (does NOT block pairing behind a disabled button if the user declines, showing a subtle non-blocking note instead).
  - Clicking **Enter 6-Digit Code** opens `PairingScreen` with `initialMode = PairingMode.MANUAL` (`PairingScreen` gains an optional `initialMode` parameter defaulting to `PairingMode.QR`).
- **Paired Landing (`ui/HomeScreen.kt` — M3 Expressive Bento):**
  - Top bar: `PhoneLinkLogo(size = 26.dp)` + `"PhoneLink"` + `⋮` overflow menu (`Pair New Device`, `Unpair Desktop` with existing confirm `AlertDialog`).
    - *Designer call (`Pair New Device` while paired):* Backing out of `PairingScreen` returns safely to `AppScreen.HOME` without dropping the current connection. Only after `onPaired` succeeds does `MainActivity` sequence `ConnectionForegroundService.disconnect(context)` then `ConnectionForegroundService.start(context)` so the loop reconnects to the newly paired desktop with **zero** `ConnectionForegroundService.kt` edits.
  - **Hero Connection Bento Card (`28dp`):**
    - 3-state visual blueprint: `Connected` (ocean `#0B4A6E` / `#0284C7` container + pulsing green dot + `Disconnect`), `Connecting…` (subtle indicator), `Disconnected` (neutral surface + inline `Reconnect`).
    - Active module summary (`"X/6 active"`).
    - Expandable `"Connection details ▾"` revealing host, IP:port, and cert fingerprint (hidden by default for calm daily use).
  - **Conditional `POST_NOTIFICATIONS` Recovery Banner (`22dp`):**
    - *Designer call:* Shown iff `!status.postNotifications` (declined during Welcome or revoked later in Settings): `"Notifications are off — enable them to keep background sync reliable."` + **`Enable`** button invoking `onRequestPostNotifications` (falling back to `openNotificationSettings(context)` on denial).
  - **Single Auto-Hiding Restricted Settings Banner (`22dp`):**
    - Shown iff `!PermissionChecker.hasAnyRestrictedPermission(status) && !uiPrefs.restrictedBannerDismissed`.
    - Copy: `"Button greyed out? Sideloaded apps need App Info → ⋮ → Allow restricted settings once. Hides automatically after your first grant."` + **`Open App Info`** + dismiss `✕`.
  - **Wide Notifications & Media Bento Card (`24dp`):**
    - Primary tap opens Notification Listener settings (or shows live `On` badge); includes compact **`DND`** toggle pill inside trailing area (launching DND access settings when `dndAccess` is false).
  - **2×2 Shape-Morphing Bento Grid (`animateDpAsState`: `26dp` off ↔ `20dp` on + primary border when on):**
    1. **Screen** (`accessibilityEnabled` — opens Accessibility settings)
    2. **Photos** (`photoPermissionState` — `All` / `Selected` / `Grant`, tapping triggers `onRequestPhotoPermission`)
    3. **SMS** (`smsPermissionGranted && contactsPermissionGranted` = `On`; if SMS granted & Contacts missing shows `Contacts` sub-label so tapping launches `onRequestContactsPermission`; if SMS missing launches `onRequestSmsPermission`)
    4. **Calls** (`callsPermissionGranted` — opens `onRequestCallsPermission`, sub-label `"Dial, log & dual-SIM"`)
  - **Recent Transfers Card** (shown only when `transfers.isNotEmpty()`, reusing existing cancel/clear callbacks).
  - **Notification Filter Row (`22dp`):** Opens `NotificationFilterScreen` (styled in `PhoneLinkTheme`).
  - **Background & Battery Card (`22dp`):**
    - Always shows standard Android `"Background & Battery"` row with live `Unrestricted` / `Restricted` badge and `"Open Settings"` button (using `PermissionChecker.openMiuiBatterySettings(context)` on Xiaomi and standard battery settings elsewhere).
    - **Only when `PermissionChecker.isXiaomiDevice()` is `true`**, displays a divider and `"Xiaomi / HyperOS Tips"` with persisted checkboxes for **Background Autostart** (`openMiuiAutostart`) and **Background Pop-up Windows** (`openMiuiOtherPermissions`).
  - **Thumb-First Floating Bottom Action Dock:** Pill container anchored above `navigationBarsPadding()` with **`Send Files`** (primary cyan pill, disabled when disconnected) and **`Clipboard`** (tonal pill, launches `ClipboardSyncActivity`).
- **Keep `OnboardingScreen.kt` (optional fallback) or retire cleanly:** Check whether any tests or external callers reference `OnboardingScreen`; if none, replace its call site in `MainActivity.kt` with `WelcomePairScreen` + `HomeScreen` (keeping `PermissionChecker` & `NotificationFilterScreen` intact). Update `AppScreen` enum cleanly (`WELCOME`, `PAIRING`, `HOME`, `NOTIFICATION_FILTER`).
- **Host / Live Test Safety:** Keep all existing `ConnectionForegroundService` intents, `MainActivity.onResume()` permission sync hooks (`syncPhotoPermissionState`, `syncSmsPermissionState`, `syncCallsPermissionState`), and `PermissionCheckerTest` contracts untouched.

---

## 5. Planned Implementation Breakdown (`feat/ui-ux-refresh`)

1. **Task 1 — Unified App Logo Assets:** Desktop hicolor SVG (`dev.phonelink.Desktop.svg`), `.desktop` entry, `setup-fedora.sh` icon installation + `gtk-update-icon-cache`, Android Adaptive/Round/Monochrome VectorDrawables + `AndroidManifest.xml`, and Compose `PhoneLinkLogo`.
2. **Task 2 — Fedora Desktop Theme & Minimizable Unified Sidebar:** `desktop/phonelink/ui/theme.py`, refactored `MainWindow` (`255px` expanded ↔ `64px` always-open rail, `0` top tabs, `notifications` page in `_view_stack`, rail Quick Controls popover, fixed `☰` menu ordering), generic permission copy in `messages_view.py` & `calls_view.py`, updated `test_ui_widgets.py` & `test_app_*.py` tests.
3. **Task 3 — Android Theme, Persistence, OEM Detection & Connect-First Pairing:** `PhoneLinkTheme.kt`, `UiPreferences.kt`, `PermissionChecker.isXiaomiManufacturer` / `hasAnyRestrictedPermission` (+ JVM tests), `WelcomePairScreen.kt`, and `PairingScreen.kt` theme/copy polish.
4. **Task 4 — Android M3 Expressive Bento `HomeScreen`, `NotificationFilterScreen` & `MainActivity` Wiring:** Full bento Home screen with Hero 3-state card, single auto-hiding banner, wide Notifications/DND card, 2×2 shape-morphing tiles, Recent Transfers, Background & Battery + auto-detected Xiaomi tips, floating bottom dock, `NotificationFilterScreen` theme polish, and `MainActivity.kt` wiring.
5. **Task 5 — Host Fedora 45 & Xiaomi 12 Verification:** Full `pytest`, `desktop-file-validate`, host-signed `gradlew testDebugUnitTest assembleDebug`, `adb install -r`, visual screenshots (Desktop expanded/minimized in dark & light; Android Welcome + Connected/Disconnected Home in dark & light + icon in launcher/Dash), merge into `main`.

---

## 6. What's Left to the Builder
- Exact pixel spacing/margins within GTK4 `Gtk.CssProvider` and Compose `Modifier.padding(...)`.
- Exact icon names from standard Adwaita symbolic icons (e.g., `notifications-symbolic`, `smartphone-symbolic`, `folder-pictures-symbolic`, `mail-unread-symbolic`, `call-start-symbolic`, `folder-documents-symbolic`, `emblem-system-symbolic`, `sidebar-show-symbolic`).
- Exact `activeModuleCount` calculation on Android (`0..6`: `notificationAccess`, `dndAccess`, `accessibilityEnabled`, `photoPermissionState != DENIED`, `smsPermissionGranted`, `callsPermissionGranted`).
- Ensuring `HomeScreen` `LazyColumn`/scroll bottom padding leaves comfortable clearance above the floating action dock so the bottom card is never occluded.
