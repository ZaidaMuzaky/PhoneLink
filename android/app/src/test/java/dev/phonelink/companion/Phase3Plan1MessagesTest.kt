package dev.phonelink.companion

import dev.phonelink.companion.protocol.ContactEntryPayload
import dev.phonelink.companion.protocol.ContactsSearchRequestPayload
import dev.phonelink.companion.protocol.ContactsSearchResponsePayload
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Phase3Plan1Limits
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.SmsChangedPayload
import dev.phonelink.companion.protocol.SmsMessagePayload
import dev.phonelink.companion.protocol.SmsMessagesRequestPayload
import dev.phonelink.companion.protocol.SmsMessagesResponsePayload
import dev.phonelink.companion.protocol.SmsSendRequestPayload
import dev.phonelink.companion.protocol.SmsSendResultPayload
import dev.phonelink.companion.protocol.SmsSimInfoPayload
import dev.phonelink.companion.protocol.SmsThreadPayload
import dev.phonelink.companion.protocol.SmsThreadsRequestPayload
import dev.phonelink.companion.protocol.SmsThreadsResponsePayload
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

class Phase3Plan1MessagesTest {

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
    fun messageTypesConstantsAndHelloCapabilityMatchPhase3Plan1() {
        assertEquals("sms_threads_request", MessageTypes.SMS_THREADS_REQUEST)
        assertEquals("sms_threads_response", MessageTypes.SMS_THREADS_RESPONSE)
        assertEquals("sms_messages_request", MessageTypes.SMS_MESSAGES_REQUEST)
        assertEquals("sms_messages_response", MessageTypes.SMS_MESSAGES_RESPONSE)
        assertEquals("sms_send_request", MessageTypes.SMS_SEND_REQUEST)
        assertEquals("sms_send_result", MessageTypes.SMS_SEND_RESULT)
        assertEquals("contacts_search_request", MessageTypes.CONTACTS_SEARCH_REQUEST)
        assertEquals("contacts_search_response", MessageTypes.CONTACTS_SEARCH_RESPONSE)
        assertEquals("sms_changed", MessageTypes.SMS_CHANGED)

        assertEquals("[MMS attachment — view on phone]", Phase3Plan1Limits.MMS_PLACEHOLDER_TEXT)
        assertEquals(1, Phase3Plan1Limits.SMS_LIST_LIMIT_MIN)
        assertEquals(100, Phase3Plan1Limits.SMS_LIST_LIMIT_MAX)
        assertEquals(8, Phase3Plan1Limits.MAX_SIMS)
        assertEquals(2_000, Phase3Plan1Limits.SMS_SEND_BODY_MAX_CHARS)
        assertEquals(128, Phase3Plan1Limits.CONTACTS_QUERY_MAX_CHARS)
        assertEquals(1, Phase3Plan1Limits.CONTACTS_LIMIT_MIN)
        assertEquals(50, Phase3Plan1Limits.CONTACTS_LIMIT_MAX)
        assertEquals(512, Phase3Plan1Limits.SMS_BODY_PREVIEW_MAX_CHARS)
        assertEquals(setOf("incoming", "outgoing"), Phase3Plan1Limits.DIRECTIONS)
        assertEquals(setOf("received", "sending", "sent", "delivered", "failed"), Phase3Plan1Limits.MESSAGE_STATUSES)
        assertEquals(setOf("sent", "delivered", "failed"), Phase3Plan1Limits.SEND_STATUSES)
        assertEquals(
            setOf("", "permission_denied", "invalid_address", "no_service", "radio_off", "send_error"),
            Phase3Plan1Limits.SEND_ERRORS,
        )
        assertEquals(
            setOf("sms_received", "sms_store_changed", "permission_changed"),
            Phase3Plan1Limits.CHANGED_REASONS,
        )

        val hello = makeHello(
            channel = "control",
            sessionId = "s1",
            deviceId = "d1",
            deviceName = "Xiaomi 12",
        )
        val caps = hello.payload.getValue("capabilities").jsonArray.map { it.jsonPrimitive.content }
        assertTrue("hello.capabilities must include 'sms'", "sms" in caps)
    }

    @Test
    fun allPhase3Plan1VectorsEncodeAndRoundTripExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("valid").jsonArray.associateBy {
            it.jsonObject.getValue("name").jsonPrimitive.content
        }

        // 1. sms_threads_request
        run {
            val entry = vectors.getValue("sms_threads_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("limit", "cursor"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = SmsThreadsRequestPayload.fromJsonObject(decoded.payload)
            assertEquals(SmsThreadsRequestPayload(30, "1733068795000:12"), parsed)
            assertEquals(listOf("limit", "cursor"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 2. sms_threads_response
        run {
            val entry = vectors.getValue("sms_threads_response").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("permission_granted", "sims", "threads", "next_cursor", "has_more")
            val expectedSimKeys = listOf("sub_id", "display_name", "slot_index", "is_default")
            val expectedThreadKeys = listOf(
                "thread_id",
                "address",
                "display_name",
                "snippet",
                "timestamp_ms",
                "is_mms",
                "is_group",
                "unread_hint",
                "sub_id",
            )
            assertEquals(expectedKeys, payloadObj.keys.toList())
            assertEquals(expectedSimKeys, payloadObj.getValue("sims").jsonArray[0].jsonObject.keys.toList())
            assertEquals(expectedThreadKeys, payloadObj.getValue("threads").jsonArray[0].jsonObject.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = SmsThreadsResponsePayload.fromJsonObject(decoded.payload)
            assertEquals("晚餐 7 点见 🍜", parsed.threads[0].snippet)
            assertFalse(parsed.threads[0].isGroup)
            assertTrue(parsed.threads[1].isMms)
            assertTrue(parsed.threads[1].isGroup)
            assertEquals(Phase3Plan1Limits.MMS_PLACEHOLDER_TEXT, parsed.threads[1].snippet)
            val rebuiltObj = parsed.toJsonObject()
            assertEquals(expectedKeys, rebuiltObj.keys.toList())
            assertEquals(expectedSimKeys, rebuiltObj.getValue("sims").jsonArray[0].jsonObject.keys.toList())
            assertEquals(expectedThreadKeys, rebuiltObj.getValue("threads").jsonArray[0].jsonObject.keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 3. sms_messages_request
        run {
            val entry = vectors.getValue("sms_messages_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("thread_id", "limit", "cursor"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = SmsMessagesRequestPayload.fromJsonObject(decoded.payload)
            assertEquals(SmsMessagesRequestPayload("12", 50, "1733068795000:101"), parsed)
            assertEquals(listOf("thread_id", "limit", "cursor"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 4. sms_messages_response
        run {
            val entry = vectors.getValue("sms_messages_response").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("permission_granted", "thread_id", "messages", "next_cursor", "has_more")
            val expectedMsgKeys = listOf(
                "msg_id",
                "thread_id",
                "direction",
                "body",
                "timestamp_ms",
                "is_mms",
                "status",
                "sub_id",
            )
            assertEquals(expectedKeys, payloadObj.keys.toList())
            assertEquals(expectedMsgKeys, payloadObj.getValue("messages").jsonArray[0].jsonObject.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = SmsMessagesResponsePayload.fromJsonObject(decoded.payload)
            assertEquals("晚餐 7 点见 🍜", parsed.messages.single().body)
            val rebuiltObj = parsed.toJsonObject()
            assertEquals(expectedKeys, rebuiltObj.keys.toList())
            assertEquals(expectedMsgKeys, rebuiltObj.getValue("messages").jsonArray[0].jsonObject.keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 5. sms_send_request
        run {
            val entry = vectors.getValue("sms_send_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("request_id", "address", "body", "sub_id"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = SmsSendRequestPayload.fromJsonObject(decoded.payload)
            assertEquals("好的，晚餐 7 点见 🍜", parsed.body)
            assertEquals(listOf("request_id", "address", "body", "sub_id"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 6. sms_send_result
        run {
            val entry = vectors.getValue("sms_send_result").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("request_id", "status", "error", "msg_id", "thread_id")
            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = SmsSendResultPayload.fromJsonObject(decoded.payload)
            assertEquals(SmsSendResultPayload("sms-2026-001", "sent", "", "102", "12"), parsed)
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 7. contacts_search_request
        run {
            val entry = vectors.getValue("contacts_search_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("query", "limit"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = ContactsSearchRequestPayload.fromJsonObject(decoded.payload)
            assertEquals(ContactsSearchRequestPayload("Alice", 20), parsed)
            assertEquals(listOf("query", "limit"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 8. contacts_search_response
        run {
            val entry = vectors.getValue("contacts_search_response").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedContactKeys = listOf("contact_id", "display_name", "phone_number", "phone_label")
            assertEquals(listOf("permission_granted", "contacts"), payloadObj.keys.toList())
            assertEquals(expectedContactKeys, payloadObj.getValue("contacts").jsonArray[0].jsonObject.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = ContactsSearchResponsePayload.fromJsonObject(decoded.payload)
            assertEquals("Alice · 小明", parsed.contacts.single().displayName)
            val rebuiltObj = parsed.toJsonObject()
            assertEquals(listOf("permission_granted", "contacts"), rebuiltObj.keys.toList())
            assertEquals(expectedContactKeys, rebuiltObj.getValue("contacts").jsonArray[0].jsonObject.keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 9. sms_changed
        run {
            val entry = vectors.getValue("sms_changed").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("reason", "thread_id", "sender", "display_name", "body_preview")
            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = SmsChangedPayload.fromJsonObject(decoded.payload)
            assertEquals("晚餐 7 点见 🍜", parsed.bodyPreview)
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }
    }

    @Test
    fun cursorValidationAndBoundsChecksRejectInvalidPayloads() {
        assertTrue(Phase3Plan1Limits.isValidSmsCursor("0:0"))
        assertTrue(Phase3Plan1Limits.isValidSmsCursor("1733068795000:12"))
        assertTrue(Phase3Plan1Limits.isValidSmsCursor("9223372036854775807:9223372036854775807"))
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
        )) {
            assertFalse("Expected invalid cursor '$bad'", Phase3Plan1Limits.isValidSmsCursor(bad))
        }

        // Valid boundaries
        assertEquals(1, SmsThreadsRequestPayload(1, "").limit)
        assertEquals(100, SmsThreadsRequestPayload(100, "0:0").limit)
        val sims8 = (0 until Phase3Plan1Limits.MAX_SIMS).map { SmsSimInfoPayload(it, "SIM $it", it, it == 0) }
        val threads100 = (1..Phase3Plan1Limits.SMS_LIST_LIMIT_MAX).map { i ->
            SmsThreadPayload(i.toString(), "+1555", "A", "Hi", 0L, false, false, false, -1)
        }
        assertEquals(
            Phase3Plan1Limits.SMS_LIST_LIMIT_MAX,
            SmsThreadsResponsePayload(true, sims8, threads100, "", false)
                .toJsonObject().getValue("threads").jsonArray.size,
        )
        val msgs100 = (1..Phase3Plan1Limits.SMS_LIST_LIMIT_MAX).map { i ->
            SmsMessagePayload(i.toString(), "12", "incoming", "Hi", 0L, false, "received", -1)
        }
        assertEquals(
            Phase3Plan1Limits.SMS_LIST_LIMIT_MAX,
            SmsMessagesResponsePayload(true, "12", msgs100, "", false)
                .toJsonObject().getValue("messages").jsonArray.size,
        )
        val contacts50 = (1..Phase3Plan1Limits.CONTACTS_LIMIT_MAX).map { i ->
            ContactEntryPayload(i.toString(), "A", "+1555", "Mobile")
        }
        assertEquals(
            Phase3Plan1Limits.CONTACTS_LIMIT_MAX,
            ContactsSearchResponsePayload(true, contacts50)
                .toJsonObject().getValue("contacts").jsonArray.size,
        )
        assertEquals(-1, SmsSendRequestPayload("req-1", "+1555", "x".repeat(Phase3Plan1Limits.SMS_SEND_BODY_MAX_CHARS)).subId)
        assertEquals("delivered", SmsSendResultPayload("req-1", "delivered", "", "", "").status)
        assertEquals("no_service", SmsSendResultPayload("req-1", "failed", "no_service", "", "").error)

        val badCases: List<Pair<String, () -> Unit>> = listOf(
            "threads limit 0" to { SmsThreadsRequestPayload(0, "").toJsonObject() },
            "threads limit 101" to { SmsThreadsRequestPayload(101, "").toJsonObject() },
            "threads bad cursor" to { SmsThreadsRequestPayload(10, "١:٢").toJsonObject() },
            "threads 9 sims" to {
                SmsThreadsResponsePayload(true, sims8 + SmsSimInfoPayload(9, "X", 9, false), emptyList(), "", false).toJsonObject()
            },
            "threads 101 items" to {
                SmsThreadsResponsePayload(true, emptyList(), threads100 + threads100.first().copy(threadId = "101"), "", false).toJsonObject()
            },
            "sim sub_id -2" to { SmsSimInfoPayload(-2, "S", 0, false).toJsonObject() },
            "sim slot_index -2" to { SmsSimInfoPayload(1, "S", -2, false).toJsonObject() },
            "thread blank id" to { SmsThreadPayload("  ", "+1", "A", "s", 0L, false, false, false, -1).toJsonObject() },
            "thread sub_id -2" to { SmsThreadPayload("1", "+1", "A", "s", 0L, false, false, false, -2).toJsonObject() },
            "thread non-bool is_group" to {
                SmsThreadPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"thread_id":"1","address":"+1","display_name":"A","snippet":"s","timestamp_ms":0,"is_mms":false,"is_group":"true","unread_hint":false,"sub_id":-1}""",
                    ).jsonObject,
                )
            },
            "messages req blank thread_id" to { SmsMessagesRequestPayload("  ", 10, "").toJsonObject() },
            "messages req limit 101" to { SmsMessagesRequestPayload("1", 101, "").toJsonObject() },
            "messages resp 101 items" to {
                SmsMessagesResponsePayload(true, "12", msgs100 + msgs100.first().copy(msgId = "101"), "", false).toJsonObject()
            },
            "message bad direction" to { SmsMessagePayload("1", "12", "up", "hi", 0L, false, "received", -1).toJsonObject() },
            "message bad status" to { SmsMessagePayload("1", "12", "incoming", "hi", 0L, false, "queued", -1).toJsonObject() },
            "message sub_id -2" to { SmsMessagePayload("1", "12", "incoming", "hi", 0L, false, "received", -2).toJsonObject() },
            "send bad request_id" to { SmsSendRequestPayload("bad id", "+1", "hi").toJsonObject() },
            "send blank address" to { SmsSendRequestPayload("r1", "  ", "hi").toJsonObject() },
            "send empty body" to { SmsSendRequestPayload("r1", "+1", "").toJsonObject() },
            "send body > 2000" to { SmsSendRequestPayload("r1", "+1", "x".repeat(Phase3Plan1Limits.SMS_SEND_BODY_MAX_CHARS + 1)).toJsonObject() },
            "send sub_id -2" to { SmsSendRequestPayload("r1", "+1", "hi", -2).toJsonObject() },
            "send result bad request_id" to { SmsSendResultPayload("bad id", "sent", "", "", "").toJsonObject() },
            "send result bad status" to { SmsSendResultPayload("r1", "sending", "", "", "").toJsonObject() },
            "send result failed empty error" to { SmsSendResultPayload("r1", "failed", "", "", "").toJsonObject() },
            "send result sent non-empty error" to { SmsSendResultPayload("r1", "sent", "send_error", "", "").toJsonObject() },
            "send result delivered non-empty error" to { SmsSendResultPayload("r1", "delivered", "no_service", "", "").toJsonObject() },
            "send result invalid error" to { SmsSendResultPayload("r1", "failed", "unknown", "", "").toJsonObject() },
            "contacts query > 128" to { ContactsSearchRequestPayload("x".repeat(Phase3Plan1Limits.CONTACTS_QUERY_MAX_CHARS + 1), 10).toJsonObject() },
            "contacts limit 0" to { ContactsSearchRequestPayload("", 0).toJsonObject() },
            "contacts limit 51" to { ContactsSearchRequestPayload("", 51).toJsonObject() },
            "contacts resp 51 items" to {
                ContactsSearchResponsePayload(true, contacts50 + contacts50.first().copy(contactId = "51")).toJsonObject()
            },
            "contact blank id" to { ContactEntryPayload("  ", "A", "+1", "Mobile").toJsonObject() },
            "sms_changed bad reason" to { SmsChangedPayload("deleted", "", "", "", "").toJsonObject() },
            "sms_changed body_preview > 512" to {
                SmsChangedPayload("sms_received", "1", "+1", "A", "x".repeat(Phase3Plan1Limits.SMS_BODY_PREVIEW_MAX_CHARS + 1)).toJsonObject()
            },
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
