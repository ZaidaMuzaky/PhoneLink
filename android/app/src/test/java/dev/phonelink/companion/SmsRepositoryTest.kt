package dev.phonelink.companion

import dev.phonelink.companion.protocol.Phase3Plan1Limits
import dev.phonelink.companion.protocol.SmsMessagePayload
import dev.phonelink.companion.sms.DeliveryCleanupScheduler
import dev.phonelink.companion.sms.KeyedRow
import dev.phonelink.companion.sms.MultipartEvent
import dev.phonelink.companion.sms.MultipartSendTracker
import dev.phonelink.companion.sms.ParsedSmsCursor
import dev.phonelink.companion.sms.RawContactRow
import dev.phonelink.companion.sms.SmsCursor
import dev.phonelink.companion.sms.SmsErrorCodes
import dev.phonelink.companion.sms.decodeMessageTieBreaker
import dev.phonelink.companion.sms.encodeMessageTieBreaker
import dev.phonelink.companion.sms.extractObservedThreadId
import dev.phonelink.companion.sms.filterAndDeduplicateContacts
import dev.phonelink.companion.sms.formatMessageId
import dev.phonelink.companion.sms.isValidSmsAddress
import dev.phonelink.companion.sms.mapSmsErrorCode
import dev.phonelink.companion.sms.matchesKeysetCursor
import dev.phonelink.companion.sms.paginateKeyedDescending
import dev.phonelink.companion.sms.resolveGroupMmsRecipients
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SmsRepositoryTest {

    @Test
    fun smsCursorRoundTripAndZeroValues() {
        val formatted = SmsCursor.format(timestampMs = 1733068795000L, id = 42L)
        assertEquals("1733068795000:42", formatted)
        assertEquals(ParsedSmsCursor(1733068795000L, 42L), SmsCursor.parse(formatted))

        val zeroFormatted = SmsCursor.format(timestampMs = 0L, id = 0L)
        assertEquals("0:0", zeroFormatted)
        assertEquals(ParsedSmsCursor(0L, 0L), SmsCursor.parse(zeroFormatted))

        val maxFormatted = SmsCursor.format(timestampMs = Long.MAX_VALUE, id = Long.MAX_VALUE)
        assertEquals(ParsedSmsCursor(Long.MAX_VALUE, Long.MAX_VALUE), SmsCursor.parse(maxFormatted))
    }

    @Test(expected = IllegalArgumentException::class)
    fun smsCursorFormatRejectsNegativeTimestamp() {
        SmsCursor.format(-1L, 10L)
    }

    @Test(expected = IllegalArgumentException::class)
    fun smsCursorFormatRejectsNegativeId() {
        SmsCursor.format(10L, -1L)
    }

    @Test
    fun smsCursorParseRejectsMalformedAndOverflowInputs() {
        val invalid = listOf(
            "",
            " ",
            "123",
            "123:",
            ":456",
            ":",
            "123:456:789",
            "-1:42",
            "42:-1",
            "+1:42",
            "1:+42",
            " 123:456",
            "123:456 ",
            "123:456\n",
            "abc:456",
            "123:def",
            "9223372036854775808:1",
            "1:9223372036854775808",
            "١٢٣:٤٥٦",
        )
        for (raw in invalid) {
            assertNull("Expected null for malformed cursor '$raw'", SmsCursor.parse(raw))
        }
    }

    @Test
    fun bijectiveSmsAndMmsTieBreakerPreventsEqualTimestampCollisions() {
        val smsTie = encodeMessageTieBreaker(isMms = false, rowId = 10L)
        val mmsTie = encodeMessageTieBreaker(isMms = true, rowId = 10L)

        assertEquals(20L, smsTie)
        assertEquals(21L, mmsTie)
        assertEquals(false to 10L, decodeMessageTieBreaker(smsTie))
        assertEquals(true to 10L, decodeMessageTieBreaker(mmsTie))
        assertEquals("sms:10", formatMessageId(isMms = false, rowId = 10L))
        assertEquals("mms:10", formatMessageId(isMms = true, rowId = 10L))

        val rows = listOf(
            KeyedRow(5000L, encodeMessageTieBreaker(false, 10L), sampleMessage("sms:10", 5000L, false)),
            KeyedRow(5000L, encodeMessageTieBreaker(true, 10L), sampleMessage("mms:10", 5000L, true)),
            KeyedRow(5000L, encodeMessageTieBreaker(false, 9L), sampleMessage("sms:9", 5000L, false)),
        )

        val (page1, nextCursor1, hasMore1) = paginateKeyedDescending(
            rows = rows,
            limit = 2,
            cursor = null,
            reverseResult = true,
        )
        assertTrue(hasMore1)
        assertEquals(listOf("sms:10", "mms:10"), page1.map { it.msgId })
        assertEquals("5000:20", nextCursor1)
        assertTrue(Phase3Plan1Limits.isValidSmsCursor(nextCursor1))

        val cursor1 = SmsCursor.parse(nextCursor1)
        assertTrue(matchesKeysetCursor(5000L, encodeMessageTieBreaker(false, 9L), cursor1))
        assertFalse(matchesKeysetCursor(5000L, encodeMessageTieBreaker(false, 10L), cursor1))
        assertFalse(matchesKeysetCursor(5000L, encodeMessageTieBreaker(true, 10L), cursor1))

        val (page2, nextCursor2, hasMore2) = paginateKeyedDescending(
            rows = rows,
            limit = 2,
            cursor = cursor1,
            reverseResult = true,
        )
        assertFalse(hasMore2)
        assertEquals("", nextCursor2)
        assertEquals(listOf("sms:9"), page2.map { it.msgId })
    }

    @Test
    fun groupMmsRecipientResolutionDeduplicatesAndFiltersPlaceholder() {
        val single = resolveGroupMmsRecipients(
            rawAddresses = listOf("insert-address-token", "+15551234567", "555-123-4567"),
            ownNumbers = emptySet(),
            displayNameLookup = { addr -> if (addr.contains("5551234567")) "Alice" else "" },
        )
        assertFalse(single.isGroup)
        assertEquals("+15551234567", single.addressJoined)
        assertEquals("Alice", single.displayNameJoined)

        val group = resolveGroupMmsRecipients(
            rawAddresses = listOf("insert-address-token", "+15551234567", "+15559876543", "+15550001111"),
            ownNumbers = setOf("+15550001111"),
            displayNameLookup = { addr ->
                when {
                    addr.contains("5551234567") -> "Alice"
                    addr.contains("5559876543") -> "Bob"
                    else -> ""
                }
            },
        )
        assertTrue(group.isGroup)
        assertEquals("+15551234567,+15559876543", group.addressJoined)
        assertEquals("Alice, Bob", group.displayNameJoined)

        val mixedGroup = resolveGroupMmsRecipients(
            rawAddresses = listOf("insert-address-token", "+15551234567", "+15559998888"),
            ownNumbers = emptySet(),
            displayNameLookup = { addr -> if (addr.contains("5551234567")) "Alice" else "" },
        )
        assertTrue(mixedGroup.isGroup)
        assertEquals("+15551234567,+15559998888", mixedGroup.addressJoined)
        assertEquals("Alice, +15559998888", mixedGroup.displayNameJoined)

        val singleUnknown = resolveGroupMmsRecipients(
            rawAddresses = listOf("+15559998888"),
            ownNumbers = emptySet(),
            displayNameLookup = { "" },
        )
        assertFalse(singleUnknown.isGroup)
        assertEquals("+15559998888", singleUnknown.addressJoined)
        assertEquals("", singleUnknown.displayNameJoined)
    }

    @Test
    fun extractObservedThreadIdOnlyAcceptsConversationsSegment() {
        assertEquals("42", extractObservedThreadId(listOf("conversations", "42")))
        assertEquals("7", extractObservedThreadId(listOf("mms-sms", "conversations", "7")))
        assertEquals("", extractObservedThreadId(listOf("45")))
        assertEquals("", extractObservedThreadId(listOf("sms", "45")))
        assertEquals("", extractObservedThreadId(listOf("mms", "99")))
        assertEquals("", extractObservedThreadId(listOf("conversations", "abc")))
        assertEquals("", extractObservedThreadId(listOf("conversations")))
        assertEquals("", extractObservedThreadId(emptyList()))
        assertEquals("", extractObservedThreadId(null))
    }

    @Test
    fun deliveryCleanupSchedulerFiresOnceAndHonorsCancel() {
        var scheduledAction: (() -> Unit)? = null
        var scheduledDelay = -1L
        var cancelledCount = 0
        var timeoutFiredCount = 0

        val scheduler = DeliveryCleanupScheduler(
            timeoutMs = 300_000L,
            schedule = { delayMs, action ->
                scheduledDelay = delayMs
                scheduledAction = action
                { cancelledCount++ }
            },
        )
        scheduler.start { timeoutFiredCount++ }
        assertEquals(300_000L, scheduledDelay)
        assertEquals(0, timeoutFiredCount)

        scheduledAction!!.invoke()
        scheduledAction!!.invoke()
        assertEquals(1, timeoutFiredCount)

        var cancelledAction: (() -> Unit)? = null
        var cancelledTimeoutFired = 0
        val cancelledScheduler = DeliveryCleanupScheduler(
            timeoutMs = 300_000L,
            schedule = { _, action ->
                cancelledAction = action
                { cancelledCount++ }
            },
        )
        cancelledScheduler.start { cancelledTimeoutFired++ }
        cancelledScheduler.cancel()
        assertEquals(1, cancelledCount)
        cancelledAction!!.invoke()
        assertEquals(0, cancelledTimeoutFired)
    }

    @Test
    fun filterAndDeduplicateContactsMatchesCaseInsensitivelyAndByDigits() {
        val rows = listOf(
            RawContactRow("c-1", "Alice", "+1 (555) 123-4567", "Mobile"),
            RawContactRow("c-1", "Alice", "555-123-4567", "Mobile"),
            RawContactRow("c-2", "Bob", "+1 555 987 6543", "Work"),
            RawContactRow("c-3", "alice work", "+1 555 222 3333", "Work"),
        )

        val byName = filterAndDeduplicateContacts(rows, query = "ALICE", limit = 20)
        assertEquals(listOf("c-1", "c-3"), byName.map { it.contactId })

        val byDigits = filterAndDeduplicateContacts(rows, query = "555987", limit = 20)
        assertEquals(listOf("c-2"), byDigits.map { it.contactId })

        val limited = filterAndDeduplicateContacts(rows, query = "", limit = 2)
        assertEquals(2, limited.size)
    }

    @Test
    fun multipartSendTrackerEmitsSentThenDeliveredOnceAllPartsSucceed() {
        val tracker = MultipartSendTracker(partCount = 2)

        assertNull(tracker.recordSentPart(SmsErrorCodes.RESULT_OK))
        assertEquals(MultipartEvent("sent", ""), tracker.recordSentPart(SmsErrorCodes.RESULT_OK))
        assertNull(tracker.recordSentPart(SmsErrorCodes.RESULT_OK))

        assertNull(tracker.recordDeliveredPart(SmsErrorCodes.RESULT_OK))
        assertEquals(MultipartEvent("delivered", ""), tracker.recordDeliveredPart(SmsErrorCodes.RESULT_OK))
        assertNull(tracker.recordDeliveredPart(SmsErrorCodes.RESULT_OK))
        assertTrue(tracker.isComplete)
    }

    @Test
    fun multipartSendTrackerMapsFailureAndSuppressesDelivered() {
        val tracker = MultipartSendTracker(partCount = 2)

        assertNull(tracker.recordSentPart(SmsErrorCodes.RESULT_OK))
        assertEquals(
            MultipartEvent("failed", "no_service"),
            tracker.recordSentPart(SmsErrorCodes.RESULT_ERROR_NO_SERVICE),
        )
        assertNull(tracker.recordDeliveredPart(SmsErrorCodes.RESULT_OK))
        assertTrue(tracker.isComplete)

        assertEquals("no_service", mapSmsErrorCode(SmsErrorCodes.RESULT_ERROR_NO_SERVICE))
        assertEquals("radio_off", mapSmsErrorCode(SmsErrorCodes.RESULT_ERROR_RADIO_OFF))
        assertEquals("send_error", mapSmsErrorCode(SmsErrorCodes.RESULT_ERROR_GENERIC_FAILURE))
    }

    @Test
    fun isValidSmsAddressRejectsBlankAndInvalidStrings() {
        assertTrue(isValidSmsAddress("+1 (555) 123-4567"))
        assertTrue(isValidSmsAddress("12345"))
        assertFalse(isValidSmsAddress(""))
        assertFalse(isValidSmsAddress("   "))
        assertFalse(isValidSmsAddress("+1555\n1234"))
        assertFalse(isValidSmsAddress("no-digits-here"))
    }

    private fun sampleMessage(msgId: String, timestampMs: Long, isMms: Boolean): SmsMessagePayload =
        SmsMessagePayload(
            msgId = msgId,
            threadId = "1",
            direction = "incoming",
            body = if (isMms) Phase3Plan1Limits.MMS_PLACEHOLDER_TEXT else "hello",
            timestampMs = timestampMs,
            isMms = isMms,
            status = "received",
            subId = 1,
        )
}
