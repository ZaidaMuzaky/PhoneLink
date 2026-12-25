package dev.phonelink.companion

import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.FrameCodec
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

class FrameCodecTest {

    private fun loadVectorsText(): String {
        val stream = javaClass.classLoader?.getResourceAsStream("control_frames.json")
        assertNotNull("control_frames.json must be on test classpath", stream)
        return stream!!.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    private fun ByteArray.toLowerHex(): String =
        joinToString(separator = "") { b -> "%02x".format(b.toInt() and 0xFF) }

    private fun String.hexToBytes(): ByteArray {
        require(length % 2 == 0) { "Hex string must have even length" }
        return ByteArray(length / 2) { index ->
            substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }
    }

    @Test
    fun validVectorsEncodeAndDecodeExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val valid = root.getValue("valid").jsonArray
        assertEquals(49, valid.size)

        for (item in valid) {
            val obj = item.jsonObject
            val name = obj.getValue("name").jsonPrimitive.content
            val msgObj = obj.getValue("message").jsonObject
            val expectedHex = obj.getValue("frame_hex").jsonPrimitive.content

            val envelope = Envelope(
                v = msgObj.getValue("v").jsonPrimitive.int,
                id = msgObj.getValue("id").jsonPrimitive.content,
                type = msgObj.getValue("type").jsonPrimitive.content,
                ts = msgObj.getValue("ts").jsonPrimitive.long,
                payload = msgObj.getValue("payload").jsonObject,
            )

            val encoded = FrameCodec.encode(envelope)
            assertEquals("Encoded hex mismatch for vector '$name'", expectedHex, encoded.toLowerHex())

            val decoded = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            assertEquals("Decoded envelope mismatch for vector '$name'", envelope, decoded)
        }
    }

    @Test
    fun invalidFrameLengthsThrowProtocolException() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val invalidLengths = root.getValue("invalid_frame_lengths").jsonArray
        assertEquals(3, invalidLengths.size)

        for (entry in invalidLengths) {
            val lengthLong = entry.jsonPrimitive.long
            val header = byteArrayOf(
                ((lengthLong ushr 24) and 0xFFL).toByte(),
                ((lengthLong ushr 16) and 0xFFL).toByte(),
                ((lengthLong ushr 8) and 0xFFL).toByte(),
                (lengthLong and 0xFFL).toByte(),
            )
            try {
                FrameCodec.read(ByteArrayInputStream(header))
                fail("Expected ProtocolException for invalid length $lengthLong")
            } catch (_: ProtocolException) {
                // Expected
            }
        }
    }

    @Test
    fun wrongVersionThrowsProtocolException() {
        val jsonBytes = """{"v":2,"id":"abc","type":"ping","ts":1733068800000,"payload":{}}"""
            .toByteArray(Charsets.UTF_8)
        val frame = buildRawFrame(jsonBytes)
        try {
            FrameCodec.read(ByteArrayInputStream(frame))
            fail("Expected ProtocolException for v=2")
        } catch (_: ProtocolException) {
            // Expected
        }
    }

    @Test
    fun nonObjectPayloadThrowsProtocolException() {
        val arrayPayload = """{"v":1,"id":"abc","type":"ping","ts":1733068800000,"payload":[]}"""
            .toByteArray(Charsets.UTF_8)
        try {
            FrameCodec.read(ByteArrayInputStream(buildRawFrame(arrayPayload)))
            fail("Expected ProtocolException for array payload")
        } catch (_: ProtocolException) {
            // Expected
        }

        val nullPayload = """{"v":1,"id":"abc","type":"ping","ts":1733068800000,"payload":null}"""
            .toByteArray(Charsets.UTF_8)
        try {
            FrameCodec.read(ByteArrayInputStream(buildRawFrame(nullPayload)))
            fail("Expected ProtocolException for null payload")
        } catch (_: ProtocolException) {
            // Expected
        }
    }

    @Test
    fun invalidUtf8ThrowsProtocolException() {
        val badUtf8 = byteArrayOf(0xFF.toByte(), 0xFE.toByte(), 0xFD.toByte(), 0xFC.toByte())
        try {
            FrameCodec.read(ByteArrayInputStream(buildRawFrame(badUtf8)))
            fail("Expected ProtocolException for invalid UTF-8")
        } catch (_: ProtocolException) {
            // Expected
        }
    }

    @Test
    fun truncatedBodyThrowsProtocolException() {
        val headerAndShortBody = byteArrayOf(0x00, 0x00, 0x00, 0x0A, 0x7B, 0x7D)
        try {
            FrameCodec.read(ByteArrayInputStream(headerAndShortBody))
            fail("Expected ProtocolException for truncated body")
        } catch (_: ProtocolException) {
            // Expected
        }
    }

    private fun buildRawFrame(body: ByteArray): ByteArray {
        val len = body.size
        val out = ByteArray(4 + len)
        out[0] = ((len ushr 24) and 0xFF).toByte()
        out[1] = ((len ushr 16) and 0xFF).toByte()
        out[2] = ((len ushr 8) and 0xFF).toByte()
        out[3] = (len and 0xFF).toByte()
        System.arraycopy(body, 0, out, 4, len)
        return out
    }
}
