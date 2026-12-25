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

    @Test
    fun isXiaomiManufacturerMatchesXiaomiRedmiPocoNullSafeAndTrimmed() {
        assertTrue(PermissionChecker.isXiaomiManufacturer("Xiaomi", "Xiaomi"))
        assertTrue(PermissionChecker.isXiaomiManufacturer("Redmi", null))
        assertTrue(PermissionChecker.isXiaomiManufacturer(null, "POCO"))
        assertTrue(PermissionChecker.isXiaomiManufacturer("  xIaOmI  ", "other"))
        assertTrue(PermissionChecker.isXiaomiManufacturer("unknown", "  ReDmI\t"))
        assertTrue(PermissionChecker.isXiaomiManufacturer("OnePlus", "poco"))

        assertFalse(PermissionChecker.isXiaomiManufacturer("Google", "google"))
        assertFalse(PermissionChecker.isXiaomiManufacturer("Samsung", "samsung"))
        assertFalse(PermissionChecker.isXiaomiManufacturer(null, null))
        assertFalse(PermissionChecker.isXiaomiManufacturer("   ", ""))
        assertFalse(PermissionChecker.isXiaomiManufacturer("Xiaomi Corp", "other"))
    }

    @Test
    fun hasAnyRestrictedPermissionDetectsEachOfTheFourRestrictedFlags() {
        val base = OnboardingStatus(
            postNotifications = false,
            dndAccess = false,
            batteryUnrestricted = false,
            paired = false,
            notificationAccess = false,
            accessibilityEnabled = false,
            photoPermissionState = PhotoPermissionState.DENIED,
            smsPermissionGranted = false,
            contactsPermissionGranted = false,
            callsPermissionGranted = false,
            phoneStatePermissionGranted = false,
        )
        assertFalse(PermissionChecker.hasAnyRestrictedPermission(base))

        // Non-restricted flags alone must not trigger true
        val nonRestrictedOnly = base.copy(
            postNotifications = true,
            dndAccess = true,
            batteryUnrestricted = true,
            paired = true,
            photoPermissionState = PhotoPermissionState.GRANTED_ALL,
            contactsPermissionGranted = true,
            phoneStatePermissionGranted = true,
        )
        assertFalse(PermissionChecker.hasAnyRestrictedPermission(nonRestrictedOnly))

        assertTrue(PermissionChecker.hasAnyRestrictedPermission(base.copy(notificationAccess = true)))
        assertTrue(PermissionChecker.hasAnyRestrictedPermission(base.copy(accessibilityEnabled = true)))
        assertTrue(PermissionChecker.hasAnyRestrictedPermission(base.copy(smsPermissionGranted = true)))
        assertTrue(PermissionChecker.hasAnyRestrictedPermission(base.copy(callsPermissionGranted = true)))
    }

    @Test
    fun activeFeatureCountCountsZeroPartialAndSix() {
        val empty = OnboardingStatus(
            postNotifications = false,
            dndAccess = false,
            batteryUnrestricted = false,
            paired = false,
            notificationAccess = false,
            accessibilityEnabled = false,
            photoPermissionState = PhotoPermissionState.DENIED,
            smsPermissionGranted = false,
            callsPermissionGranted = false,
        )
        assertEquals(0, PermissionChecker.activeFeatureCount(empty))

        // Non-counted flags do not affect activeFeatureCount
        assertEquals(
            0,
            PermissionChecker.activeFeatureCount(
                empty.copy(
                    postNotifications = true,
                    batteryUnrestricted = true,
                    paired = true,
                    contactsPermissionGranted = true,
                    phoneStatePermissionGranted = true,
                ),
            ),
        )

        val partialSelected = empty.copy(
            notificationAccess = true,
            photoPermissionState = PhotoPermissionState.GRANTED_SELECTED,
            smsPermissionGranted = true,
        )
        assertEquals(3, PermissionChecker.activeFeatureCount(partialSelected))

        val allSix = OnboardingStatus(
            postNotifications = false,
            dndAccess = true,
            batteryUnrestricted = false,
            paired = false,
            notificationAccess = true,
            accessibilityEnabled = true,
            photoPermissionState = PhotoPermissionState.GRANTED_ALL,
            smsPermissionGranted = true,
            callsPermissionGranted = true,
        )
        assertEquals(6, PermissionChecker.activeFeatureCount(allSix))
    }
}
