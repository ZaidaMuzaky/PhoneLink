package dev.phonelink.companion

import dev.phonelink.companion.sms.SmsNotificationDeduper
import dev.phonelink.companion.sms.normalizeAddressDigits
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SmsNotificationDeduperTest {

    @Test
    fun matchingSmsIsSuppressedWithinWindow() {
        var now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+1 (555) 123-4567", "Dinner at 7?")
        now = 9_500L

        assertTrue(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "555-123-4567",
                body = "Dinner at 7?",
            ),
        )
    }

    @Test
    fun matchingSmsWithContactNameTitleIsSuppressed() {
        val now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "On my way!")

        assertTrue(
            deduper.shouldSuppressNotification(
                packageName = "com.android.mms",
                defaultSmsPackage = "com.android.mms",
                title = "Alice",
                body = "On my way!",
            ),
        )
    }

    @Test
    fun expiredSmsIsNotSuppressed() {
        var now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "Late alert")
        now = 11_000L

        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "+15551234567",
                body = "Late alert",
            ),
        )
    }

    @Test
    fun unmatchedRcsFromDefaultSmsPackageIsNotSuppressed() {
        val now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "SMS body")

        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "Alice",
                body = "Unmatched RCS message",
            ),
        )
    }

    @Test
    fun unmatchedMmsWithBlankBodyIsNotSuppressed() {
        val now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "SMS body")

        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "+15551234567",
                body = "",
            ),
        )
    }

    @Test
    fun nonDefaultAppIsNotSuppressed() {
        val now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "Verification code 1234")

        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.whatsapp",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "+15551234567",
                body = "Verification code 1234",
            ),
        )
        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = null,
                title = "+15551234567",
                body = "Verification code 1234",
            ),
        )
    }

    @Test
    fun differentSenderWithSameBodyIsNotSuppressed() {
        val now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "OK")

        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "+15559876543",
                body = "OK",
            ),
        )
    }

    @Test
    fun consumedMatchDoesNotSuppressSecondIdenticalAlert() {
        val now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "Ping")

        assertTrue(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "+15551234567",
                body = "Ping",
            ),
        )
        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "+15551234567",
                body = "Ping",
            ),
        )
    }

    @Test
    fun clearRemovesPendingEntries() {
        val now = 1_000L
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { now })

        deduper.recordIncomingSms("+15551234567", "Hello")
        deduper.clear()

        assertFalse(
            deduper.shouldSuppressNotification(
                packageName = "com.google.android.apps.messaging",
                defaultSmsPackage = "com.google.android.apps.messaging",
                title = "+15551234567",
                body = "Hello",
            ),
        )
    }

    @Test
    fun normalizeAddressDigitsExtractsTrailingTenDigits() {
        assertEquals("5551234567", normalizeAddressDigits("+1 (555) 123-4567"))
        assertEquals("5551234567", normalizeAddressDigits("555-123-4567"))
        assertEquals("12345", normalizeAddressDigits("12345"))
        assertEquals("", normalizeAddressDigits("Alice"))
    }
}
