package dev.phonelink.companion

import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Phase2Plan3Limits
import dev.phonelink.companion.protocol.PhotoDownloadRequestPayload
import dev.phonelink.companion.protocol.PhotoItemPayload
import dev.phonelink.companion.protocol.PhotoThumbnailRequestPayload
import dev.phonelink.companion.protocol.PhotoThumbnailResponsePayload
import dev.phonelink.companion.protocol.PhotosChangedPayload
import dev.phonelink.companion.protocol.PhotosListRequestPayload
import dev.phonelink.companion.protocol.PhotosListResponsePayload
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
import java.util.Base64

class Phase2Plan3MessagesTest {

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
    fun messageTypesConstantsAndHelloCapabilityMatchPhase2Plan3() {
        assertEquals("photos_list_request", MessageTypes.PHOTOS_LIST_REQUEST)
        assertEquals("photos_list_response", MessageTypes.PHOTOS_LIST_RESPONSE)
        assertEquals("photo_thumbnail_request", MessageTypes.PHOTO_THUMBNAIL_REQUEST)
        assertEquals("photo_thumbnail_response", MessageTypes.PHOTO_THUMBNAIL_RESPONSE)
        assertEquals("photo_download_request", MessageTypes.PHOTO_DOWNLOAD_REQUEST)
        assertEquals("photos_changed", MessageTypes.PHOTOS_CHANGED)

        assertEquals(1, Phase2Plan3Limits.LIST_LIMIT_MIN)
        assertEquals(100, Phase2Plan3Limits.LIST_LIMIT_MAX)
        assertEquals(20, Phase2Plan3Limits.THUMB_MAX_IDS)
        assertEquals(96, Phase2Plan3Limits.THUMB_DIM_MIN)
        assertEquals(512, Phase2Plan3Limits.THUMB_DIM_MAX)
        assertEquals(49_152, Phase2Plan3Limits.THUMB_MAX_BYTES)
        assertEquals(setOf("", "not_found", "permission_denied", "decode_error"), Phase2Plan3Limits.THUMB_ERRORS)
        assertEquals(setOf("media_store_changed", "permission_changed"), Phase2Plan3Limits.CHANGED_REASONS)

        val hello = makeHello(
            channel = "control",
            sessionId = "s1",
            deviceId = "d1",
            deviceName = "Xiaomi 12",
        )
        val caps = hello.payload.getValue("capabilities").jsonArray.map { it.jsonPrimitive.content }
        assertTrue("hello.capabilities must include 'photos'", "photos" in caps)
    }

    @Test
    fun allPhase2Plan3VectorsEncodeAndRoundTripExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("valid").jsonArray.associateBy {
            it.jsonObject.getValue("name").jsonPrimitive.content
        }

        // 1. photos_list_request
        run {
            val entry = vectors.getValue("photos_list_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("limit", "cursor"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = PhotosListRequestPayload.fromJsonObject(decoded.payload)
            assertEquals(PhotosListRequestPayload(limit = 40, cursor = "1733068000:42"), parsed)
            assertEquals(listOf("limit", "cursor"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 2. photos_list_response
        run {
            val entry = vectors.getValue("photos_list_response").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("permission_granted", "partial_access", "photos", "next_cursor", "has_more")
            val expectedItemKeys = listOf(
                "photo_id",
                "filename",
                "mime_type",
                "size_bytes",
                "width",
                "height",
                "date_taken_ms",
            )
            assertEquals(expectedKeys, payloadObj.keys.toList())
            assertEquals(expectedItemKeys, payloadObj.getValue("photos").jsonArray[0].jsonObject.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = PhotosListResponsePayload.fromJsonObject(decoded.payload)
            assertEquals("旅行写真 2026.jpg", parsed.photos.single().filename)
            val rebuiltObj = parsed.toJsonObject()
            assertEquals(expectedKeys, rebuiltObj.keys.toList())
            assertEquals(expectedItemKeys, rebuiltObj.getValue("photos").jsonArray[0].jsonObject.keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 3. photo_thumbnail_request
        run {
            val entry = vectors.getValue("photo_thumbnail_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("photo_ids", "max_dim"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = PhotoThumbnailRequestPayload.fromJsonObject(decoded.payload)
            assertEquals(PhotoThumbnailRequestPayload(listOf("42", "41"), 256), parsed)
            assertEquals(listOf("photo_ids", "max_dim"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 4. photo_thumbnail_response
        run {
            val entry = vectors.getValue("photo_thumbnail_response").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            val expectedKeys = listOf("photo_id", "mime_type", "width", "height", "data_b64", "error")
            assertEquals(expectedKeys, payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = PhotoThumbnailResponsePayload.fromJsonObject(decoded.payload)
            val jpegBytes = Base64.getDecoder().decode(parsed.dataB64)
            assertEquals(0xFF.toByte(), jpegBytes[0])
            assertEquals(0xD8.toByte(), jpegBytes[1])
            assertEquals(0xFF.toByte(), jpegBytes[2])
            assertEquals(expectedKeys, parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 5. photo_download_request
        run {
            val entry = vectors.getValue("photo_download_request").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("transfer_id", "photo_id"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = PhotoDownloadRequestPayload.fromJsonObject(decoded.payload)
            assertEquals(PhotoDownloadRequestPayload("tx-photo-001", "42"), parsed)
            assertEquals(listOf("transfer_id", "photo_id"), parsed.toJsonObject().keys.toList())
            val rebuilt = parsed.toEnvelope(
                id = msgObj.getValue("id").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
            )
            assertEquals(expectedHex, FrameCodec.encode(rebuilt).toLowerHex())
        }

        // 6. photos_changed
        run {
            val entry = vectors.getValue("photos_changed").jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content
            assertEquals(listOf("reason"), payloadObj.keys.toList())
            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            val parsed = PhotosChangedPayload.fromJsonObject(decoded.payload)
            assertEquals(PhotosChangedPayload("media_store_changed"), parsed)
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
        assertTrue(Phase2Plan3Limits.isValidCursor("0:0"))
        assertTrue(Phase2Plan3Limits.isValidCursor("1733068000:42"))
        for (bad in listOf("", "-1:5", "1:-5", "1:", ":1", "1:2:3", "1:2\n", " 1:2", "a:b", "١:٢")) {
            assertFalse("Expected invalid cursor '$bad'", Phase2Plan3Limits.isValidCursor(bad))
        }

        // Valid boundaries
        assertEquals(1, PhotosListRequestPayload(1, "").limit)
        assertEquals(100, PhotosListRequestPayload.fromJsonObject(
            Json.parseToJsonElement("""{"limit":100,"cursor":"0:0"}""").jsonObject,
        ).limit)
        val ids20 = (1..20).map { it.toString() }
        val items100 = (1..Phase2Plan3Limits.LIST_LIMIT_MAX).map { i ->
            PhotoItemPayload(i.toString(), "p$i.jpg", "image/jpeg", 0, 0, 0, 0)
        }
        val items101 = items100 + PhotoItemPayload("101", "p101.jpg", "image/jpeg", 0, 0, 0, 0)
        assertEquals(
            Phase2Plan3Limits.LIST_LIMIT_MAX,
            PhotosListResponsePayload(true, false, items100, "", false)
                .toJsonObject().getValue("photos").jsonArray.size,
        )
        assertEquals(
            Phase2Plan3Limits.LIST_LIMIT_MAX,
            PhotosListResponsePayload.fromJsonObject(
                PhotosListResponsePayload(true, false, items100, "", false).toJsonObject(),
            ).photos.size,
        )
        assertEquals(20, PhotoThumbnailRequestPayload(ids20, 96).toJsonObject().getValue("photo_ids").jsonArray.size)
        assertEquals(512, PhotoThumbnailRequestPayload(listOf("1"), 512).maxDim)

        val exactB64 = Base64.getEncoder().encodeToString(ByteArray(Phase2Plan3Limits.THUMB_MAX_BYTES) { 0x41 })
        val overB64 = Base64.getEncoder().encodeToString(ByteArray(Phase2Plan3Limits.THUMB_MAX_BYTES + 1) { 0x41 })
        assertEquals(
            "42",
            PhotoThumbnailResponsePayload("42", "image/jpeg", 256, 192, exactB64, "")
                .toJsonObject().getValue("photo_id").jsonPrimitive.content,
        )
        for (err in listOf("not_found", "permission_denied", "decode_error")) {
            assertEquals(
                err,
                PhotoThumbnailResponsePayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"photo_id":"42","mime_type":"","width":0,"height":0,"data_b64":"","error":"$err"}""",
                    ).jsonObject,
                ).error,
            )
        }

        val badCases: List<Pair<String, () -> Unit>> = listOf(
            "limit 0" to { PhotosListRequestPayload(0, "").toJsonObject() },
            "limit 101" to { PhotosListRequestPayload(101, "").toJsonObject() },
            "limit bool" to {
                PhotosListRequestPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"limit":true,"cursor":""}""").jsonObject,
                )
            },
            "bad cursor" to { PhotosListRequestPayload(10, "bad").toJsonObject() },
            "blank photo_id in item" to {
                PhotoItemPayload("  ", "a.jpg", "image/jpeg", 0, 0, 0, 0).toJsonObject()
            },
            "negative size_bytes" to {
                PhotoItemPayload("1", "a.jpg", "image/jpeg", -1, 0, 0, 0).toJsonObject()
            },
            "negative width" to {
                PhotoItemPayload("1", "a.jpg", "image/jpeg", 0, -1, 0, 0).toJsonObject()
            },
            "negative height" to {
                PhotoItemPayload("1", "a.jpg", "image/jpeg", 0, 0, -1, 0).toJsonObject()
            },
            "negative date_taken_ms" to {
                PhotoItemPayload("1", "a.jpg", "image/jpeg", 0, 0, 0, -1).toJsonObject()
            },
            "bad next_cursor" to {
                PhotosListResponsePayload(true, false, emptyList(), "bad", false).toJsonObject()
            },
            "photos_list_response 101 items" to {
                PhotosListResponsePayload(true, false, items101, "", false).toJsonObject()
            },
            "photos_list_response 101 items fromJsonObject" to {
                val arrJson = items101.joinToString(",") {
                    """{"photo_id":"${it.photoId}","filename":"${it.filename}","mime_type":"image/jpeg","size_bytes":0,"width":0,"height":0,"date_taken_ms":0}"""
                }
                PhotosListResponsePayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"permission_granted":true,"partial_access":false,"photos":[$arrJson],"next_cursor":"","has_more":false}""",
                    ).jsonObject,
                )
            },
            "thumb empty ids" to { PhotoThumbnailRequestPayload(emptyList(), 256).toJsonObject() },
            "thumb 21 ids" to { PhotoThumbnailRequestPayload(ids20 + "21", 256).toJsonObject() },
            "thumb blank id" to { PhotoThumbnailRequestPayload(listOf("  "), 256).toJsonObject() },
            "thumb dim 95" to { PhotoThumbnailRequestPayload(listOf("1"), 95).toJsonObject() },
            "thumb dim 513" to { PhotoThumbnailRequestPayload(listOf("1"), 513).toJsonObject() },
            "thumb over 49152 bytes" to {
                PhotoThumbnailResponsePayload("42", "image/jpeg", 10, 10, overB64, "").toJsonObject()
            },
            "thumb over max b64 chars pre-decode" to {
                PhotoThumbnailResponsePayload(
                    "42",
                    "image/jpeg",
                    10,
                    10,
                    "A".repeat(Phase2Plan3Limits.THUMB_MAX_B64_CHARS + 4),
                    "",
                ).toJsonObject()
            },
            "thumb invalid base64" to {
                PhotoThumbnailResponsePayload("42", "image/jpeg", 10, 10, "not!base64", "").toJsonObject()
            },
            "thumb newline base64" to {
                PhotoThumbnailResponsePayload("42", "image/jpeg", 10, 10, "YWJj\n", "").toJsonObject()
            },
            "thumb error with data" to {
                PhotoThumbnailResponsePayload("42", "", 0, 0, "YWJj", "not_found").toJsonObject()
            },
            "thumb invalid error" to {
                PhotoThumbnailResponsePayload("42", "", 0, 0, "", "timeout").toJsonObject()
            },
            "thumb blank photo_id" to {
                PhotoThumbnailResponsePayload("", "", 0, 0, "", "not_found").toJsonObject()
            },
            "download invalid transfer_id" to {
                PhotoDownloadRequestPayload("bad id", "42").toJsonObject()
            },
            "download blank photo_id" to {
                PhotoDownloadRequestPayload("tx-1", "   ").toJsonObject()
            },
            "photos_changed bad reason" to {
                PhotosChangedPayload("deleted").toJsonObject()
            },
            "photos_list_response bool check" to {
                PhotosListResponsePayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"permission_granted":1,"partial_access":false,"photos":[],"next_cursor":"","has_more":false}""",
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
}
