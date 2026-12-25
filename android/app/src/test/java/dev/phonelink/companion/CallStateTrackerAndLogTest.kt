package dev.phonelink.companion

import dev.phonelink.companion.calls.CallCursor
import dev.phonelink.companion.calls.CallLogRow
import dev.phonelink.companion.calls.CallStateTracker
import dev.phonelink.companion.calls.ParsedCallCursor
import dev.phonelink.companion.calls.checkCallActionPrecondition
import dev.phonelink.companion.calls.mapAndroidCallType
import dev.phonelink.companion.calls.paginateCallLogRows
import dev.phonelink.companion.calls.resolveSubId
import dev.phonelink.companion.protocol.CallLogEntryPayload
import dev.phonelink.companion.protocol.CallStatePayload
import dev.phonelink.companion.protocol.Phase3Plan2Limits
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CallStateTrackerAndLogTest {

    private fun sampleEntry(
        id: Long,
        timestampMs: Long,
        callType: String = "incoming",
    ): CallLogEntryPayload = CallLogEntryPayload(
        entryId = id.toString(),
        number = "+1555000%04d".format(id),
        displayName = "Caller $id",
        callType = callType,
        timestampMs = timestampMs,
        durationSec = if (callType == "missed") 0L else 42L,
        subId = 1,
    )

    @Test
    fun callCursorRoundTripAndZeroAndMaxValues() {
        val formatted = CallCursor.format(timestampMs = 1_733_068_700_000L, id = 201L)
        assertEquals("1733068700000:201", formatted)
        assertEquals(ParsedCallCursor(1_733_068_700_000L, 201L), CallCursor.parse(formatted))

        assertEquals("0:0", CallCursor.format(0L, 0L))
        assertEquals(ParsedCallCursor(0L, 0L), CallCursor.parse("0:0"))

        val maxFormatted = CallCursor.format(Long.MAX_VALUE, Long.MAX_VALUE)
        assertEquals(ParsedCallCursor(Long.MAX_VALUE, Long.MAX_VALUE), CallCursor.parse(maxFormatted))
    }

    @Test(expected = IllegalArgumentException::class)
    fun callCursorFormatRejectsNegativeTimestamp() {
        CallCursor.format(-1L, 5L)
    }

    @Test(expected = IllegalArgumentException::class)
    fun callCursorFormatRejectsNegativeId() {
        CallCursor.format(100L, -1L)
    }

    @Test
    fun callCursorParseRejectsMalformedAndOverflowInputs() {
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
            assertNull("Expected null for malformed cursor '$raw'", CallCursor.parse(raw))
        }
    }

    @Test
    fun mapAndroidCallTypeCoversAllKnownAndUnknownTypes() {
        assertEquals("incoming", mapAndroidCallType(1))
        assertEquals("outgoing", mapAndroidCallType(2))
        assertEquals("missed", mapAndroidCallType(3))
        assertEquals("voicemail", mapAndroidCallType(4))
        assertEquals("rejected", mapAndroidCallType(5))
        assertEquals("blocked", mapAndroidCallType(6))
        assertEquals("unknown", mapAndroidCallType(7))
        assertEquals("unknown", mapAndroidCallType(99))
        assertEquals("unknown", mapAndroidCallType(-1))
    }

    @Test
    fun paginateCallLogRowsHandlesEqualTimestampBurstPagination() {
        val rows = listOf(
            CallLogRow(id = 10L, timestampMs = 5_000L, entry = sampleEntry(10L, 5_000L)),
            CallLogRow(id = 12L, timestampMs = 5_000L, entry = sampleEntry(12L, 5_000L)),
            CallLogRow(id = 11L, timestampMs = 5_000L, entry = sampleEntry(11L, 5_000L, "missed")),
            CallLogRow(id = 99L, timestampMs = 4_000L, entry = sampleEntry(99L, 4_000L, "outgoing")),
        )

        val (page1, nextCursor1, hasMore1) = paginateCallLogRows(rows, limit = 2, cursor = null)
        assertTrue(hasMore1)
        assertEquals(listOf("12", "11"), page1.map { it.entryId })
        assertEquals("5000:11", nextCursor1)
        assertTrue(Phase3Plan2Limits.isValidCallCursor(nextCursor1))

        val (page2, nextCursor2, hasMore2) = paginateCallLogRows(
            rows = rows,
            limit = 2,
            cursor = CallCursor.parse(nextCursor1),
        )
        assertFalse(hasMore2)
        assertEquals("", nextCursor2)
        assertEquals(listOf("10", "99"), page2.map { it.entryId })
    }

    @Test
    fun trackerMergesNullThenNumberAndNumberThenNullRingingBroadcasts() {
        var now = 10_000L
        val tracker = CallStateTracker(clock = { now })

        // First broadcast arrives with null number (Android 9+ dual broadcast).
        val first = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_RINGING,
            incomingNumber = null,
            displayNameLookup = { "Alice" },
        )
        assertEquals("ringing", first.state)
        assertEquals("incoming", first.direction)
        assertEquals("", first.number)
        assertEquals("", first.displayName)
        assertTrue(first.callId.isNotBlank())
        assertTrue(tracker.isRingingOrActive())

        // Second broadcast arrives with the actual caller number.
        now = 10_150L
        val second = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_RINGING,
            incomingNumber = "+15551234567",
            displayNameLookup = { num -> if (num == "+15551234567") "Alice" else "" },
        )
        assertEquals("ringing", second.state)
        assertEquals(first.callId, second.callId)
        assertEquals(first.startedAtMs, second.startedAtMs)
        assertEquals("+15551234567", second.number)
        assertEquals("Alice", second.displayName)

        // A late null/blank broadcast MUST NOT wipe out the captured number or displayName.
        now = 10_300L
        val third = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_RINGING,
            incomingNumber = "",
            displayNameLookup = { "" },
        )
        assertEquals("+15551234567", third.number)
        assertEquals("Alice", third.displayName)
        assertEquals(first.callId, third.callId)
    }

    @Test
    fun trackerTransitionsRingingToActiveToIdlePreservingCallerInfo() {
        var now = 20_000L
        val tracker = CallStateTracker(clock = { now })

        val ringing = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_RINGING,
            incomingNumber = "+15551234567",
            displayNameLookup = { "Alice" },
        )
        assertEquals("ringing", ringing.state)

        now = 25_000L
        val active = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_OFFHOOK,
            incomingNumber = null,
        )
        assertEquals("active", active.state)
        assertEquals(ringing.callId, active.callId)
        assertEquals("incoming", active.direction)
        assertEquals("+15551234567", active.number)
        assertEquals("Alice", active.displayName)
        assertEquals(25_000L, active.startedAtMs)
        assertTrue(tracker.isRingingOrActive())

        now = 80_000L
        val idle = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_IDLE,
        )
        assertEquals("idle", idle.state)
        assertEquals("", idle.callId)
        assertEquals("", idle.direction)
        assertEquals("", idle.number)
        assertEquals("", idle.displayName)
        assertEquals(0L, idle.startedAtMs)
        assertFalse(tracker.isRingingOrActive())
    }

    @Test
    fun trackerCorrelatesDesktopInitiatedDialWithinWindowAndIgnoresExpiredDial() {
        var now = 100_000L
        val tracker = CallStateTracker(clock = { now })

        val dialing = tracker.recordDesktopDial("+15559876543", "Bob")
        assertEquals("dialing", dialing.state)
        assertEquals("outgoing", dialing.direction)
        assertEquals("+15559876543", dialing.number)
        assertEquals("Bob", dialing.displayName)
        assertTrue(tracker.isRingingOrActive())

        // OFFHOOK within 15s attaches number & displayName to active call.
        now = 104_000L
        val active = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_OFFHOOK,
            incomingNumber = null,
        )
        assertEquals("active", active.state)
        assertEquals(dialing.callId, active.callId)
        assertEquals("outgoing", active.direction)
        assertEquals("+15559876543", active.number)
        assertEquals("Bob", active.displayName)
        assertEquals(104_000L, active.startedAtMs)

        // End call, then simulate a phone-initiated outgoing OFFHOOK without Desktop dial.
        now = 120_000L
        tracker.onTelephonyStateChanged(CallStateTracker.STATE_IDLE)

        now = 125_000L
        val phoneInitiated = tracker.onTelephonyStateChanged(
            telephonyState = CallStateTracker.STATE_OFFHOOK,
            incomingNumber = null,
        )
        assertEquals("active", phoneInitiated.state)
        assertEquals("", phoneInitiated.number)
        assertEquals("", phoneInitiated.displayName)
        assertNotEquals(active.callId, phoneInitiated.callId)

        // Expired Desktop dial (> 15s) MUST NOT attach stale number on a later OFFHOOK.
        tracker.reset()
        now = 200_000L
        tracker.recordDesktopDial("+15550001111", "Carol")
        now = 216_000L
        val afterExpiry = tracker.onTelephonyStateChanged(CallStateTracker.STATE_OFFHOOK, null)
        assertEquals("active", afterExpiry.state)
        assertEquals("", afterExpiry.number)
        assertEquals("", afterExpiry.displayName)

        // Rollback reverts dialing state cleanly when TelecomManager.placeCall throws.
        tracker.reset()
        now = 300_000L
        val failedDial = tracker.recordDesktopDial("+15550002222", "Dave")
        tracker.rollbackDesktopDial(failedDial.callId, CallStatePayload.IDLE)
        assertFalse(tracker.isRingingOrActive())
        assertEquals("idle", tracker.currentState().state)
    }

    @Test
    fun trackerUpdatesMuteAndBtFlagsAndResetClearsAll() {
        var now = 50_000L
        val tracker = CallStateTracker(clock = { now })

        tracker.onTelephonyStateChanged(CallStateTracker.STATE_OFFHOOK, null)
        val updated = tracker.updateMuteAndBt(muted = true, btHfpActive = true)
        assertEquals("active", updated.state)
        assertTrue(updated.muted)
        assertTrue(updated.btHfpActive)
        assertEquals(updated, tracker.currentState())

        val idle = tracker.onTelephonyStateChanged(CallStateTracker.STATE_IDLE)
        assertEquals("idle", idle.state)
        assertFalse(idle.muted)
        assertTrue(idle.btHfpActive)

        val reset = tracker.reset()
        assertEquals(CallStatePayload.IDLE, reset)
        assertFalse(tracker.isRingingOrActive())
    }

    @Test
    fun callActionPreconditionChecksAnswerCallsPermissionBeforeState() {
        for (action in listOf("answer", "decline", "hangup")) {
            val deniedIdle = checkCallActionPrecondition(
                action = action,
                hasAnswerCallsPermission = false,
                currentCallState = "idle",
            )
            assertEquals(false, deniedIdle?.accepted)
            assertEquals("permission_denied", deniedIdle?.reason)
            assertEquals(action, deniedIdle?.action)
        }

        val answerWhenActive = checkCallActionPrecondition(
            action = "answer",
            hasAnswerCallsPermission = true,
            currentCallState = "active",
        )
        assertEquals(false, answerWhenActive?.accepted)
        assertEquals("no_active_call", answerWhenActive?.reason)

        assertNull(
            checkCallActionPrecondition(
                action = "answer",
                hasAnswerCallsPermission = true,
                currentCallState = "ringing",
            ),
        )

        for (action in listOf("decline", "hangup")) {
            val idle = checkCallActionPrecondition(
                action = action,
                hasAnswerCallsPermission = true,
                currentCallState = "idle",
            )
            assertEquals(false, idle?.accepted)
            assertEquals("no_active_call", idle?.reason)

            assertNull(
                checkCallActionPrecondition(
                    action = action,
                    hasAnswerCallsPermission = true,
                    currentCallState = "active",
                ),
            )
            assertNull(
                checkCallActionPrecondition(
                    action = action,
                    hasAnswerCallsPermission = true,
                    currentCallState = "ringing",
                ),
            )
        }
    }

    @Test
    fun resolveSubIdRejectsUnmatchedNumericPhoneAccountIds() {
        val subIdMap = mapOf(
            "1" to 1,
            "8901260123456789012f" to 2,
        )
        assertEquals(1, resolveSubId("1", subIdMap))
        assertEquals(2, resolveSubId("8901260123456789012F", subIdMap))
        assertEquals(2, resolveSubId("prefix-8901260123456789012f-suffix", subIdMap))

        // Numeric non-subscription account IDs not present in subIdMap must return -1.
        assertEquals(-1, resolveSubId("12345", subIdMap))
        assertEquals(-1, resolveSubId("0", subIdMap))
        assertEquals(-1, resolveSubId("99", emptyMap()))
        assertEquals(-1, resolveSubId("   ", subIdMap))
    }
}
