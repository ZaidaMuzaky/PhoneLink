package dev.phonelink.companion

import dev.phonelink.companion.ui.OnboardingStatus
import dev.phonelink.companion.ui.PairingMode
import dev.phonelink.companion.ui.PermissionChecker
import dev.phonelink.companion.ui.UiPreferencesStore
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeUiPreferencesStore : UiPreferencesStore {
    override var restrictedBannerDismissed: Boolean = false
    override var autostartChecked: Boolean = false
    override var backgroundPopupChecked: Boolean = false
}

class UiPreferencesAndBentoTest {

    @Test
    fun uiPreferencesStorePersistsFlagsIndependently() {
        val store: UiPreferencesStore = FakeUiPreferencesStore()
        assertFalse(store.restrictedBannerDismissed)
        assertFalse(store.autostartChecked)
        assertFalse(store.backgroundPopupChecked)

        store.restrictedBannerDismissed = true
        assertTrue(store.restrictedBannerDismissed)
        assertFalse(store.autostartChecked)
        assertFalse(store.backgroundPopupChecked)

        store.autostartChecked = true
        assertTrue(store.restrictedBannerDismissed)
        assertTrue(store.autostartChecked)
        assertFalse(store.backgroundPopupChecked)

        store.backgroundPopupChecked = true
        assertTrue(store.restrictedBannerDismissed)
        assertTrue(store.autostartChecked)
        assertTrue(store.backgroundPopupChecked)

        store.restrictedBannerDismissed = false
        assertFalse(store.restrictedBannerDismissed)
        assertTrue(store.autostartChecked)
        assertTrue(store.backgroundPopupChecked)
    }

    @Test
    fun shouldShowRestrictedBannerRespectsDismissalAndRestrictedPermissions() {
        val base = OnboardingStatus(
            postNotifications = true,
            dndAccess = false,
            batteryUnrestricted = false,
            paired = true,
        )

        assertTrue(PermissionChecker.shouldShowRestrictedBanner(base, dismissed = false))
        assertFalse(PermissionChecker.shouldShowRestrictedBanner(base, dismissed = true))

        assertFalse(
            PermissionChecker.shouldShowRestrictedBanner(
                base.copy(notificationAccess = true),
                dismissed = false,
            ),
        )
        assertFalse(
            PermissionChecker.shouldShowRestrictedBanner(
                base.copy(accessibilityEnabled = true),
                dismissed = false,
            ),
        )
        assertFalse(
            PermissionChecker.shouldShowRestrictedBanner(
                base.copy(smsPermissionGranted = true),
                dismissed = false,
            ),
        )
        assertFalse(
            PermissionChecker.shouldShowRestrictedBanner(
                base.copy(callsPermissionGranted = true),
                dismissed = false,
            ),
        )
        assertFalse(
            PermissionChecker.shouldShowRestrictedBanner(
                base.copy(notificationAccess = true),
                dismissed = true,
            ),
        )
    }

    @Test
    fun shouldShowPostNotificationsBannerTracksNotificationPermission() {
        val denied = OnboardingStatus(
            postNotifications = false,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = true,
        )
        val granted = denied.copy(postNotifications = true)

        assertTrue(PermissionChecker.shouldShowPostNotificationsBanner(denied))
        assertFalse(PermissionChecker.shouldShowPostNotificationsBanner(granted))
    }

    @Test
    fun pairingModeIsAccessibleWithQrAndManualEntries() {
        assertEquals(
            listOf(PairingMode.QR, PairingMode.MANUAL),
            PairingMode.entries,
        )
    }
}
