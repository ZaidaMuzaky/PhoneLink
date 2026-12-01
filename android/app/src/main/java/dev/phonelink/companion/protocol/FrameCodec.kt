package dev.phonelink.companion.protocol

import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction

object FrameCodec {
    const val MAX_FRAME_BYTES: Int = 1_048_576

    private val wireJson = Json {
        encodeDefaults = true
        prettyPrint = false
    }

    fun encode(envelope: Envelope): ByteArray {
        if (envelope.v != 1) {
            throw ProtocolException("Unsupported protocol version: ${envelope.v}")
        }
        if (envelope.id.isEmpty()) {
            throw ProtocolException("Envelope 'id' must be non-empty")
        }
        if (envelope.type.isEmpty()) {
            throw ProtocolException("Envelope 'type' must be non-empty")
        }

        val body = try {
            wireJson.encodeToString(Envelope.serializer(), envelope).toByteArray(Charsets.UTF_8)
        } catch (e: SerializationException) {
            throw ProtocolException("Failed to serialize frame JSON: ${e.message}", e)
        }

        val length = body.size
        if (length <= 0 || length > MAX_FRAME_BYTES) {
            throw ProtocolException("Encoded frame length $length outside valid range 1..$MAX_FRAME_BYTES")
        }

        val frame = ByteArray(4 + length)
        frame[0] = ((length ushr 24) and 0xFF).toByte()
        frame[1] = ((length ushr 16) and 0xFF).toByte()
        frame[2] = ((length ushr 8) and 0xFF).toByte()
        frame[3] = (length and 0xFF).toByte()
        System.arraycopy(body, 0, frame, 4, length)
        return frame
    }

    fun read(input: InputStream, maxBytes: Int = MAX_FRAME_BYTES): Envelope {
        val header = ByteArray(4)
        readExactly(input, header, "Unexpected EOF while reading frame header")

        val len = ((header[0].toInt() and 0xFF) shl 24) or
            ((header[1].toInt() and 0xFF) shl 16) or
            ((header[2].toInt() and 0xFF) shl 8) or
            (header[3].toInt() and 0xFF)

        if (len <= 0 || len > maxBytes) {
            throw ProtocolException("Invalid frame length: $len (allowed: 1..$maxBytes)")
        }

        val body = ByteArray(len)
        readExactly(input, body, "Unexpected EOF while reading frame payload")

        val text = try {
            Charsets.UTF_8
                .newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(body))
                .toString()
        } catch (e: CharacterCodingException) {
            throw ProtocolException("Frame payload is not valid UTF-8", e)
        }

        val root = try {
            wireJson.parseToJsonElement(text)
        } catch (e: Exception) {
            throw ProtocolException("Frame payload is not valid JSON: ${e.message}", e)
        }

        if (root !is JsonObject) {
            throw ProtocolException("Frame envelope must be a JSON object")
        }

        val vElem = root["v"] as? JsonPrimitive
        if (vElem == null || vElem.isString || vElem.content.toIntOrNull() != 1) {
            throw ProtocolException("Unsupported protocol version: ${root["v"]}")
        }

        val idElem = root["id"] as? JsonPrimitive
        if (idElem == null || !idElem.isString || idElem.content.isEmpty()) {
            throw ProtocolException("Envelope 'id' must be a non-empty string")
        }

        val typeElem = root["type"] as? JsonPrimitive
        if (typeElem == null || !typeElem.isString || typeElem.content.isEmpty()) {
            throw ProtocolException("Envelope 'type' must be a non-empty string")
        }

        val tsElem = root["ts"] as? JsonPrimitive
        val ts = if (tsElem != null && !tsElem.isString) tsElem.content.toLongOrNull() else null
        if (ts == null) {
            throw ProtocolException("Envelope 'ts' must be an integer Unix millisecond timestamp")
        }

        val payload = root["payload"] as? JsonObject
            ?: throw ProtocolException("Envelope 'payload' must be a JSON object")

        return Envelope(
            v = 1,
            id = idElem.content,
            type = typeElem.content,
            ts = ts,
            payload = payload,
        )
    }

    private fun readExactly(input: InputStream, buffer: ByteArray, eofMessage: String) {
        var offset = 0
        while (offset < buffer.size) {
            val read = input.read(buffer, offset, buffer.size - offset)
            if (read < 0) {
                throw ProtocolException(eofMessage)
            }
            offset += read
        }
    }
}
