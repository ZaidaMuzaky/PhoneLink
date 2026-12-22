package dev.phonelink.companion

import dev.phonelink.companion.clipboard.ClipboardLoopGuard
import dev.phonelink.companion.clipboard.detectImageMime
import dev.phonelink.companion.clipboard.isSensitiveClip
import dev.phonelink.companion.clipboard.sha256Hex
import dev.phonelink.companion.protocol.ClipboardSyncPayload
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Phase2Plan2Limits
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
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream

class Phase2Plan2MessagesTest {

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
    fun messageTypeAndHelloCapabilityMatchPhase2Plan2() {
        assertEquals("clipboard_sync", MessageTypes.CLIPBOARD_SYNC)
        assertEquals(262_144, Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES)
        assertEquals(20_971_520L, Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES)

        val hello = makeHello(
            channel = "control",
            sessionId = "s1",
            deviceId = "d1",
            deviceName = "Xiaomi 12",
        )
        val caps = hello.payload.getValue("capabilities").jsonArray.map { it.jsonPrimitive.content }
        assertTrue("hello.capabilities must include 'clipboard'", "clipboard" in caps)
    }

    @Test
    fun allPhase2Plan2VectorsEncodeAndRoundTripExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("valid").jsonArray.associateBy {
            it.jsonObject.getValue("name").jsonPrimitive.content
        }
        val expectedKeys = listOf(
            "content_type",
            "text",
            "mime_type",
            "size_bytes",
            "content_hash",
            "transfer_id",
            "source",
        )

        for (name in listOf("clipboard_sync_text", "clipboard_sync_image")) {
            val entry = vectors.getValue(name).jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val id = msgObj.getValue("id").jsonPrimitive.content
            val ts = msgObj.getValue("ts").jsonPrimitive.long
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content

            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            assertEquals("Vector '$name' payload mismatch", payloadObj, decoded.payload)

            val parsed = ClipboardSyncPayload.fromJsonObject(decoded.payload)
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(id = id, ts = ts)
            assertEquals(
                "Vector '$name' frame hex mismatch",
                expectedHex,
                FrameCodec.encode(rebuilt).toLowerHex(),
            )
        }

        val textPayload = ClipboardSyncPayload.fromJsonObject(
            vectors.getValue("clipboard_sync_text").jsonObject.getValue("message").jsonObject.getValue("payload").jsonObject,
        )
        assertEquals("Hello 你好 📋", textPayload.text)
        assertEquals("Hello 你好 📋".toByteArray(Charsets.UTF_8).size.toLong(), textPayload.sizeBytes)
        assertEquals(sha256Hex("Hello 你好 📋".toByteArray(Charsets.UTF_8)), textPayload.contentHash)
    }

    @Test
    fun invalidClipboardSyncPayloadsThrowProtocolException() {
        val emptyHash = sha256Hex(ByteArray(0))
        val imgHash = sha256Hex("image-bytes".toByteArray(Charsets.UTF_8))

        // Valid empty text
        val empty = ClipboardSyncPayload.fromJsonObject(
            Json.parseToJsonElement(
                """{"content_type":"text","text":"","mime_type":"text/plain","size_bytes":0,"content_hash":"$emptyHash","transfer_id":"","source":"desktop"}""",
            ).jsonObject,
        )
        assertEquals(0L, empty.sizeBytes)

        // Exact UTF-8 boundary succeeds (65_536 * 4 bytes = 262_144)
        val exactEmoji = "📋".repeat(Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES / 4)
        val exactBytes = exactEmoji.toByteArray(Charsets.UTF_8)
        assertEquals(Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES, exactBytes.size)
        val exactPayload = ClipboardSyncPayload(
            contentType = "text",
            text = exactEmoji,
            mimeType = "text/plain",
            sizeBytes = exactBytes.size.toLong(),
            contentHash = sha256Hex(exactBytes),
            transferId = "",
            source = "android",
        )
        assertEquals(exactPayload, ClipboardSyncPayload.fromJsonObject(exactPayload.toJsonObject()))

        // Multi-byte emoji exceeding 262_144 UTF-8 bytes rejected
        val tooBigEmoji = "📋".repeat(Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES / 4 + 1)
        val tooBigBytes = tooBigEmoji.toByteArray(Charsets.UTF_8)
        val tooBigHash = sha256Hex(tooBigBytes)

        // Exact 20 MiB image succeeds
        val maxImg = ClipboardSyncPayload(
            contentType = "image",
            text = "",
            mimeType = "image/webp",
            sizeBytes = Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES,
            contentHash = imgHash,
            transferId = "tx-max",
            source = "desktop",
        )
        assertEquals(maxImg, ClipboardSyncPayload.fromJsonObject(maxImg.toJsonObject()))

        val badCases: List<Pair<String, () -> Unit>> = listOf(
            "text over 262_144 UTF-8 bytes" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"text","text":"$tooBigEmoji","mime_type":"text/plain","size_bytes":${tooBigBytes.size},"content_hash":"$tooBigHash","transfer_id":"","source":"android"}""",
                    ).jsonObject,
                )
            },
            "text wrong mime" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"text","text":"","mime_type":"text/html","size_bytes":0,"content_hash":"$emptyHash","transfer_id":"","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "text non-empty transfer_id" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"text","text":"","mime_type":"text/plain","size_bytes":0,"content_hash":"$emptyHash","transfer_id":"tx-1","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "text size mismatch" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"text","text":"hi","mime_type":"text/plain","size_bytes":5,"content_hash":"${sha256Hex("hi".toByteArray(Charsets.UTF_8))}","transfer_id":"","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "text hash mismatch" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"text","text":"hi","mime_type":"text/plain","size_bytes":2,"content_hash":"$emptyHash","transfer_id":"","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "image non-empty text" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"bad","mime_type":"image/png","size_bytes":100,"content_hash":"$imgHash","transfer_id":"tx-1","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "image svg mime" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"","mime_type":"image/svg+xml","size_bytes":100,"content_hash":"$imgHash","transfer_id":"tx-1","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "image zero size" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"","mime_type":"image/png","size_bytes":0,"content_hash":"$imgHash","transfer_id":"tx-1","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "image over 20 MiB" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"","mime_type":"image/png","size_bytes":20971521,"content_hash":"$imgHash","transfer_id":"tx-1","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "image invalid transfer_id" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"","mime_type":"image/png","size_bytes":100,"content_hash":"$imgHash","transfer_id":"bad id","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "image uppercase hash" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"","mime_type":"image/png","size_bytes":100,"content_hash":"${imgHash.uppercase()}","transfer_id":"tx-1","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "invalid source" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"","mime_type":"image/png","size_bytes":100,"content_hash":"$imgHash","transfer_id":"tx-1","source":"ios"}""",
                    ).jsonObject,
                )
            },
            "bool size_bytes" to {
                ClipboardSyncPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"content_type":"image","text":"","mime_type":"image/png","size_bytes":true,"content_hash":"$imgHash","transfer_id":"tx-1","source":"desktop"}""",
                    ).jsonObject,
                )
            },
            "toJsonObject validates image over 20 MiB" to {
                ClipboardSyncPayload(
                    contentType = "image",
                    text = "",
                    mimeType = "image/png",
                    sizeBytes = Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES + 1L,
                    contentHash = imgHash,
                    transferId = "tx-1",
                    source = "android",
                ).toJsonObject()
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
    fun loopGuardAndMagicByteDetectionWork() {
        var nowMs = 1_000L
        val guard = ClipboardLoopGuard(dedupeWindowMs = 5_000L, clockMs = { nowMs })
        val h1 = sha256Hex("hello".toByteArray(Charsets.UTF_8))
        val h2 = sha256Hex("world".toByteArray(Charsets.UTF_8))

        assertTrue(guard.shouldSendLocal(h1))
        assertFalse(guard.shouldSendLocal(""))
        assertFalse(guard.shouldSendLocal("not-a-hash"))
        assertFalse(guard.shouldSendLocal("not-a-hash", force = true))

        guard.recordRemote(h1.uppercase())
        assertFalse(guard.shouldSendLocal(h1, force = false))
        assertFalse(guard.shouldSendLocal(h1.uppercase(), force = false))
        assertTrue(guard.shouldSendLocal(h1, force = true))
        assertTrue(guard.shouldSendLocal(h2, force = false))

        guard.recordRemote("bad-hash")
        assertFalse(guard.shouldSendLocal(h1, force = false))

        guard.recordSent(h2.uppercase())
        assertFalse(guard.shouldSendLocal(h2, force = false))
        assertTrue(guard.shouldSendLocal(h2, force = true))
        nowMs += 4_900L
        assertFalse(guard.shouldSendLocal(h2, force = false))
        nowMs += 200L
        assertTrue(guard.shouldSendLocal(h2, force = false))

        assertEquals(
            "image/png",
            detectImageMime(byteArrayOf(0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00)),
        )
        assertEquals(
            "image/jpeg",
            detectImageMime(byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte(), 0xE0.toByte())),
        )
        assertEquals(
            "image/webp",
            detectImageMime("RIFF1234WEBPVP8 ".toByteArray(Charsets.ISO_8859_1)),
        )

        assertNull(detectImageMime(ByteArray(0)))
        assertNull(detectImageMime("RIFF1234WEB".toByteArray(Charsets.ISO_8859_1)))
        assertNull(detectImageMime("RIFF1234WAVE".toByteArray(Charsets.ISO_8859_1)))
        assertNull(detectImageMime("<svg xmlns='http://www.w3.org/2000/svg'></svg>".toByteArray(Charsets.UTF_8)))
        assertNull(detectImageMime(byteArrayOf(0x7F, 0x45, 0x4C, 0x46, 0x02, 0x01, 0x01, 0x00)))
        assertNull(detectImageMime("<!DOCTYPE html><html></html>".toByteArray(Charsets.UTF_8)))
        assertNull(detectImageMime("GIF89a".toByteArray(Charsets.ISO_8859_1)))

        assertTrue(isSensitiveClip(true))
        assertFalse(isSensitiveClip(false))
    }
}
