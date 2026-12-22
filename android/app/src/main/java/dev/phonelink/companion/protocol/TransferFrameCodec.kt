package dev.phonelink.companion.protocol

import java.io.InputStream
import java.nio.ByteBuffer

data class TransferFrame(
    val flags: Int,
    val offset: Long,
    val data: ByteArray,
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is TransferFrame) return false
        return flags == other.flags && offset == other.offset && data.contentEquals(other.data)
    }

    override fun hashCode(): Int {
        var result = flags
        result = 31 * result + offset.hashCode()
        result = 31 * result + data.contentHashCode()
        return result
    }
}

object TransferFrameCodec {
    const val FLAG_DATA: Int = 0x00
    const val FLAG_EOF: Int = 0x01
    const val FLAG_ABORT: Int = 0x02
    const val VALID_FLAGS_MASK: Int = 0x03
    const val HEADER_OVERHEAD: Int = 9
    const val MIN_TRANSFER_FRAME_BYTES: Int = HEADER_OVERHEAD
    const val MAX_TRANSFER_FRAME_BYTES: Int = 1_048_576
    const val DEFAULT_CHUNK_BYTES: Int = 65_536
    const val SHA256_BYTES: Int = 32

    private fun validateFlagsAndPayloadLen(flags: Int, payloadLen: Int) {
        if ((flags and VALID_FLAGS_MASK.inv()) != 0 || flags == 0x03) {
            throw ProtocolException(
                "Invalid transfer frame flags: 0x${flags.toString(16)} (expected 0x00, 0x01, or 0x02)",
            )
        }
        when (flags) {
            FLAG_DATA -> if (payloadLen < 1) {
                throw ProtocolException("Transfer DATA frame payload must be non-empty")
            }
            FLAG_EOF -> if (payloadLen != SHA256_BYTES) {
                throw ProtocolException(
                    "Transfer EOF frame payload must be $SHA256_BYTES bytes, got $payloadLen",
                )
            }
            FLAG_ABORT -> if (payloadLen != 0) {
                throw ProtocolException(
                    "Transfer ABORT frame payload must be 0 bytes, got $payloadLen",
                )
            }
        }
    }

    fun encode(frame: TransferFrame): ByteArray {
        if (frame.offset < 0L) {
            throw ProtocolException("Transfer offset must be >= 0, got ${frame.offset}")
        }
        validateFlagsAndPayloadLen(frame.flags, frame.data.size)

        val frameLen = HEADER_OVERHEAD + frame.data.size
        if (frameLen < MIN_TRANSFER_FRAME_BYTES || frameLen > MAX_TRANSFER_FRAME_BYTES) {
            throw ProtocolException(
                "Transfer frame length $frameLen outside valid range $MIN_TRANSFER_FRAME_BYTES..$MAX_TRANSFER_FRAME_BYTES",
            )
        }

        val buffer = ByteBuffer.allocate(4 + frameLen)
        buffer.putInt(frameLen)
        buffer.put(frame.flags.toByte())
        buffer.putLong(frame.offset)
        buffer.put(frame.data)
        return buffer.array()
    }

    fun read(input: InputStream, maxBytes: Int = MAX_TRANSFER_FRAME_BYTES): TransferFrame {
        val lenBytes = ByteArray(4)
        readExactly(input, lenBytes, "Unexpected EOF while reading transfer frame length")

        val lenUnsigned = ((lenBytes[0].toLong() and 0xFFL) shl 24) or
            ((lenBytes[1].toLong() and 0xFFL) shl 16) or
            ((lenBytes[2].toLong() and 0xFFL) shl 8) or
            (lenBytes[3].toLong() and 0xFFL)

        if (lenUnsigned < MIN_TRANSFER_FRAME_BYTES.toLong() || lenUnsigned > maxBytes.toLong()) {
            throw ProtocolException(
                "Invalid transfer frame length: $lenUnsigned (allowed: $MIN_TRANSFER_FRAME_BYTES..$maxBytes)",
            )
        }

        val meta = ByteArray(HEADER_OVERHEAD)
        readExactly(input, meta, "Unexpected EOF while reading transfer frame header")

        val flags = meta[0].toInt() and 0xFF
        val payloadLen = (lenUnsigned - HEADER_OVERHEAD.toLong()).toInt()
        validateFlagsAndPayloadLen(flags, payloadLen)

        val offset = ByteBuffer.wrap(meta, 1, 8).long
        if (offset < 0L) {
            throw ProtocolException("Transfer frame offset must be >= 0, got $offset")
        }

        if (payloadLen == 0) {
            return TransferFrame(flags = flags, offset = offset, data = ByteArray(0))
        }

        val data = ByteArray(payloadLen)
        readExactly(input, data, "Unexpected EOF while reading transfer frame payload")
        return TransferFrame(flags = flags, offset = offset, data = data)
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
