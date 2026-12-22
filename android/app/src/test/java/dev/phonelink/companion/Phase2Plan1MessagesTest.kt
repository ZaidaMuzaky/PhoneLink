package dev.phonelink.companion

import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Phase2Plan1Limits
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.TransferAcceptPayload
import dev.phonelink.companion.protocol.TransferCancelPayload
import dev.phonelink.companion.protocol.TransferCompletePayload
import dev.phonelink.companion.protocol.TransferOfferPayload
import dev.phonelink.companion.protocol.makeHello
import dev.phonelink.companion.transfer.TransferNaming
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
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

class Phase2Plan1MessagesTest {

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
    fun messageTypesAndHelloCapabilityMatchPhase2Plan1() {
        assertEquals("transfer_offer", MessageTypes.TRANSFER_OFFER)
        assertEquals("transfer_accept", MessageTypes.TRANSFER_ACCEPT)
        assertEquals("transfer_cancel", MessageTypes.TRANSFER_CANCEL)
        assertEquals("transfer_complete", MessageTypes.TRANSFER_COMPLETE)

        assertEquals(4_294_967_296L, Phase2Plan1Limits.MAX_BYTES_FILE)
        assertEquals(20_971_520L, Phase2Plan1Limits.MAX_BYTES_CLIPBOARD_IMAGE)
        assertEquals(104_857_600L, Phase2Plan1Limits.MAX_BYTES_PHOTO)

        val hello = makeHello(
            channel = "control",
            sessionId = "s1",
            deviceId = "d1",
            deviceName = "Xiaomi 12",
        )
        val caps = hello.payload.getValue("capabilities").jsonArray.map { it.jsonPrimitive.content }
        assertTrue("hello.capabilities must include 'files'", "files" in caps)
    }

    @Test
    fun allPhase2Plan1VectorsEncodeAndRoundTripExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("valid").jsonArray.associateBy {
            it.jsonObject.getValue("name").jsonPrimitive.content
        }

        fun verifyVector(
            name: String,
            roundTrip: (JsonObject, String, Long) -> Envelope,
        ) {
            val entry = vectors.getValue(name).jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val id = msgObj.getValue("id").jsonPrimitive.content
            val ts = msgObj.getValue("ts").jsonPrimitive.long
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content

            val decodedFrame = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            assertEquals("Vector '$name' payload mismatch", payloadObj, decodedFrame.payload)
            val rebuiltEnvelope = roundTrip(decodedFrame.payload, id, ts)
            assertEquals(
                "Vector '$name' frame hex mismatch",
                expectedHex,
                FrameCodec.encode(rebuiltEnvelope).toLowerHex(),
            )
        }

        verifyVector("transfer_offer") { p, id, ts ->
            val parsed = TransferOfferPayload.fromJsonObject(p)
            assertEquals("旅行写真 2026.jpg", parsed.filename)
            assertEquals(1_048_576L, parsed.sizeBytes)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("transfer_accept") { p, id, ts ->
            val parsed = TransferAcceptPayload.fromJsonObject(p)
            assertTrue(parsed.accepted)
            assertEquals("ok", parsed.reason)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("transfer_cancel") { p, id, ts ->
            val parsed = TransferCancelPayload.fromJsonObject(p)
            assertEquals("user_cancelled", parsed.reason)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("transfer_complete") { p, id, ts ->
            val parsed = TransferCompletePayload.fromJsonObject(p)
            assertEquals("completed", parsed.status)
            assertEquals("旅行写真 2026.jpg", parsed.savedName)
            parsed.toEnvelope(id = id, ts = ts)
        }
    }

    @Test
    fun invalidPhase2Plan1PayloadsThrowProtocolException() {
        val badCases: List<Pair<String, () -> Unit>> = listOf(
            "offer bad id" to {
                TransferOfferPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"transfer_id":"bad id","direction":"phone_to_desktop","purpose":"file","filename":"a.txt","mime_type":"text/plain","size_bytes":10,"photo_id":""}""",
                    ).jsonObject,
                )
            },
            "offer clipboard_image too large" to {
                TransferOfferPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"transfer_id":"tx-1","direction":"phone_to_desktop","purpose":"clipboard_image","filename":"a.png","mime_type":"image/png","size_bytes":20971521,"photo_id":""}""",
                    ).jsonObject,
                )
            },
            "offer photo too large" to {
                TransferOfferPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"transfer_id":"tx-1","direction":"phone_to_desktop","purpose":"photo","filename":"a.jpg","mime_type":"image/jpeg","size_bytes":104857601,"photo_id":"p1"}""",
                    ).jsonObject,
                )
            },
            "offer file too large" to {
                TransferOfferPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"transfer_id":"tx-1","direction":"phone_to_desktop","purpose":"file","filename":"a.bin","mime_type":"","size_bytes":4294967297,"photo_id":""}""",
                    ).jsonObject,
                )
            },
            "offer bool size" to {
                TransferOfferPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"transfer_id":"tx-1","direction":"phone_to_desktop","purpose":"file","filename":"a.bin","mime_type":"","size_bytes":true,"photo_id":""}""",
                    ).jsonObject,
                )
            },
            "accept bad reason" to {
                TransferAcceptPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"transfer_id":"tx-1","accepted":false,"reason":"nope"}""").jsonObject,
                )
            },
            "cancel bad reason" to {
                TransferCancelPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"transfer_id":"tx-1","reason":"nope"}""").jsonObject,
                )
            },
            "complete bad sha256" to {
                TransferCompletePayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"transfer_id":"tx-1","status":"completed","bytes_transferred":10,"sha256":"XYZ","saved_name":"a.txt","error":""}""",
                    ).jsonObject,
                )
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

    @Test
    fun transferNamingSanitizesAndDeduplicates() {
        assertTrue(TransferNaming.isValidTransferId("tx-2026_ABC-001"))
        assertTrue(TransferNaming.isValidTransferId("a".repeat(128)))
        for (bad in listOf("", "bad id", "a/b", "..", "a..b", "a".repeat(129), "tx\n")) {
            assertFalse("Expected invalid transferId: '$bad'", TransferNaming.isValidTransferId(bad))
        }

        assertEquals("passwd", TransferNaming.sanitizeFilename("../etc/passwd"))
        assertEquals("c.txt", TransferNaming.sanitizeFilename("a/b\\c.txt"))
        assertEquals("hidden", TransferNaming.sanitizeFilename("..hidden"))
        assertEquals("badname.png", TransferNaming.sanitizeFilename("bad\u0000name.png"))
        assertEquals("file", TransferNaming.sanitizeFilename(""))
        assertEquals("file", TransferNaming.sanitizeFilename("  ...  "))
        assertEquals("file", TransferNaming.sanitizeFilename("a/b/"))

        val longUtf8 = "あ".repeat(100) + ".jpg"
        val sanitized = TransferNaming.sanitizeFilename(longUtf8)
        assertTrue("Expected .jpg preserved in '$sanitized'", sanitized.endsWith(".jpg"))
        val bytes = sanitized.toByteArray(Charsets.UTF_8)
        assertTrue("Expected <= 255 UTF-8 bytes, got ${bytes.size}", bytes.size <= 255)
        assertEquals(sanitized, String(bytes, Charsets.UTF_8))

        assertEquals("report.pdf", TransferNaming.deduplicateName(emptySet(), "report.pdf"))
        assertEquals("report (1).pdf", TransferNaming.deduplicateName(setOf("report.pdf"), "report.pdf"))
        assertEquals(
            "report (2).pdf",
            TransferNaming.deduplicateName(setOf("report.pdf", "report (1).pdf"), "report.pdf"),
        )
    }
}
