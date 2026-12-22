package dev.phonelink.companion.protocol

import dev.phonelink.companion.clipboard.sha256Hex
import dev.phonelink.companion.transfer.TransferNaming
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import java.util.UUID

object Phase2Plan2Limits {
    const val MAX_CLIPBOARD_TEXT_BYTES: Int = 262_144
    const val MAX_CLIPBOARD_IMAGE_BYTES: Long = 20_971_520L

    val CONTENT_TYPES: Set<String> = setOf("text", "image")
    val IMAGE_MIME_TYPES: Set<String> = setOf("image/png", "image/jpeg", "image/webp")
    val SOURCES: Set<String> = setOf("desktop", "android")
    val SHA256_REGEX = Regex("^[0-9a-f]{64}\\z")
}

data class ClipboardSyncPayload(
    val contentType: String,
    val text: String,
    val mimeType: String,
    val sizeBytes: Long,
    val contentHash: String,
    val transferId: String = "",
    val source: String,
) {
    fun validate() {
        if (contentType !in Phase2Plan2Limits.CONTENT_TYPES) {
            throw ProtocolException(
                "Invalid clipboard content_type '$contentType'; expected one of ${Phase2Plan2Limits.CONTENT_TYPES.sorted()}",
            )
        }
        if (source !in Phase2Plan2Limits.SOURCES) {
            throw ProtocolException(
                "Invalid clipboard source '$source'; expected one of ${Phase2Plan2Limits.SOURCES.sorted()}",
            )
        }
        if (!Phase2Plan2Limits.SHA256_REGEX.matches(contentHash)) {
            throw ProtocolException(
                "Field 'content_hash' must be 64 lowercase hex chars, got '$contentHash'",
            )
        }

        if (contentType == "text") {
            if (mimeType != "text/plain") {
                throw ProtocolException(
                    "Text clipboard_sync requires mime_type 'text/plain', got '$mimeType'",
                )
            }
            if (transferId.isNotEmpty()) {
                throw ProtocolException(
                    "Text clipboard_sync requires empty transfer_id, got '$transferId'",
                )
            }
            val encoded = text.toByteArray(Charsets.UTF_8)
            val actualSize = encoded.size.toLong()
            if (actualSize > Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES.toLong()) {
                throw ProtocolException(
                    "Text clipboard_sync exceeds ${Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES} UTF-8 bytes (got $actualSize)",
                )
            }
            if (sizeBytes !in 0L..Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES.toLong()) {
                throw ProtocolException(
                    "Text clipboard_sync size_bytes must be in 0..${Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES}, got $sizeBytes",
                )
            }
            if (sizeBytes != actualSize) {
                throw ProtocolException(
                    "Text clipboard_sync size_bytes $sizeBytes does not match UTF-8 length $actualSize",
                )
            }
            val expectedHash = sha256Hex(encoded)
            if (contentHash != expectedHash) {
                throw ProtocolException(
                    "Text clipboard_sync content_hash mismatch: expected $expectedHash, got $contentHash",
                )
            }
        } else {
            if (text.isNotEmpty()) {
                throw ProtocolException("Image clipboard_sync requires empty 'text'")
            }
            if (mimeType !in Phase2Plan2Limits.IMAGE_MIME_TYPES) {
                throw ProtocolException(
                    "Invalid clipboard image mime_type '$mimeType'; expected one of ${Phase2Plan2Limits.IMAGE_MIME_TYPES.sorted()}",
                )
            }
            if (sizeBytes !in 1L..Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES) {
                throw ProtocolException(
                    "Image clipboard_sync size_bytes must be in 1..${Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES}, got $sizeBytes",
                )
            }
            if (!TransferNaming.isValidTransferId(transferId)) {
                throw ProtocolException("Invalid transfer_id '$transferId'")
            }
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("content_type", JsonPrimitive(contentType))
            put("text", JsonPrimitive(text))
            put("mime_type", JsonPrimitive(mimeType))
            put("size_bytes", JsonPrimitive(sizeBytes))
            put("content_hash", JsonPrimitive(contentHash))
            put("transfer_id", JsonPrimitive(transferId))
            put("source", JsonPrimitive(source))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.CLIPBOARD_SYNC,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): ClipboardSyncPayload {
            val payload = ClipboardSyncPayload(
                contentType = requireString(obj, "content_type"),
                text = requireString(obj, "text"),
                mimeType = requireString(obj, "mime_type"),
                sizeBytes = requireLong(obj, "size_bytes"),
                contentHash = requireString(obj, "content_hash"),
                transferId = requireString(obj, "transfer_id"),
                source = requireString(obj, "source"),
            )
            payload.validate()
            return payload
        }
    }
}

private fun requireLong(obj: JsonObject, key: String): Long {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be an integer")
    }
    return elem.content.toLongOrNull()
        ?: throw ProtocolException("Field '$key' must be an integer")
}

private fun requireString(obj: JsonObject, key: String): String {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || !elem.isString) {
        throw ProtocolException("Field '$key' must be a string")
    }
    return elem.content
}
