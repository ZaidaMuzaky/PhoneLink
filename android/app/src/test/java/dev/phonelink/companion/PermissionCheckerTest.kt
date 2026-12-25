package dev.phonelink.companion

import dev.phonelink.companion.ui.OnboardingStatus
import dev.phonelink.companion.ui.OnboardingStep
import dev.phonelink.companion.ui.PermissionChecker
import dev.phonelink.companion.ui.PhotoPermissionState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PermissionCheckerTest {

    @Test
    fun notReadyForPhase1PairingWhenPostNotificationsDenied() {
        val status = OnboardingStatus(
            postNotifications = false,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = false,
            notificationAccess = true,
            accessibilityEnabled = true,
        )

        assertFalse(status.isReadyForPhase1Pairing())
        assertEquals(
            listOf(
                OnboardingStep.POST_NOTIFICATIONS,
                OnboardingStep.PAIR_DESKTOP,
            ),
            status.missingSteps(),
        )
    }

    @Test
    fun readyForPhase1PairingWhenOnlyPostNotificationsGranted() {
        val status = OnboardingStatus(
            postNotifications = true,
            dndAccess = false,
            batteryUnrestricted = false,
            paired = false,
            notificationAccess = false,
            accessibilityEnabled = false,
        )

        assertTrue(status.isReadyForPhase1Pairing())
        assertEquals(
            listOf(
                OnboardingStep.NOTIFICATION_ACCESS,
                OnboardingStep.DND_ACCESS,
                OnboardingStep.ACCESSIBILITY_SERVICE,
                OnboardingStep.BATTERY_UNRESTRICTED,
                OnboardingStep.PAIR_DESKTOP,
            ),
            status.missingSteps(),
        )
    }

    @Test
    fun missingNotificationAccessAppearsInMissingStepsAndDoesNotBlockPairing() {
        val status = OnboardingStatus(
            postNotifications = true,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = true,
            accessibilityEnabled = true,
        )

        assertFalse(status.notificationAccess)
        assertTrue(status.isReadyForPhase1Pairing())
        assertEquals(
            listOf(OnboardingStep.NOTIFICATION_ACCESS),
            status.missingSteps(),
        )
    }

    @Test
    fun missingAccessibilityServiceAppearsInMissingStepsAndDoesNotBlockPairing() {
        val status = OnboardingStatus(
            postNotifications = true,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = true,
            notificationAccess = true,
        )

        assertFalse(status.accessibilityEnabled)
        assertTrue(status.isReadyForPhase1Pairing())
        assertEquals(
            listOf(OnboardingStep.ACCESSIBILITY_SERVICE),
            status.missingSteps(),
        )
    }

    @Test
    fun missingStepsReturnsExactOrderWhenAllMissing() {
        val status = OnboardingStatus(
            postNotifications = false,
            dndAccess = false,
            batteryUnrestricted = false,
            paired = false,
            notificationAccess = false,
            accessibilityEnabled = false,
        )

        assertFalse(status.isReadyForPhase1Pairing())
        assertEquals(
            listOf(
                OnboardingStep.POST_NOTIFICATIONS,
                OnboardingStep.NOTIFICATION_ACCESS,
                OnboardingStep.DND_ACCESS,
                OnboardingStep.ACCESSIBILITY_SERVICE,
                OnboardingStep.BATTERY_UNRESTRICTED,
                OnboardingStep.PAIR_DESKTOP,
            ),
            status.missingSteps(),
        )
    }

    @Test
    fun missingStepsIsEmptyWhenAllComplete() {
        val status = OnboardingStatus(
            postNotifications = true,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = true,
            notificationAccess = true,
            accessibilityEnabled = true,
        )

        assertTrue(status.isReadyForPhase1Pairing())
        assertTrue(status.missingSteps().isEmpty())
        assertEquals(PhotoPermissionState.DENIED, status.photoPermissionState)
    }

    @Test
    fun resolvePhotoPermissionStateApi34Plus() {
        assertEquals(
            PhotoPermissionState.GRANTED_ALL,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 34,
                hasReadMediaImages = true,
                hasVisualUserSelected = false,
                hasReadExternalStorage = false,
            ),
        )
        assertEquals(
            PhotoPermissionState.GRANTED_ALL,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 35,
                hasReadMediaImages = true,
                hasVisualUserSelected = true,
                hasReadExternalStorage = false,
            ),
        )
        assertEquals(
            PhotoPermissionState.GRANTED_SELECTED,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 34,
                hasReadMediaImages = false,
                hasVisualUserSelected = true,
                hasReadExternalStorage = false,
            ),
        )
        assertEquals(
            PhotoPermissionState.DENIED,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 34,
                hasReadMediaImages = false,
                hasVisualUserSelected = false,
                hasReadExternalStorage = true,
            ),
        )
    }

    @Test
    fun resolvePhotoPermissionStateApi33() {
        assertEquals(
            PhotoPermissionState.GRANTED_ALL,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 33,
                hasReadMediaImages = true,
                hasVisualUserSelected = false,
                hasReadExternalStorage = false,
            ),
        )
        assertEquals(
            PhotoPermissionState.DENIED,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 33,
                hasReadMediaImages = false,
                hasVisualUserSelected = true,
                hasReadExternalStorage = true,
            ),
        )
    }

    @Test
    fun resolvePhotoPermissionStateApi31And32() {
        assertEquals(
            PhotoPermissionState.GRANTED_ALL,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 31,
                hasReadMediaImages = false,
                hasVisualUserSelected = false,
                hasReadExternalStorage = true,
            ),
        )
        assertEquals(
            PhotoPermissionState.GRANTED_ALL,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 32,
                hasReadMediaImages = false,
                hasVisualUserSelected = false,
                hasReadExternalStorage = true,
            ),
        )
        assertEquals(
            PhotoPermissionState.DENIED,
            PermissionChecker.resolvePhotoPermissionState(
                sdkInt = 32,
                hasReadMediaImages = true,
                hasVisualUserSelected = true,
                hasReadExternalStorage = false,
            ),
        )
    }

    @Test
    fun shouldNotifyPhotoPermissionChangeDetectsTransitionsOnly() {
        assertTrue(
            PermissionChecker.shouldNotifyPhotoPermissionChange(
                previous = PhotoPermissionState.DENIED,
                current = PhotoPermissionState.GRANTED_SELECTED,
            ),
        )
        assertTrue(
            PermissionChecker.shouldNotifyPhotoPermissionChange(
                previous = PhotoPermissionState.GRANTED_SELECTED,
                current = PhotoPermissionState.GRANTED_ALL,
            ),
        )
        assertTrue(
            PermissionChecker.shouldNotifyPhotoPermissionChange(
                previous = PhotoPermissionState.GRANTED_ALL,
                current = PhotoPermissionState.DENIED,
            ),
        )
        assertFalse(
            PermissionChecker.shouldNotifyPhotoPermissionChange(
                previous = PhotoPermissionState.GRANTED_ALL,
                current = PhotoPermissionState.GRANTED_ALL,
            ),
        )
        assertFalse(
            PermissionChecker.shouldNotifyPhotoPermissionChange(
                previous = PhotoPermissionState.GRANTED_SELECTED,
                current = PhotoPermissionState.GRANTED_SELECTED,
            ),
        )
    }

    @Test
    fun shouldNotifySmsPermissionChangeDetectsTransitionsOnly() {
        assertTrue(PermissionChecker.shouldNotifySmsPermissionChange(previous = false, current = true))
        assertTrue(PermissionChecker.shouldNotifySmsPermissionChange(previous = true, current = false))
        assertFalse(PermissionChecker.shouldNotifySmsPermissionChange(previous = true, current = true))
        assertFalse(PermissionChecker.shouldNotifySmsPermissionChange(previous = false, current = false))

        val status = OnboardingStatus(
            postNotifications = true,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = true,
            notificationAccess = true,
            accessibilityEnabled = true,
        )
        assertFalse(status.smsPermissionGranted)
        assertFalse(status.contactsPermissionGranted)
        assertTrue(status.missingSteps().isEmpty())
    }

    @Test
    fun shouldNotifyCallsPermissionChangeDetectsTransitionsAndKeepsMissingStepsUnchanged() {
        assertTrue(PermissionChecker.shouldNotifyCallsPermissionChange(previous = false, current = true))
        assertTrue(PermissionChecker.shouldNotifyCallsPermissionChange(previous = true, current = false))
        assertFalse(PermissionChecker.shouldNotifyCallsPermissionChange(previous = true, current = true))
        assertFalse(PermissionChecker.shouldNotifyCallsPermissionChange(previous = false, current = false))

        val status = OnboardingStatus(
            postNotifications = true,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = true,
            notificationAccess = true,
            accessibilityEnabled = true,
        )
        assertFalse(status.callsPermissionGranted)
        assertFalse(status.phoneStatePermissionGranted)
        assertTrue(status.missingSteps().isEmpty())
    }
}
