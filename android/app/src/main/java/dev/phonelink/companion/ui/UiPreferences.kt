package dev.phonelink.companion.ui

import android.content.Context

interface UiPreferencesStore {
    var restrictedBannerDismissed: Boolean
    var autostartChecked: Boolean
    var backgroundPopupChecked: Boolean
}

class UiPreferences(context: Context) : UiPreferencesStore {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    override var restrictedBannerDismissed: Boolean
        get() = prefs.getBoolean(KEY_RESTRICTED_BANNER_DISMISSED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_RESTRICTED_BANNER_DISMISSED, value).apply()
        }

    override var autostartChecked: Boolean
        get() = prefs.getBoolean(KEY_AUTOSTART_CHECKED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_AUTOSTART_CHECKED, value).apply()
        }

    override var backgroundPopupChecked: Boolean
        get() = prefs.getBoolean(KEY_BACKGROUND_POPUP_CHECKED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_BACKGROUND_POPUP_CHECKED, value).apply()
        }

    companion object {
        private const val PREFS_NAME = "phonelink_ui_prefs"
        private const val KEY_RESTRICTED_BANNER_DISMISSED = "restricted_banner_dismissed"
        private const val KEY_AUTOSTART_CHECKED = "autostart_checked"
        private const val KEY_BACKGROUND_POPUP_CHECKED = "background_popup_checked"
    }
}
