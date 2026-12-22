package dev.phonelink.companion

import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.TransferFrame
import dev.phonelink.companion.protocol.TransferFrameCodec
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

class TransferFrameCodecTest {

    private fun loadVectorsText(): String {
        val stream = javaClass.classLoader?.getResourceAsStream("transfer_frames.json")
        assertNotNull("transfer_frames.json must be on test classpath", stream)
        return stream!!.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    private fun ByteArray.toLowerHex(): String =
        joinToString(separator = "") { b -> "%02x".format(b.toInt() and 0xFF) }

    private fun String.hexToBytes(): ByteArray =
        ByteArray(length / 2) { index ->
            substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }

    @Test
    fun validTransferVectorsEncodeAndDecodeExactBytes() {
        assertEquals(0x00, TransferFrameCodec.FLAG_DATA)
        assertEquals(0x01, TransferFrameCodec.FLAG_EOF)
        assertEquals(0x02, TransferFrameCodec.FLAG_ABORT)
        assertEquals(9, TransferFrameCodec.HEADER_OVERHEAD)
        assertEquals(9, TransferFrameCodec.MIN_TRANSFER_FRAME_BYTES)
        assertEquals(1_048_576, TransferFrameCodec.MAX_TRANSFER_FRAME_BYTES)
        assertEquals(65_536, TransferFrameCodec.DEFAULT_CHUNK_BYTES)

        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val valid = root.getValue("valid").jsonArray
        assertEquals(3, valid.size)

        for (item in valid) {
            val obj = item.jsonObject
            val name = obj.getValue("name").jsonPrimitive.content
            val flags = obj.getValue("flags").jsonPrimitive.int
            val offset = obj.getValue("offset").jsonPrimitive.long
            val data = obj.getValue("data_hex").jsonPrimitive.content.hexToBytes()
            val expectedHex = obj.getValue("frame_hex").jsonPrimitive.content

            val frame = TransferFrame(flags = flags, offset = offset, data = data)
            val encoded = TransferFrameCodec.encode(frame)
            assertEquals("Encoded hex mismatch for '$name'", expectedHex, encoded.toLowerHex())

            val decoded = TransferFrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            assertEquals("Decoded frame mismatch for '$name'", frame, decoded)
        }
    }

    @Test
    fun invalidLengthsFlagsAndPayloadSizesRejectedBeforePayload() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject

        for (entry in root.getValue("invalid_frame_lengths").jsonArray) {
            val lengthLong = entry.jsonPrimitive.long
            val header = byteArrayOf(
                ((lengthLong ushr 24) and 0xFFL).toByte(),
                ((lengthLong ushr 16) and 0xFFL).toByte(),
                ((lengthLong ushr 8) and 0xFFL).toByte(),
                (lengthLong and 0xFFL).toByte(),
            )
            try {
                TransferFrameCodec.read(ByteArrayInputStream(header))
                fail("Expected ProtocolException for invalid length $lengthLong")
            } catch (_: ProtocolException) {
                // Expected
            }
        }

        for (entry in root.getValue("invalid_flags").jsonArray) {
            val flag = entry.jsonPrimitive.int
            val headerOnly = ByteBuffer.allocate(13)
                .putInt(41)
                .put(flag.toByte())
                .putLong(0L)
                .array()
            try {
                TransferFrameCodec.read(ByteArrayInputStream(headerOnly))
                fail("Expected ProtocolException for invalid flag $flag")
            } catch (_: ProtocolException) {
                // Expected
            }
        }

        fun checkBadPayloadLengths(key: String, flag: Int) {
            for (entry in root.getValue(key).jsonArray) {
                val payloadLen = entry.jsonPrimitive.int
                val headerOnly = ByteBuffer.allocate(13)
                    .putInt(TransferFrameCodec.HEADER_OVERHEAD + payloadLen)
                    .put(flag.toByte())
                    .putLong(0L)
                    .array()
                try {
                    TransferFrameCodec.read(ByteArrayInputStream(headerOnly))
                    fail("Expected ProtocolException for $key len=$payloadLen")
                } catch (_: ProtocolException) {
                    // Expected
                }
                try {
                    TransferFrameCodec.encode(TransferFrame(flag, 0L, ByteArray(payloadLen)))
                    fail("Expected ProtocolException for encode $key len=$payloadLen")
                } catch (_: ProtocolException) {
                    // Expected
                }
            }
        }

        checkBadPayloadLengths("invalid_data_payload_lengths", TransferFrameCodec.FLAG_DATA)
        checkBadPayloadLengths("invalid_eof_payload_lengths", TransferFrameCodec.FLAG_EOF)
        checkBadPayloadLengths("invalid_abort_payload_lengths", TransferFrameCodec.FLAG_ABORT)
    }

    @Test
    fun truncatedAndInvalidEncodeThrowProtocolException() {
        try {
            TransferFrameCodec.read(ByteArrayInputStream(byteArrayOf(0x00, 0x00)))
            fail("Expected ProtocolException for truncated header")
        } catch (_: ProtocolException) {
            // Expected
        }

        val truncatedPayload = ByteBuffer.allocate(15)
            .putInt(15)
            .put(TransferFrameCodec.FLAG_DATA.toByte())
            .putLong(0L)
            .put(byteArrayOf(0x01, 0x02))
            .array()
        try {
            TransferFrameCodec.read(ByteArrayInputStream(truncatedPayload))
            fail("Expected ProtocolException for truncated payload")
        } catch (_: ProtocolException) {
            // Expected
        }

        val badEncodes = listOf(
            TransferFrame(flags = 3, offset = 0L, data = byteArrayOf()),
            TransferFrame(flags = 4, offset = 0L, data = byteArrayOf(1)),
            TransferFrame(flags = 0, offset = -1L, data = byteArrayOf(1)),
        )
        for (bad in badEncodes) {
            try {
                TransferFrameCodec.encode(bad)
                fail("Expected ProtocolException for $bad")
            } catch (_: ProtocolException) {
                // Expected
            }
        }
    }
}
