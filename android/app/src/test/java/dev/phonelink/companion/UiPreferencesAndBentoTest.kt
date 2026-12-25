package dev.phonelink.companion

import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.service.ConnectionForegroundService
import dev.phonelink.companion.ui.OnboardingStatus
import dev.phonelink.companion.ui.PairingMode
import dev.phonelink.companion.ui.PermissionChecker
import dev.phonelink.companion.ui.SmsTileAction
import dev.phonelink.companion.ui.UiPreferencesStore
import dev.phonelink.companion.ui.heroConnectionLabel
import dev.phonelink.companion.ui.resolveSmsTileUiState
import dev.phonelink.companion.ui.theme.useLightSystemBars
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

    @Test
    fun heroConnectionLabelMapsAllStates() {
        assertEquals("Connected", heroConnectionLabel(ConnectionState.Connected("Helel")))
        assertEquals("Connecting…", heroConnectionLabel(ConnectionState.Connecting))
        assertEquals("Disconnected", heroConnectionLabel(ConnectionState.Disconnected))
        assertEquals("Disconnected", heroConnectionLabel(ConnectionState.Error("timeout")))
    }

    @Test
    fun resolveSmsTileUiStateRoutesActionsAndLabels() {
        val base = OnboardingStatus(
            postNotifications = true,
            dndAccess = false,
            batteryUnrestricted = false,
            paired = true,
        )

        val missingSms = resolveSmsTileUiState(base)
        assertFalse(missingSms.isOn)
        assertEquals("Off", missingSms.badgeText)
        assertEquals("Grant access", missingSms.subLabel)
        assertEquals(SmsTileAction.REQUEST_SMS, missingSms.action)

        val contactsOnly = resolveSmsTileUiState(base.copy(contactsPermissionGranted = true))
        assertFalse(contactsOnly.isOn)
        assertEquals("Off", contactsOnly.badgeText)
        assertEquals("Grant access", contactsOnly.subLabel)
        assertEquals(SmsTileAction.REQUEST_SMS, contactsOnly.action)

        val smsOnly = resolveSmsTileUiState(base.copy(smsPermissionGranted = true))
        assertFalse(smsOnly.isOn)
        assertEquals("Grant", smsOnly.badgeText)
        assertEquals("Contacts", smsOnly.subLabel)
        assertEquals(SmsTileAction.REQUEST_CONTACTS, smsOnly.action)

        val both = resolveSmsTileUiState(
            base.copy(smsPermissionGranted = true, contactsPermissionGranted = true),
        )
        assertTrue(both.isOn)
        assertEquals("On", both.badgeText)
        assertEquals("Texts & names", both.subLabel)
        assertEquals(SmsTileAction.NONE, both.action)
    }

    @Test
    fun useLightSystemBarsMatchesThemeContrast() {
        assertTrue(useLightSystemBars(darkTheme = false))
        assertFalse(useLightSystemBars(darkTheme = true))
    }

    @Test
    fun shouldRestartConnectionLoopRestartsOnForceReconnectEvenWhenConnected() {
        assertFalse(
            ConnectionForegroundService.shouldRestartConnectionLoop(
                action = ConnectionForegroundService.ACTION_START,
                forceReconnect = false,
                currentState = ConnectionState.Connected("Helel"),
            ),
        )
        assertTrue(
            ConnectionForegroundService.shouldRestartConnectionLoop(
                action = ConnectionForegroundService.ACTION_START,
                forceReconnect = true,
                currentState = ConnectionState.Connected("Helel"),
            ),
        )
        assertTrue(
            ConnectionForegroundService.shouldRestartConnectionLoop(
                action = ConnectionForegroundService.ACTION_START,
                forceReconnect = false,
                currentState = ConnectionState.Disconnected,
            ),
        )
        assertFalse(
            ConnectionForegroundService.shouldRestartConnectionLoop(
                action = null,
                forceReconnect = true,
                currentState = ConnectionState.Connected("Helel"),
            ),
        )
    }
}
