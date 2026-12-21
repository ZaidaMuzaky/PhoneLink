package dev.phonelink.companion.protocol

import java.io.InputStream
import java.nio.ByteBuffer

data class MediaFrame(
    val flags: Int,
    val ptsUs: Long,
    val data: ByteArray,
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is MediaFrame) return false
        return flags == other.flags && ptsUs == other.ptsUs && data.contentEquals(other.data)
    }

    override fun hashCode(): Int {
        var result = flags
        result = 31 * result + ptsUs.hashCode()
        result = 31 * result + data.contentHashCode()
        return result
    }
}

object MediaFrameCodec {
    const val FLAG_KEYFRAME: Int = 0x01
    const val FLAG_CONFIG: Int = 0x02
    const val VALID_FLAGS_MASK: Int = 0x03
    const val HEADER_OVERHEAD: Int = 9
    const val MIN_MEDIA_FRAME_BYTES: Int = HEADER_OVERHEAD + 1
    const val MAX_MEDIA_FRAME_BYTES: Int = 4_194_304

    fun encode(frame: MediaFrame): ByteArray {
        if ((frame.flags and VALID_FLAGS_MASK.inv()) != 0) {
            throw ProtocolException(
                "Invalid media flags: 0x${frame.flags.toString(16)} (reserved bits must be 0)",
            )
        }
        if (frame.ptsUs < 0L) {
            throw ProtocolException("Media ptsUs must be >= 0, got ${frame.ptsUs}")
        }
        if (frame.data.isEmpty()) {
            throw ProtocolException("Media frame payload must be non-empty")
        }
        val frameLen = HEADER_OVERHEAD + frame.data.size
        if (frameLen < MIN_MEDIA_FRAME_BYTES || frameLen > MAX_MEDIA_FRAME_BYTES) {
            throw ProtocolException(
                "Media frame length $frameLen outside valid range $MIN_MEDIA_FRAME_BYTES..$MAX_MEDIA_FRAME_BYTES",
            )
        }

        val buffer = ByteBuffer.allocate(4 + frameLen)
        buffer.putInt(frameLen)
        buffer.put(frame.flags.toByte())
        buffer.putLong(frame.ptsUs)
        buffer.put(frame.data)
        return buffer.array()
    }

    fun read(input: InputStream, maxBytes: Int = MAX_MEDIA_FRAME_BYTES): MediaFrame {
        val lenBytes = ByteArray(4)
        readExactly(input, lenBytes, "Unexpected EOF while reading media frame length")

        val lenUnsigned = ((lenBytes[0].toLong() and 0xFFL) shl 24) or
            ((lenBytes[1].toLong() and 0xFFL) shl 16) or
            ((lenBytes[2].toLong() and 0xFFL) shl 8) or
            (lenBytes[3].toLong() and 0xFFL)

        if (lenUnsigned < MIN_MEDIA_FRAME_BYTES.toLong() || lenUnsigned > maxBytes.toLong()) {
            throw ProtocolException(
                "Invalid media frame length: $lenUnsigned (allowed: $MIN_MEDIA_FRAME_BYTES..$maxBytes)",
            )
        }

        val meta = ByteArray(HEADER_OVERHEAD)
        readExactly(input, meta, "Unexpected EOF while reading media frame header")

        val flags = meta[0].toInt() and 0xFF
        if ((flags and VALID_FLAGS_MASK.inv()) != 0) {
            throw ProtocolException(
                "Invalid media frame flags: 0x${flags.toString(16)} (reserved bits must be 0)",
            )
        }

        val ptsUs = ByteBuffer.wrap(meta, 1, 8).long
        if (ptsUs < 0L) {
            throw ProtocolException("Media frame ptsUs must be >= 0, got $ptsUs")
        }

        val payloadLen = (lenUnsigned - HEADER_OVERHEAD.toLong()).toInt()
        val data = ByteArray(payloadLen)
        readExactly(input, data, "Unexpected EOF while reading media frame payload")

        return MediaFrame(flags = flags, ptsUs = ptsUs, data = data)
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
