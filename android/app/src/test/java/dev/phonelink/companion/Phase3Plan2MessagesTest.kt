package dev.phonelink.companion

import dev.phonelink.companion.protocol.CallActionPayload
import dev.phonelink.companion.protocol.CallActionResultPayload
import dev.phonelink.companion.protocol.CallLogEntryPayload
import dev.phonelink.companion.protocol.CallLogRequestPayload
import dev.phonelink.companion.protocol.CallLogResponsePayload
import dev.phonelink.companion.protocol.CallStatePayload
import dev.phonelink.companion.protocol.CallsChangedPayload
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Phase3Plan2Limits
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.makeHello
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream

class Phase3Plan2MessagesTest {

    private fun loadVectorsText(): String {
        val stream = javaClass.classLoader?.getResourceAsStream("control_frames.json")
        assertNotNull("control_frames.json must be on test classpath", stream)
        return stream!!.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    private fun ByteArray.toLowerHex(): String =
        joinToString(separator = "") { b -> "%02x".format(b.toInt() and 0xFF) }

    private fun String.hexToBytes(): ByteArray =
        ByteArray(length / 2) { index ->
            substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }

    @Test
    fun messageTypesConstantsAndHelloCapabilityMatchPhase3Plan2() {
        assertEquals("call_state", MessageTypes.CALL_STATE)
        assertEquals("call_action", MessageTypes.CALL_ACTION)
        assertEquals("call_action_result", MessageTypes.CALL_ACTION_RESULT)
        assertEquals("call_log_request", MessageTypes.CALL_LOG_REQUEST)
        assertEquals("call_log_response", MessageTypes.CALL_LOG_RESPONSE)
        assertEquals("calls_changed", MessageTypes.CALLS_CHANGED)

        assertEquals(128, Phase3Plan2Limits.CALL_ID_MAX_CHARS)
        assertEquals(64, Phase3Plan2Limits.CALL_NUMBER_MAX_CHARS)
        assertEquals(1, Phase3Plan2Limits.CALL_LOG_LIMIT_MIN)
        assertEquals(100, Phase3Plan2Limits.CALL_LOG_LIMIT_MAX)
        assertEquals(setOf("idle", "ringing", "dialing", "active"), Phase3Plan2Limits.STATES)
        assertEquals(setOf("", "incoming", "outgoing"), Phase3Plan2Limits.DIRECTIONS)
        assertEquals(
            setOf("answer", "decline", "hangup", "mute", "unmute", "dial", "dtmf"),
            Phase3Plan2Limits.ACTIONS,
        )
        assertEquals(
            setOf("ok", "permission_denied", "no_active_call", "unsupported", "error"),
            Phase3Plan2Limits.ACTION_REASONS,
        )
        assertEquals(
            setOf("incoming", "outgoing", "missed", "rejected", "blocked", "voicemail", "unknown"),
            Phase3Plan2Limits.CALL_LOG_TYPES,
        )
        assertEquals(setOf("call_log_changed", "permission_changed"), Phase3Plan2Limits.CHANGED_REASONS)
        assertEquals("0123456789*#".toSet(), Phase3Plan2Limits.DTMF_DIGITS)

        val hello = makeHello(
            channel = "control",
            sessionId = "s1",
            deviceId = "d1",
            deviceName = "Xiaomi 12",
        )
        val caps = hello.payload.getValue("capabilities").jsonArray.map { it.jsonPrimitive.content }
        assertTrue("hello.capabilities must include 'calls'", "calls" in caps)
    }

    @Test
    fun allPhase3Plan2VectorsEncodeAndRoundTripExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("valid").jsonArray.associateBy {
            it.jsonObject.getValue("name").jsonPrimitive.content
        }

        // 1. call_state
        run {
            val entry = vectors.getValue("call_state").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf(
                "state",
                "call_id",
                "number",
                "display_name",
                "direction",
                "started_at_ms",
                "muted",
                "bt_hfp_active",
            )
            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = CallStatePayload.fromJsonObject(decoded.payload)
            assertEquals("ringing", parsed.state)
            assertEquals("Alice · 小明", parsed.displayName)
            assertTrue(parsed.btHfpActive)
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 2. call_action_dial
        run {
            val entry = vectors.getValue("call_action_dial").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("action", "number", "digit", "sub_id")
            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = CallActionPayload.fromJsonObject(decoded.payload)
            assertEquals(CallActionPayload("dial", "+15551234567", "", 1), parsed)
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 3. call_action_dtmf
        run {
            val entry = vectors.getValue("call_action_dtmf").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("action", "number", "digit", "sub_id")
            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = CallActionPayload.fromJsonObject(decoded.payload)
            assertEquals(CallActionPayload("dtmf", "", "#", -1), parsed)
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 4. call_action_result
        run {
            val entry = vectors.getValue("call_action_result").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("action", "accepted", "reason")
            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = CallActionResultPayload.fromJsonObject(decoded.payload)
            assertEquals(CallActionResultPayload("dial", true, "ok"), parsed)
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 5. call_log_request
        run {
            val entry = vectors.getValue("call_log_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("limit", "cursor"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = CallLogRequestPayload.fromJsonObject(decoded.payload)
            assertEquals(CallLogRequestPayload(40, "1733068700000:201"), parsed)
            assertEquals(listOf("limit", "cursor"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 6. call_log_response
        run {
            val entry = vectors.getValue("call_log_response").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedOuter = listOf("permission_granted", "entries", "next_cursor", "has_more")
            val expectedEntry = listOf(
                "entry_id",
                "number",
                "display_name",
                "call_type",
                "timestamp_ms",
                "duration_sec",
                "sub_id",
            )
            assertEquals(expectedOuter, payloadObj.keys.toList())
            assertEquals(expectedEntry, payloadObj.getValue("entries").jsonArray[0].jsonObject.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = CallLogResponsePayload.fromJsonObject(decoded.payload)
            assertEquals(2, parsed.entries.size)
            assertEquals("incoming", parsed.entries[0].callType)
            assertEquals("Alice · 小明", parsed.entries[0].displayName)
            assertEquals("missed", parsed.entries[1].callType)
            val rebuiltObj = parsed.toJsonObject()
            assertEquals(expectedOuter, rebuiltObj.keys.toList())
            assertEquals(expectedEntry, rebuiltObj.getValue("entries").jsonArray[0].jsonObject.keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 7. calls_changed
        run {
            val entry = vectors.getValue("calls_changed").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("reason"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = CallsChangedPayload.fromJsonObject(decoded.payload)
            assertEquals(CallsChangedPayload("call_log_changed"), parsed)
            assertEquals(listOf("reason"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }
    }

    @Test
    fun cursorValidationAndBoundsChecksRejectInvalidPayloads() {
        assertTrue(Phase3Plan2Limits.isValidCallCursor("0:0"))
        assertTrue(Phase3Plan2Limits.isValidCallCursor("1733068700000:201"))
        assertTrue(Phase3Plan2Limits.isValidCallCursor("9223372036854775807:9223372036854775807"))
        for (bad in listOf(
            "",
            "-1:2",
            "1:-2",
            "1:",
            ":1",
            "1:2:3",
            "1:2\n",
            " 1:2",
            "1:2 ",
            "a:b",
            "١:٢",
            "9223372036854775808:1",
            "1:9223372036854775808",
            "9".repeat(5000) + ":0",
            "0:" + "9".repeat(5000),
        )) {
            assertFalse("Expected invalid cursor '$bad'", Phase3Plan2Limits.isValidCallCursor(bad))
        }

        // Valid boundaries
        assertEquals("idle", CallStatePayload.IDLE.state)
        assertEquals(-1, CallActionPayload("answer").subId)
        assertEquals("1".repeat(64), CallActionPayload("dial", number = "1".repeat(64)).number)
        for (digit in "0123456789*#") {
            assertEquals(digit.toString(), CallActionPayload("dtmf", digit = digit.toString()).digit)
        }
        assertEquals("ok", CallActionResultPayload("hangup", true, "ok").reason)
        assertEquals("no_active_call", CallActionResultPayload("hangup", false, "no_active_call").reason)
        assertEquals(1, CallLogRequestPayload(1, "").limit)
        assertEquals(100, CallLogRequestPayload(100, "0:0").limit)
        val entries100 = (1..Phase3Plan2Limits.CALL_LOG_LIMIT_MAX).map { i ->
            CallLogEntryPayload(i.toString(), "+1555", "A", "incoming", 0L, 0L, -1)
        }
        assertEquals(
            Phase3Plan2Limits.CALL_LOG_LIMIT_MAX,
            CallLogResponsePayload(true, entries100, "", false)
                .toJsonObject().getValue("entries").jsonArray.size,
        )

        val badCases: List<Pair<String, () -> Unit>> = listOf(
            "call_state bad state" to { CallStatePayload("hold").toJsonObject() },
            "call_state idle with call_id" to { CallStatePayload("idle", callId = "c1").toJsonObject() },
            "call_state idle with direction" to { CallStatePayload("idle", direction = "incoming").toJsonObject() },
            "call_state call_id > 128" to { CallStatePayload("active", callId = "c".repeat(129)).toJsonObject() },
            "call_state bad direction" to { CallStatePayload("active", direction = "sideways").toJsonObject() },
            "call_state negative started_at_ms" to { CallStatePayload("active", startedAtMs = -1L).toJsonObject() },
            "call_state non-bool muted" to {
                CallStatePayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"state":"active","call_id":"1","number":"","display_name":"","direction":"","started_at_ms":0,"muted":"false","bt_hfp_active":false}""",
                    ).jsonObject,
                )
            },
            "call_action bad action" to { CallActionPayload("hold").toJsonObject() },
            "call_action dial empty number" to { CallActionPayload("dial", number = "").toJsonObject() },
            "call_action dial blank number" to { CallActionPayload("dial", number = "   ").toJsonObject() },
            "call_action dial number > 64" to { CallActionPayload("dial", number = "1".repeat(65)).toJsonObject() },
            "call_action dial with digit" to { CallActionPayload("dial", number = "+1555", digit = "1").toJsonObject() },
            "call_action dial sub_id -2" to { CallActionPayload("dial", number = "+1555", subId = -2).toJsonObject() },
            "call_action dtmf empty digit" to { CallActionPayload("dtmf", digit = "").toJsonObject() },
            "call_action dtmf two digits" to { CallActionPayload("dtmf", digit = "12").toJsonObject() },
            "call_action dtmf bad digit" to { CallActionPayload("dtmf", digit = "A").toJsonObject() },
            "call_action dtmf with number" to { CallActionPayload("dtmf", number = "+1555", digit = "1").toJsonObject() },
            "call_action answer with number" to { CallActionPayload("answer", number = "+1555").toJsonObject() },
            "call_action hangup with digit" to { CallActionPayload("hangup", digit = "1").toJsonObject() },
            "call_action mute sub_id -2" to { CallActionPayload("mute", subId = -2).toJsonObject() },
            "call_action_result bad action" to { CallActionResultPayload("hold", true, "ok").toJsonObject() },
            "call_action_result accepted true reason error" to { CallActionResultPayload("dial", true, "error").toJsonObject() },
            "call_action_result accepted false reason ok" to { CallActionResultPayload("dial", false, "ok").toJsonObject() },
            "call_action_result bad reason" to { CallActionResultPayload("dial", false, "timeout").toJsonObject() },
            "call_log_request limit 0" to { CallLogRequestPayload(0, "").toJsonObject() },
            "call_log_request limit 101" to { CallLogRequestPayload(101, "").toJsonObject() },
            "call_log_request bad cursor" to { CallLogRequestPayload(10, "١:٢").toJsonObject() },
            "call_log_response 101 entries" to {
                CallLogResponsePayload(true, entries100 + entries100.first().copy(entryId = "101"), "", false).toJsonObject()
            },
            "call_log_response bad next_cursor" to {
                CallLogResponsePayload(true, emptyList(), "1:2\n", false).toJsonObject()
            },
            "call_log_entry blank id" to { CallLogEntryPayload("  ", "", "", "incoming", 0L, 0L, -1).toJsonObject() },
            "call_log_entry bad type" to { CallLogEntryPayload("1", "", "", "conference", 0L, 0L, -1).toJsonObject() },
            "call_log_entry negative timestamp" to { CallLogEntryPayload("1", "", "", "incoming", -1L, 0L, -1).toJsonObject() },
            "call_log_entry negative duration" to { CallLogEntryPayload("1", "", "", "incoming", 0L, -1L, -1).toJsonObject() },
            "call_log_entry sub_id -2" to { CallLogEntryPayload("1", "", "", "incoming", 0L, 0L, -2).toJsonObject() },
            "calls_changed bad reason" to { CallsChangedPayload("ringing").toJsonObject() },
        )

        for ((label, block) in badCases) {
            try {
                block()
                fail("Expected ProtocolException for $label")
            } catch (_: ProtocolException) {
                // Expected
            }
        }
    }
}
