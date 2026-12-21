package dev.phonelink.companion

import dev.phonelink.companion.protocol.MediaFrame
import dev.phonelink.companion.protocol.MediaFrameCodec
import dev.phonelink.companion.protocol.ProtocolException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream
import java.nio.ByteBuffer

class MediaFrameCodecTest {

    private fun loadVectorsText(): String {
        val stream = javaClass.classLoader?.getResourceAsStream("media_frames.json")
        assertNotNull("media_frames.json must be on test classpath", stream)
        return stream!!.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    private fun ByteArray.toLowerHex(): String =
        joinToString(separator = "") { b -> "%02x".format(b.toInt() and 0xFF) }

    private fun String.hexToBytes(): ByteArray =
        ByteArray(length / 2) { index ->
            substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }

    @Test
    fun validMediaVectorsEncodeAndDecodeExactBytes() {
        assertEquals(0x01, MediaFrameCodec.FLAG_KEYFRAME)
        assertEquals(0x02, MediaFrameCodec.FLAG_CONFIG)
        assertEquals(0x03, MediaFrameCodec.VALID_FLAGS_MASK)
        assertEquals(9, MediaFrameCodec.HEADER_OVERHEAD)
        assertEquals(4_194_304, MediaFrameCodec.MAX_MEDIA_FRAME_BYTES)

        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val valid = root.getValue("valid").jsonArray
        assertEquals(3, valid.size)

        for (item in valid) {
            val obj = item.jsonObject
            val name = obj.getValue("name").jsonPrimitive.content
            val flags = obj.getValue("flags").jsonPrimitive.int
            val ptsUs = obj.getValue("pts_us").jsonPrimitive.long
            val data = obj.getValue("data_hex").jsonPrimitive.content.hexToBytes()
            val expectedHex = obj.getValue("frame_hex").jsonPrimitive.content

            val frame = MediaFrame(flags = flags, ptsUs = ptsUs, data = data)
            val encoded = MediaFrameCodec.encode(frame)
            assertEquals("Encoded hex mismatch for '$name'", expectedHex, encoded.toLowerHex())

            val decoded = MediaFrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            assertEquals("Decoded frame mismatch for '$name'", frame, decoded)
        }
    }

    @Test
    fun invalidFrameLengthsAndFlagsThrowProtocolExceptionBeforePayload() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val invalidLengths = root.getValue("invalid_frame_lengths").jsonArray
        for (entry in invalidLengths) {
            val lengthLong = entry.jsonPrimitive.long
            val header = byteArrayOf(
                ((lengthLong ushr 24) and 0xFFL).toByte(),
                ((lengthLong ushr 16) and 0xFFL).toByte(),
                ((lengthLong ushr 8) and 0xFFL).toByte(),
                (lengthLong and 0xFFL).toByte(),
            )
            try {
                MediaFrameCodec.read(ByteArrayInputStream(header))
                fail("Expected ProtocolException for invalid length $lengthLong")
            } catch (_: ProtocolException) {
                // Expected
            }
        }

        val invalidFlags = root.getValue("invalid_flags").jsonArray
        for (entry in invalidFlags) {
            val flag = entry.jsonPrimitive.int
            val headerOnly = ByteBuffer.allocate(13)
                .putInt(12)
                .put(flag.toByte())
                .putLong(0L)
                .array()
            try {
                MediaFrameCodec.read(ByteArrayInputStream(headerOnly))
                fail("Expected ProtocolException for invalid flag $flag")
            } catch (_: ProtocolException) {
                // Expected
            }
        }
    }

    @Test
    fun truncatedAndInvalidEncodeThrowProtocolException() {
        try {
            MediaFrameCodec.read(ByteArrayInputStream(byteArrayOf(0x00, 0x00)))
            fail("Expected ProtocolException for truncated header")
        } catch (_: ProtocolException) {
            // Expected
        }

        val truncatedPayload = ByteBuffer.allocate(15)
            .putInt(15)
            .put(0.toByte())
            .putLong(100L)
            .put(byteArrayOf(0x01, 0x02))
            .array()
        try {
            MediaFrameCodec.read(ByteArrayInputStream(truncatedPayload))
            fail("Expected ProtocolException for truncated payload")
        } catch (_: ProtocolException) {
            // Expected
        }

        val badEncodes = listOf(
            MediaFrame(flags = 4, ptsUs = 0L, data = byteArrayOf(1)),
            MediaFrame(flags = 0, ptsUs = -1L, data = byteArrayOf(1)),
            MediaFrame(flags = 0, ptsUs = 0L, data = byteArrayOf()),
        )
        for (bad in badEncodes) {
            try {
                MediaFrameCodec.encode(bad)
                fail("Expected ProtocolException for $bad")
            } catch (_: ProtocolException) {
                // Expected
            }
        }
    }
}
