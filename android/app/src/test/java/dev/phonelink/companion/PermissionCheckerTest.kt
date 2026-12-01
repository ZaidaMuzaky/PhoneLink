package dev.phonelink.companion

import dev.phonelink.companion.ui.OnboardingStatus
import dev.phonelink.companion.ui.OnboardingStep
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
        )

        assertTrue(status.isReadyForPhase1Pairing())
        assertEquals(
            listOf(
                OnboardingStep.DND_ACCESS,
                OnboardingStep.BATTERY_UNRESTRICTED,
                OnboardingStep.PAIR_DESKTOP,
            ),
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
        )

        assertFalse(status.isReadyForPhase1Pairing())
        assertEquals(
            listOf(
                OnboardingStep.POST_NOTIFICATIONS,
                OnboardingStep.DND_ACCESS,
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
        )

        assertTrue(status.isReadyForPhase1Pairing())
        assertTrue(status.missingSteps().isEmpty())
    }
}
