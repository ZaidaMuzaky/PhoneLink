# PhoneLink UI/UX Refresh & Unified Branding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the approved **Synced Link — Ocean** unified app logo, Fedora Desktop **Minimizable Unified Sidebar** (`0` top tabs, `255px` ↔ `64px` always-open icon rail), and Android **Connect-First + Material 3 Expressive Bento** UI with universal OEM-neutral copy and auto-detected Xiaomi/HyperOS tips.

**Architecture:** Strictly UI & branding refresh across `desktop/phonelink/ui/`, `desktop/data/`, `scripts/setup-fedora.sh`, and `android/app/src/main/{res,java/dev/phonelink/companion/ui,MainActivity.kt}`. Zero wire protocol, TLS, networking, or backend service logic changes.

**Tech Stack:**
- **Desktop (Fedora 45):** Pure system RPMs (`python3-gobject` GTK4 / Libadwaita / `Gtk.CssProvider`, `desktop-file-utils`, `python3-pytest`). Zero `pip`, zero Pillow, zero WebKit/Chromium.
- **Android (minSdk 31, compileSdk/targetSdk 35):** Native Kotlin + Jetpack Compose (`compose-bom:2024.10.01`, zero new Gradle deps, offline-compatible), `SharedPreferences`, Adaptive Icon VectorDrawables + Compose `Canvas`.

**Spec:** `docs/superpowers/specs/2026-12-25-ui-ux-refresh-design.md` (Approved 2026-12-26)

---

## Global Constraints

- **Zero protocol or backend edits:** Do NOT modify `docs/protocol.md`, `shared/test-vectors/*.json`, `ControlServer`, `BluetoothHfpMonitor`, `PhoneStateStore`, `ConnectionForegroundService.kt`, `CallController.kt`, `SmsRepository.kt`, `PhotoRepository.kt`, or `TransferManager.kt`.
- **Zero new dependencies:** Keep `android/app/build.gradle.kts` unchanged (`compose-bom:2024.10.01`). Zero `ROLE_SMS` / `ROLE_DIALER`. Zero `pip` / Pillow on Desktop.
- **Unified logo exact geometry ("Synced Link — Ocean", `viewBox="0 0 100 100"`):**
  - Linear gradient `(0,0) → (100,100)`: `#0C4A6E` (0%) → `#0284C7` (55%) → `#22D3EE` (100%).
  - Rounded rect background: `width="100" height="100" rx="22"`.
  - Laptop screen: `rect x="17" y="25" width="50" height="34" rx="5.5" stroke="#FFFFFF" stroke-width="5.5" fill="none"`.
  - Laptop base: `path d="M12 65h44" stroke="#FFFFFF" stroke-width="5.5" stroke-linecap="round"`.
  - Sync arc: `path d="M35 42c6-9 18-9 24-1" stroke="#BAE6FD" stroke-width="4.5" stroke-linecap="round"`.
  - Sync dot: `circle cx="35" cy="42" r="2.8" fill="#BAE6FD"`.
  - Overlapping phone: `rect x="57" y="38" width="26" height="42" rx="6" fill="#0C4A6E" stroke="#FFFFFF" stroke-width="5.5"`.
  - Phone home bar: `path d="M67 72h6" stroke="#BAE6FD" stroke-width="4" stroke-linecap="round"`.
  - Android Adaptive Icon foreground/monochrome layers (`108×108`): apply `translate(23, 23) scale(0.62)` so all artwork sits inside `[23..85]`, safely within the `[21..87]` `66dp` Adaptive Icon safe zone.
- **GTK4 & PyGObject safety:**
  - Never use `connect("destroy", ...)` — use `"unrealize"` if widget cleanup is needed.
  - Always `use_markup=False` on dynamic labels, `Adw.ActionRow` subtitles/titles, and `Adw.Toast`.
  - Always use `SearchEntry.get_delegate()` for `set_max_length(...)`.
  - `GLib.idle_add` callbacks must return `False`.
  - Lazy-import `gi` in `desktop/phonelink/ui/__init__.py` and `desktop/phonelink/ui/theme.py` (never at module top level).
  - Preserve GNOME Wayland lifecycle: `application_id="dev.phonelink.Desktop"`, `DBusActivatable=true`, `PairingWindow.set_hide_on_close(True)`, `self.hold()` in `do_startup()`, `Ctrl+Q`, `Ctrl+Shift+V`.
  - Stub `app_mod.Adw`, `app.hold`, and `BluetoothHfpMonitor.start`/`stop` in every `do_startup()` test.
- **TDD:** Write failing tests first, verify failure, implement minimal passing code, verify pass, commit.
- **Sandbox note:** This Flatpak sandbox has no `pytest`/`gi`/`cryptography`/`adb`, so Desktop checks use `py_compile`, `desktop-file-validate`, `bash -n`, lazy-`gi` subprocess checks, and pure-stdlib Python test runner; Android uses Temurin JDK 21 (`JAVA_HOME="$HOME/.local/opt/jdk-21"`) with `--offline`. Full host `pytest`, GTK4 visual checks, and Xiaomi 12 sideload happen in Task 5 on the Fedora 45 host.

---

## Task 1: Unified "Synced Link — Ocean" App Logo Assets

**Files:**
- Create: `desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg`
- Modify: `desktop/data/dev.phonelink.Desktop.desktop`
- Modify: `scripts/setup-fedora.sh`
- Create: `desktop/tests/test_branding_and_theme.py`
- Modify: `android/app/src/main/AndroidManifest.xml`
- Create: `android/app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml`
- Create: `android/app/src/main/res/mipmap-anydpi-v26/ic_launcher_round.xml`
- Create: `android/app/src/main/res/drawable/ic_launcher_background.xml`
- Create: `android/app/src/main/res/drawable/ic_launcher_foreground.xml`
- Create: `android/app/src/main/res/drawable/ic_launcher_monochrome.xml`
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/components/PhoneLinkLogo.kt`

- [ ] **Step 1: Write failing Desktop branding tests**
  Create `desktop/tests/test_branding_and_theme.py` validating:
  - `desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg` parses cleanly as XML, has `viewBox="0 0 100 100"`, contains gradient stops `#0C4A6E`, `#0284C7`, `#22D3EE`, phone fill `#0C4A6E`, stroke `#FFFFFF`, arc stroke `#BAE6FD`, and exact laptop/phone/arc geometry.
  - `desktop/data/dev.phonelink.Desktop.desktop` has `Icon=dev.phonelink.Desktop`.
  - `scripts/setup-fedora.sh` installs `dev.phonelink.Desktop.svg` into `$HOME/.local/share/icons/hicolor/scalable/apps/` and invokes `gtk-update-icon-cache` conditionally (`if command -v gtk-update-icon-cache`).

- [ ] **Step 2: Run branding test (expect FAIL)**
  Run via pure-stdlib Python test runner and confirm failure before creating assets.

- [ ] **Step 3: Create Desktop SVG, update `.desktop` entry and `setup-fedora.sh`**
  - Write `desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg` using the exact Global Constraints geometry.
  - Change `Icon=phone` → `Icon=dev.phonelink.Desktop` in `desktop/data/dev.phonelink.Desktop.desktop`.
  - Update `scripts/setup-fedora.sh` to copy `dev.phonelink.Desktop.svg` into `$HOME/.local/share/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg` and run `gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true` when `command -v gtk-update-icon-cache >/dev/null 2>&1`.

- [ ] **Step 4: Create Android Adaptive Icon XMLs, update `AndroidManifest.xml`, and add Compose `PhoneLinkLogo`**
  - `res/drawable/ic_launcher_background.xml`: `108dp × 108dp` VectorDrawable with `<aapt:attr name="android:fillColor"><gradient .../></aapt:attr>` (`#0C4A6E` → `#0284C7` → `#22D3EE`, `(0,0) → (108,108)`).
  - `res/drawable/ic_launcher_foreground.xml`: `108dp × 108dp` VectorDrawable with `<group android:translateX="23" android:translateY="23" android:scaleX="0.62" android:scaleY="0.62">` containing the exact laptop, base, sync arc, dot, `#0C4A6E`-filled white-stroked phone, and `#BAE6FD` home bar paths (strictly inside `[21..87]` safe zone).
  - `res/drawable/ic_launcher_monochrome.xml`: same scaled `<group>` with `#000000` strokes/fills and transparent phone interior so Android 13+ themed icons tint cleanly.
  - `res/mipmap-anydpi-v26/ic_launcher.xml` and `ic_launcher_round.xml`: `<adaptive-icon>` referencing background, foreground, and monochrome.
  - `AndroidManifest.xml`: add `android:icon="@mipmap/ic_launcher"` and `android:roundIcon="@mipmap/ic_launcher_round"` on `<application>`.
  - `ui/components/PhoneLinkLogo.kt`: `@Composable fun PhoneLinkLogo(size: Dp, modifier: Modifier = Modifier, cornerRadiusFraction: Float = 0.22f)` drawn with Compose `Canvas` matching the exact 0..100 vector geometry and colors.

- [ ] **Step 5: Verify Task 1**
  - Run `test_branding_and_theme.py` (pass).
  - Run `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop` (exit 0) and `bash -n scripts/setup-fedora.sh` (exit 0).
  - Run `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" assembleDebug --offline` (validates Android resources, `aapt2` gradient/vector compilation, manifest, and Kotlin `PhoneLinkLogo`).

- [ ] **Step 6: Commit**
  `feat(branding): add unified Synced Link Ocean app logo for desktop and Android`

---

## Task 2: Fedora Desktop Theme & Minimizable Unified Sidebar (`0` Top Tabs)

**Files:**
- Create: `desktop/phonelink/ui/theme.py`
- Modify: `desktop/phonelink/ui/__init__.py`
- Modify: `desktop/phonelink/ui/main_window.py`
- Modify: `desktop/phonelink/ui/pairing_window.py`
- Modify: `desktop/phonelink/ui/messages_view.py`
- Modify: `desktop/phonelink/ui/calls_view.py`
- Modify: `desktop/phonelink/app.py`
- Modify: `desktop/tests/test_branding_and_theme.py`
- Modify: `desktop/tests/test_ui_widgets.py`
- Modify: `desktop/tests/test_app_plan2.py`, `desktop/tests/test_app_plan3.py`, `desktop/tests/test_app_phase2_plan1.py`, `desktop/tests/test_app_phase2_plan2.py`, `desktop/tests/test_app_phase2_plan3.py`, `desktop/tests/test_app_phase3_plan1.py`, `desktop/tests/test_app_phase3_plan2.py` (only if `FakeMainWindow` / `_FakeMainWindow` lacks `focus_notifications_tab` or similar called method)

**Exact Contracts:**
- `desktop/phonelink/ui/theme.py` (ZERO top-level `gi` import):
  - `APP_ICON_NAME = "dev.phonelink.Desktop"`
  - `APP_CSS: str` — uses native Libadwaita tokens (`@accent_bg_color`, `@accent_fg_color`, `@card_bg_color`, `@window_fg_color`, `@window_bg_color`, `@headerbar_bg_color`, `@borders`, `@success_color`) defining `.phonelink-sidebar`, `.phonelink-rail`, `.phonelink-device-card`, `.phonelink-nav-row`, `.phonelink-rail-btn`, `.phonelink-badge`, `.phonelink-quick-controls`.
  - `desktop_icons_dir() -> Path` — resolves `desktop/data/icons` relative to module path.
  - `install_theme(display=None) -> bool` — idempotent per process/display; lazy-imports `gi` (`Gtk`, `Gdk`), registers `desktop_icons_dir()` with `Gtk.IconTheme.get_for_display(display)` if directory exists, loads `APP_CSS` via `Gtk.CssProvider` with `STYLE_PROVIDER_PRIORITY_APPLICATION`. Returns `True` if installed, `False` if no display.
  - `create_logo_widget(pixel_size: int = 24)`: lazy-imports `gi.repository.Gtk`, returns `Gtk.Image.new_from_icon_name(APP_ICON_NAME)` with `set_pixel_size(pixel_size)`.
- `desktop/phonelink/ui/__init__.py`: add lazy `__getattr__` exports for `APP_CSS`, `APP_ICON_NAME`, `create_logo_widget`, `desktop_icons_dir`, `install_theme`.
- `desktop/phonelink/ui/main_window.py`:
  - **Root layout:** Horizontal `Gtk.Box` holding `_sidebar_stack` (`Gtk.Stack`) + right `Adw.ToolbarView`.
  - **`_sidebar_stack` (`Gtk.Stack`, transition `NONE` or `CROSSFADE`):**
    - `"expanded"` (`255px` fixed/min width, CSS `.phonelink-sidebar`):
      - Header row (`48px`): `create_logo_widget(22)` + `"PhoneLink"` label + `☰` `Gtk.MenuButton` (bound to `menu_model`) + collapse button (`_collapse_sidebar_button`, `sidebar-show-symbolic` or `go-previous-symbolic`, tooltip `"Minimize sidebar"`).
      - Compact Device Card (`.phonelink-device-card`): status row (`_conn_icon`, `_device_badge_label`, `_wifi_icon`, `_battery_icon`, `_battery_label`) + horizontal separator + quick controls row (`_dnd_button`, `_ringer_button`, `_send_clipboard_button`).
      - Navigation rows (`_nav_listbox`, `Gtk.ListBox` with `.navigation-sidebar`): `notifications` (with live count pill `_notif_count_badge`), `screen`, `photos`, `messages`, `calls`, `files`; bottom separator + `device` (`"Device & Settings"`).
    - `"rail"` (`64px` fixed width, `.phonelink-rail` — **always open when minimized**):
      - Header: `create_logo_widget(26)`.
      - Expand button (`_expand_sidebar_button`, `go-next-symbolic`, tooltip `"Expand sidebar"`).
      - `_rail_status_button` showing live status dot + compact battery `%` opening a `Gtk.Popover` with synced quick controls (`DND`, `Ringer`, `Send Clipboard`) whose click handlers share the exact same callbacks as `_dnd_button` / `_ringer_button` / `_send_clipboard_button` and whose labels/sensitive states stay synced in `_refresh_quick_controls()` / `_refresh_status()`.
      - Vertical `44×44` icon buttons (`_rail_nav_buttons: dict[str, Gtk.Button]`) with tooltips, active `.suggested-action`/accent pill CSS class, and live count badge on `notifications` (`_rail_notif_badge`). Bottom separator + `device` icon button.
  - **Right `Adw.ToolbarView`:**
    - `Adw.HeaderBar` with **ZERO top tabs** (no `Adw.ViewSwitcher`!).
      - Start: `_page_title_label` (updates to active page title: `"Notifications"`, `"Screen"`, `"Photos"`, `"Messages"`, `"Calls"`, `"Files"`, `"Device & Settings"`).
      - End: pack `_header_menu_button` (`☰`, visible **only** when `sidebar_minimized` is `True`, using the same `menu_model`) **FIRST** before any other end widget so it sits cleanly next to window controls (fixing GTK4 `pack_end()` right-to-left bug).
    - Keep global active/incoming call banner directly below header bar whenever `call_state.state != "idle"` and connected.
    - `_view_stack` (`Adw.ViewStack`) with **7 pages in order**: `["notifications", "screen", "photos", "messages", "calls", "files", "device"]`.
    - `"notifications"` page: `Gtk.ScrolledWindow` → `Adw.Clamp(maximum_size=760)` → vertical `Gtk.Box` hosting `NowPlayingBar` (above list when active) + `NotificationList`.
  - **Sidebar state API:**
    - `sidebar_minimized` property (`bool`, defaults to `False`).
    - `set_sidebar_minimized(minimized: bool) -> None` — switches `_sidebar_stack` between `"expanded"` / `"rail"`, toggles `_header_menu_button.set_visible(minimized)`.
    - `toggle_sidebar() -> None` — toggles `sidebar_minimized`.
    - `focus_notifications_tab() -> None` — calls `set_visible_tab("notifications")` (switches `_view_stack` and syncs sidebar selection + header title).
    - `set_visible_tab(name: str) -> None` — switches `_view_stack.set_visible_child_name(name)`, syncs `_nav_listbox` row, `_rail_nav_buttons` active state, and `_page_title_label` (safe for unknown names).
    - `focus_notification_reply(key: str) -> bool` — switches to `"notifications"` tab first, then focuses reply entry on `self._notification_list`.
    - Preserve ALL existing `__init__` kwargs, public setters, widget attributes (`_conn_icon`, `_device_badge_label`, `_battery_icon`, `_battery_label`, `_wifi_icon`, `_dnd_button`, `_ringer_button`, `_send_clipboard_button`, `_summary_wifi_row`, `_summary_lock_row`, `_summary_sound_row`, `_summary_bt_audio_row`, `_view_stack`, `_notification_list`, `_now_playing_bar`, etc.), and `visible_tab_name` property.
    - Preserve `use_markup=False`, `unrealize` cleanup, `close-request` hide hook, and `set_max_length` on `SearchEntry.get_delegate()`.
- `desktop/phonelink/ui/pairing_window.py`: add `create_logo_widget(24)` next to heading/brand row inside the pairing window.
- `desktop/phonelink/ui/messages_view.py` & `desktop/phonelink/ui/calls_view.py`: update permission `Adw.StatusPage` description to generic OEM-neutral wording:
  - `messages_view.py`: `"On sideloaded installs, open App info → ⋮ → Allow restricted settings, then grant SMS (and Send SMS on some phones) in the PhoneLink Android app."`
  - `calls_view.py`: `"On sideloaded installs, open App info → ⋮ → Allow restricted settings, then grant Phone and Call Log permissions in the PhoneLink Android app."`
- `desktop/phonelink/app.py`:
  - Call `install_theme()` in `do_startup()` (guarded cleanly with `try`/`except` or display-check inside `install_theme()` so host tests stubbing `Adw` never crash).
  - In `_on_focus_notification_action`: switch to `"notifications"` tab via `main_window.focus_notifications_tab()` (falling back to `set_visible_tab("notifications")` / `_view_stack.set_visible_child_name("notifications")` for compatibility with existing test doubles) before `present()` / after `present()`.
  - In `_on_reply_notification_action`: switch to `"notifications"` tab before `focus_notification_reply(...)`.

- [ ] **Step 1: Add failing theme & sidebar tests**
  - Extend `desktop/tests/test_branding_and_theme.py` with pure-Python checks:
    - Importing `phonelink.ui` and `phonelink.ui.theme` does NOT import `gi` (subprocess check).
    - `APP_ICON_NAME == "dev.phonelink.Desktop"`, `desktop_icons_dir()` points to existing `desktop/data/icons`, `APP_CSS` uses Libadwaita `@` tokens and defines all required class selectors.
  - Update `desktop/tests/test_ui_widgets.py` assertions for 7-page `_view_stack` (`["notifications", "screen", "photos", "messages", "calls", "files", "device"]`), no header `_view_switcher`, `sidebar_minimized` toggling (`"expanded"` ↔ `"rail"`, `_header_menu_button` visibility), rail quick-controls popover sync, `_notif_count_badge` & `_rail_notif_badge` updates, `focus_notification_reply()` switching to `"notifications"`, and generic restricted-settings copy (no `"HyperOS 3"` in `MessagesView` / `CallsView`).
  - Update `app.py` test (`test_app_plan2.py` or `test_branding_and_theme.py`) asserting `_on_focus_notification_action` focuses `"notifications"` tab.

- [ ] **Step 2: Run new pure-Python tests (expect FAIL)**

- [ ] **Step 3: Implement `theme.py`, `ui/__init__.py`, `main_window.py`, `pairing_window.py`, `messages_view.py`, `calls_view.py`, `app.py`**
  - Verify `FakeMainWindow` / `_FakeMainWindow` doubles in `test_app_*.py` remain compatible without breaking existing tests.

- [ ] **Step 4: Verify Task 2**
  - `find desktop -name '*.py' -print0 | xargs -0 python3 -m py_compile`
  - Subprocess lazy-`gi` checks for `phonelink.ui` and `phonelink.ui.theme`
  - Run pure-stdlib Python test runner across all compatible desktop test modules (including `test_branding_and_theme.py` and `test_app_*.py`).
  - Note: Real GTK4 execution of `test_ui_widgets.py` will run in Task 5 on host Fedora 45; verify syntax, attribute names, and GTK4 rules thoroughly by inspection.

- [ ] **Step 5: Commit**
  `feat(desktop): add theme stylesheet and minimizable unified sidebar with zero top tabs`

---

## Task 3: Android `PhoneLinkTheme`, `UiPreferences`, OEM Detection & Connect-First `WelcomePairScreen`

**Files:**
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/theme/PhoneLinkTheme.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/UiPreferences.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/PermissionChecker.kt`
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/WelcomePairScreen.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/PairingScreen.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/PermissionCheckerTest.kt`
- Create: `android/app/src/test/java/dev/phonelink/companion/UiPreferencesAndBentoTest.kt`

**Exact Contracts:**
- `ui/theme/PhoneLinkTheme.kt` (pure `compose-bom:2024.10.01`, zero new deps):
  - `PhoneLinkStatusColors(connected, connectedContainer, warning, warningContainer, danger, dangerContainer)` + `LocalPhoneLinkStatusColors`.
  - Dark `ColorScheme`: `background = #0C1219`, `surface = #16202B`, `surfaceVariant = #1F2D3C`, `primary = #38BDF8`, `onPrimary = #06253A`, `primaryContainer = #0B4A6E`, `onPrimaryContainer = #E0F2FE`, `outline = #2C3F52`.
  - Light `ColorScheme`: `background = #F1F7FC`, `surface = #FFFFFF`, `surfaceVariant = #E2F0FB`, `primary = #0369A1`, `onPrimary = #FFFFFF`, `primaryContainer = #0284C7`, `onPrimaryContainer = #FFFFFF`, `outline = #C5D9EB`.
  - `PhoneLinkTheme(darkTheme: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit)` providing `MaterialTheme` + `LocalPhoneLinkStatusColors`.
  - Also export expressive corner/spacing helpers if clean (`BentoShapes` or constants).
- `ui/UiPreferences.kt`:
  - `interface UiPreferencesStore` (for pure JVM testing without Robolectric):
    - `var restrictedBannerDismissed: Boolean`
    - `var autostartChecked: Boolean`
    - `var backgroundPopupChecked: Boolean`
  - `class UiPreferences(context: Context) : UiPreferencesStore` backed by `SharedPreferences` (`"phonelink_ui_prefs"`, `Context.MODE_PRIVATE`).
- `ui/PermissionChecker.kt`:
  - Keep `OnboardingStatus.missingSteps()` **100% unchanged**.
  - Add pure JVM-testable functions:
    - `fun isXiaomiManufacturer(manufacturer: String?, brand: String?): Boolean` — case-insensitive match for `"xiaomi"`, `"redmi"`, `"poco"` (trimmed, null-safe).
    - `fun isXiaomiDevice(): Boolean = isXiaomiManufacturer(Build.MANUFACTURER, Build.BRAND)`.
    - `fun hasAnyRestrictedPermission(status: OnboardingStatus): Boolean = status.notificationAccess || status.accessibilityEnabled || status.smsPermissionGranted || status.callsPermissionGranted`.
    - `fun activeFeatureCount(status: OnboardingStatus): Int` — counts `0..6` across `notificationAccess`, `dndAccess`, `accessibilityEnabled`, `photoPermissionState != PhotoPermissionState.DENIED`, `smsPermissionGranted`, `callsPermissionGranted`.
    - Keep existing `openMiuiBatterySettings`, `openMiuiAutostart`, `openMiuiOtherPermissions` helpers untouched (already fall back to standard Settings).
- `ui/WelcomePairScreen.kt`:
  - `@Composable fun WelcomePairScreen(notificationsGranted: Boolean, notificationDeniedNote: Boolean, onScanQr: () -> Unit, onEnterCode: () -> Unit)`
  - Displays `PhoneLinkLogo(size = 76.dp)`, `"PhoneLink"`, `"Connect your Android phone to your desktop over private local Wi-Fi."`, privacy pill `"Private · No cloud · No ADB"`, primary rounded pill button **`Scan QR Code`**, secondary outlined pill button **`Enter 6-Digit Code`**.
  - Non-blocking subtle note when `notificationDeniedNote && !notificationsGranted`: `"You can enable notifications later in Home for reliable background sync."`
  - ZERO hardcoded `"Xiaomi"` / `"HyperOS"` wording.
- `ui/PairingScreen.kt`:
  - Change `private enum class PairingMode` → `enum class PairingMode` (package-visible/public for `MainActivity`).
  - Add optional params: `initialMode: PairingMode = PairingMode.QR`, `backLabel: String = "Back"` (defaulting so existing call sites stay source-compatible).
  - Initialize `var mode by rememberSaveable { mutableStateOf(initialMode) }`.
  - Ensure back button uses `backLabel` and no hardcoded `"Xiaomi"` / `"HyperOS"` wording exists.
  - Ensure surfaces/buttons inherit `MaterialTheme.colorScheme` cleanly inside `PhoneLinkTheme`.

- [ ] **Step 1: Write failing JVM unit tests**
  - Add tests to `PermissionCheckerTest.kt` for `isXiaomiManufacturer` (`"Xiaomi"`, `"Redmi"`, `"POCO"`, `"Google"`, `"Samsung"`, `null`, whitespace/mixed case), `hasAnyRestrictedPermission` (all false vs each of the 4 individually true), and `activeFeatureCount` (`0`, partial, `6`).
  - Create `UiPreferencesAndBentoTest.kt` testing an in-memory `UiPreferencesStore` contract + `shouldShowRestrictedBanner(status, dismissed)` helper + `shouldShowPostNotificationsBanner(status)` helper + `PairingMode` visibility.

- [ ] **Step 2: Run Android unit tests (expect FAIL)**
  `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest --offline`

- [ ] **Step 3: Implement `PhoneLinkTheme.kt`, `UiPreferences.kt`, `PermissionChecker.kt` additions, `WelcomePairScreen.kt`, and `PairingScreen.kt` updates**

- [ ] **Step 4: Run Android unit tests & debug build (expect PASS)**
  `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug --offline`

- [ ] **Step 5: Commit**
  `feat(android): add PhoneLinkTheme, UiPreferences, OEM detection, and Connect-First WelcomePairScreen`

---

## Task 4: Android M3 Expressive Bento `HomeScreen`, `NotificationFilterScreen` & `MainActivity` Wiring

**Files:**
- Create: `android/app/src/main/java/dev/phonelink/companion/ui/HomeScreen.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/ui/NotificationFilterScreen.kt`
- Modify: `android/app/src/main/java/dev/phonelink/companion/MainActivity.kt`
- Delete (if zero remaining references): `android/app/src/main/java/dev/phonelink/companion/ui/OnboardingScreen.kt`
- Modify: `android/app/src/test/java/dev/phonelink/companion/UiPreferencesAndBentoTest.kt`

**Exact Contracts:**
- `ui/HomeScreen.kt`:
  - Pure JVM-testable pure helper functions (in `HomeScreen.kt` or `PermissionChecker.kt`):
    - `shouldShowRestrictedBanner(status: OnboardingStatus, dismissed: Boolean): Boolean = !PermissionChecker.hasAnyRestrictedPermission(status) && !dismissed`
    - `shouldShowPostNotificationsBanner(status: OnboardingStatus): Boolean = !status.postNotifications`
    - `heroConnectionLabel(state: ConnectionState): String` (`"Connected"`, `"Connecting…"`, `"Disconnected"`)
  - Composable `HomeScreen(...)` styled in `PhoneLinkTheme` (`MaterialTheme.colorScheme` + `LocalPhoneLinkStatusColors`):
    - **Top bar:** `PhoneLinkLogo(size = 26.dp)` + `"PhoneLink"` + `⋮` overflow `DropdownMenu` containing **`Pair New Device`** and **`Unpair Desktop`** (opening existing confirmation `AlertDialog`).
    - **Hero Connection Bento Card (`28.dp` radius):**
      - 3-state visual blueprint:
        - `Connected`: `primaryContainer` background + pulsing green dot (`rememberInfiniteTransition`) + desktop name + active summary (`"${PermissionChecker.activeFeatureCount(status)}/6 active"`) + **`Disconnect`** button.
        - `Connecting`: subtle indicator + `"Connecting…"` + desktop name.
        - `Disconnected`: neutral surface + inline **`Reconnect`** button.
      - Expandable `"Connection details"` toggle (collapsed by default) revealing host, `ip:port`, and cert fingerprint (monospace).
    - **Conditional `POST_NOTIFICATIONS` Recovery Banner (`22.dp` radius):**
      - Shown iff `shouldShowPostNotificationsBanner(status)`.
      - Copy: `"Notifications are off — enable them to keep background sync reliable."` + **`Enable`** button invoking `onRequestPostNotifications` (with fallback to `openNotificationSettings(context)`).
    - **Single Auto-Hiding Restricted Settings Banner (`22.dp` radius):**
      - Shown iff `shouldShowRestrictedBanner(status, restrictedBannerDismissed)`.
      - Copy: `"Button greyed out? Sideloaded apps need App Info → ⋮ → Allow restricted settings once. Hides automatically after your first grant."` + **`Open App Info`** + dismiss `✕` (persists `restrictedBannerDismissed = true`).
    - **Wide Notifications & Media Bento Card (`24.dp` radius):**
      - Main tap opens Notification Listener settings; shows live `On` / `Off` pill.
      - Trailing compact **`DND`** toggle pill (reflects `status.dndAccess`, opens DND settings when false/tapped).
    - **2×2 Shape-Morphing Bento Grid (`animateDpAsState`: `26.dp` off ↔ `20.dp` on + `1.5.dp` primary border when on):**
      1. **Screen** (`accessibilityEnabled` — opens Accessibility settings)
      2. **Photos** (`photoPermissionState`: `All` / `Selected` / `Grant` — triggers `onRequestPhotoPermission`)
      3. **SMS** (`smsPermissionGranted && contactsPermissionGranted` = `On`; if SMS granted & Contacts missing shows `Contacts` sub-label and triggers `onRequestContactsPermission`; else triggers `onRequestSmsPermission`)
      4. **Calls** (`callsPermissionGranted` — triggers `onRequestCallsPermission`, sub-label `"Dial, log & dual-SIM"`)
    - **Recent Transfers Card:** shown only when `transfers.isNotEmpty()`, reusing existing cancel/clear callbacks and formatting.
    - **Notification Filter Row (`22.dp` radius):** navigates to `NOTIFICATION_FILTER`.
    - **Background & Battery Card (`22.dp` radius):**
      - Standard `"Background & Battery"` row with live `Unrestricted` / `Restricted` badge and `"Open Settings"` button (uses `PermissionChecker.openMiuiBatterySettings(context)` on Xiaomi, standard battery settings elsewhere).
      - **Only when `isXiaomiDevice` is `true`**, renders a `HorizontalDivider` + `"Xiaomi / HyperOS Tips"` section with persisted `Checkbox` rows for **Background Autostart** (`openMiuiAutostart`) and **Background Pop-up Windows** (`openMiuiOtherPermissions`), backed by `UiPreferences`.
    - **Thumb-First Floating Bottom Action Dock:**
      - Anchored `Alignment.BottomCenter` with `navigationBarsPadding()`, pill container holding **`Send Files`** (primary cyan pill, enabled when connected) and **`Clipboard`** (tonal pill, launches `ClipboardSyncActivity`).
      - Scrollable `LazyColumn`/`Column` uses generous bottom `contentPadding` (e.g. `104.dp`) so the bottom card is never occluded by the floating dock.
- `ui/NotificationFilterScreen.kt`: ensure TopAppBar, search bar, cards, and chips use `MaterialTheme.colorScheme` cleanly inside `PhoneLinkTheme` (minimal focused polish, keep filter logic untouched).
- `MainActivity.kt`:
  - Wrap `setContent` in `PhoneLinkTheme { Surface(...) { ... } }`.
  - Rename/update `AppScreen` enum to `WELCOME`, `PAIRING`, `HOME`, `NOTIFICATION_FILTER` (default `HOME` if `identityStore.isPaired()`, else `WELCOME`).
  - Keep `UiPreferences(applicationContext)` wired cleanly and read/write persisted flags (`restrictedBannerDismissed`, `autostartChecked`, `backgroundPopupChecked`).
  - Track `pairingInitialMode: PairingMode` and `pairingFromHome: Boolean`.
    - From `WELCOME`: `Scan QR Code` requests `POST_NOTIFICATIONS` on Android 13+ if not yet granted, then immediately transitions to `PAIRING` with `PairingMode.QR` (even if declined — sets `notificationDeniedNote = true`, never blocks pairing!). `Enter 6-Digit Code` opens `PAIRING` with `PairingMode.MANUAL`. Back returns to `WELCOME`.
    - From `HOME` (`Pair New Device` overflow item): sets `pairingFromHome = true`, opens `PAIRING` (`PairingMode.QR`). Back returns safely to `HOME` **without disconnecting**! Only inside `onPaired` does it sequence `ConnectionForegroundService.disconnect(context)` then `ConnectionForegroundService.start(context)` (when `pairingFromHome` was `true`; or just `start(context)` when coming from `WELCOME`).
  - Keep **ALL** `MainActivity.onResume()` permission sync hooks (`syncPhotoPermissionState`, `syncSmsPermissionState`, `syncCallsPermissionState`), `onWindowFocusChanged` clipboard auto-sync, and `Unpair Desktop` confirmation `AlertDialog` intact.
  - Zero hardcoded `"HyperOS"` / `"Xiaomi"` strings left in `MainActivity.kt` (replace `"HyperOS Setup Checklist"` / old dashboard helper calls).
- Delete `OnboardingScreen.kt` **only** if `grep` confirms zero references remain across `android/app/src/`.

- [ ] **Step 1: Add pure-JVM tests for `HomeScreen` banner/hero state logic**
  Extend `UiPreferencesAndBentoTest.kt` to cover `shouldShowRestrictedBanner`, `shouldShowPostNotificationsBanner`, `heroConnectionLabel`, and SMS tile sub-label/action routing logic.

- [ ] **Step 2: Run Android unit tests (expect FAIL)**

- [ ] **Step 3: Implement `HomeScreen.kt`, polish `NotificationFilterScreen.kt`, wire `MainActivity.kt`, remove obsolete `OnboardingScreen.kt` if unused**

- [ ] **Step 4: Run Android unit tests & debug APK build (expect PASS)**
  `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest assembleDebug --offline`
  Also confirm zero stray `"HyperOS"`/`"Xiaomi"` in generic Android strings (`grep -rn "HyperOS\|Xiaomi" android/app/src/main/` should only match `isXiaomiManufacturer`, `isXiaomiDevice`, and the conditional `"Xiaomi / HyperOS Tips"` section!).

- [ ] **Step 5: Commit**
  `feat(android): implement M3 Expressive Bento HomeScreen and OEM-neutral Connect-First flow`

---

## Task 5: Host Fedora 45 & Xiaomi 12 HyperOS 3 Verification (Handoff)

To be run on the **host** Fedora Workstation 45 + Xiaomi 12 (`c8c4e99c`) after Tasks 1–4 are complete and reviewed on `feat/ui-ux-refresh`:

1. Install desktop SVG icon & refresh icon cache (either `./scripts/setup-fedora.sh` or directly copy `desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg` to `~/.local/share/icons/hicolor/scalable/apps/`, reinstall `.desktop`, run `update-desktop-database` and `gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor`).
2. Run Desktop host suite: `cd desktop && python3 -m pytest -v` (expect all tests passing, 0 failed, 0 skipped) and `desktop-file-validate desktop/data/dev.phonelink.Desktop.desktop`.
3. Build host-signed Android APK & run tests: `cd android && JAVA_HOME="$HOME/.local/opt/jdk-21" ./gradlew -Dorg.gradle.java.home="$HOME/.local/opt/jdk-21" testDebugUnitTest --rerun-tasks assembleDebug` and sideload `~/Android/Sdk/platform-tools/adb -s c8c4e99c install -r android/app/build/outputs/apk/debug/app-debug.apk`.
4. Visually verify **Desktop** (dark & light GNOME themes): expanded `255px` sidebar (`0` top tabs), minimized `64px` always-open icon rail + Quick Controls popover + far-right `☰` menu, `Notifications` page with `NowPlayingBar` + `NotificationList`, `Messages`/`Calls` OEM-neutral copy, `PairingWindow` logo, GNOME Dash/Activities icon.
5. Visually verify **Android** (dark & light themes): launcher & themed monochrome icon, unpaired `WelcomePairScreen` (QR + 6-digit code, zero 13-card wall), `HomeScreen` Connected / Disconnected Hero card + expandable details, conditional `POST_NOTIFICATIONS` banner, single auto-hiding Restricted Settings banner, wide Notifications/DND card, 2×2 shape-morphing tiles, `Pair New Device` safe Back + switch, `Background & Battery` + auto-detected persisted Xiaomi/HyperOS tips, floating bottom dock clearance, `NotificationFilterScreen`.
6. Confirm zero GTK/Pango/Python warnings and zero Android crashes (`adb -s c8c4e99c logcat -b crash -d`), record results in `PROGRESS.md`, and merge `feat/ui-ux-refresh` into `main` on user approval.
