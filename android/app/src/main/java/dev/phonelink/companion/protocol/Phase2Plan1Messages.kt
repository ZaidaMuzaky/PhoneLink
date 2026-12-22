package dev.phonelink.companion.protocol

import dev.phonelink.companion.transfer.TransferNaming
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import java.util.UUID

object Phase2Plan1Limits {
    const val MAX_BYTES_FILE: Long = 4_294_967_296L
    const val MAX_BYTES_CLIPBOARD_IMAGE: Long = 20_971_520L
    const val MAX_BYTES_PHOTO: Long = 104_857_600L

    val MAX_BYTES_BY_PURPOSE: Map<String, Long> = mapOf(
        "file" to MAX_BYTES_FILE,
        "clipboard_image" to MAX_BYTES_CLIPBOARD_IMAGE,
        "photo" to MAX_BYTES_PHOTO,
    )

    val DIRECTIONS: Set<String> = setOf("phone_to_desktop", "desktop_to_phone")
    val PURPOSES: Set<String> = setOf("file", "clipboard_image", "photo")
    val ACCEPT_REASONS: Set<String> = setOf(
        "ok",
        "rejected",
        "too_large",
        "busy",
        "unsupported",
        "storage_error",
        "not_found",
    )
    val CANCEL_REASONS: Set<String> = setOf(
        "user_cancelled",
        "disconnected",
        "io_error",
        "checksum_mismatch",
        "timeout",
    )
    val STATUSES: Set<String> = setOf("completed", "failed", "cancelled")

    val SHA256_REGEX = Regex("^[0-9a-f]{64}\\z")
}

data class TransferOfferPayload(
    val transferId: String,
    val direction: String,
    val purpose: String,
    val filename: String,
    val mimeType: String,
    val sizeBytes: Long,
    val photoId: String = "",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("transfer_id", JsonPrimitive(transferId))
        put("direction", JsonPrimitive(direction))
        put("purpose", JsonPrimitive(purpose))
        put("filename", JsonPrimitive(filename))
        put("mime_type", JsonPrimitive(mimeType))
        put("size_bytes", JsonPrimitive(sizeBytes))
        put("photo_id", JsonPrimitive(photoId))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.TRANSFER_OFFER,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): TransferOfferPayload {
            val transferId = requireTransferId(obj)
            val direction = requireEnum(
                requireString(obj, "direction"),
                Phase2Plan1Limits.DIRECTIONS,
                "direction",
            )
            val purpose = requireEnum(
                requireString(obj, "purpose"),
                Phase2Plan1Limits.PURPOSES,
                "purpose",
            )
            val filename = requireNonBlankString(obj, "filename")
            val mimeType = optionalString(obj, "mime_type", "")
            val maxBytes = Phase2Plan1Limits.MAX_BYTES_BY_PURPOSE.getValue(purpose)
            val sizeBytes = requireLongInRange(obj, "size_bytes", 0L, maxBytes)
            val photoId = optionalString(obj, "photo_id", "")
            return TransferOfferPayload(
                transferId = transferId,
                direction = direction,
                purpose = purpose,
                filename = filename,
                mimeType = mimeType,
                sizeBytes = sizeBytes,
                photoId = photoId,
            )
        }
    }
}

data class TransferAcceptPayload(
    val transferId: String,
    val accepted: Boolean,
    val reason: String = "ok",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("transfer_id", JsonPrimitive(transferId))
        put("accepted", JsonPrimitive(accepted))
        put("reason", JsonPrimitive(reason))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.TRANSFER_ACCEPT,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): TransferAcceptPayload = TransferAcceptPayload(
            transferId = requireTransferId(obj),
            accepted = requireBool(obj, "accepted"),
            reason = requireEnum(
                requireString(obj, "reason"),
                Phase2Plan1Limits.ACCEPT_REASONS,
                "transfer_accept reason",
            ),
        )
    }
}

data class TransferCancelPayload(
    val transferId: String,
    val reason: String = "user_cancelled",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("transfer_id", JsonPrimitive(transferId))
        put("reason", JsonPrimitive(reason))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.TRANSFER_CANCEL,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): TransferCancelPayload = TransferCancelPayload(
            transferId = requireTransferId(obj),
            reason = requireEnum(
                requireString(obj, "reason"),
                Phase2Plan1Limits.CANCEL_REASONS,
                "transfer_cancel reason",
            ),
        )
    }
}

data class TransferCompletePayload(
    val transferId: String,
    val status: String,
    val bytesTransferred: Long,
    val sha256: String = "",
    val savedName: String = "",
    val error: String = "",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("transfer_id", JsonPrimitive(transferId))
        put("status", JsonPrimitive(status))
        put("bytes_transferred", JsonPrimitive(bytesTransferred))
        put("sha256", JsonPrimitive(sha256))
        put("saved_name", JsonPrimitive(savedName))
        put("error", JsonPrimitive(error))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.TRANSFER_COMPLETE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): TransferCompletePayload {
            val sha256 = optionalString(obj, "sha256", "")
            if (sha256.isNotEmpty() && !Phase2Plan1Limits.SHA256_REGEX.matches(sha256)) {
                throw ProtocolException(
                    "Field 'sha256' must be empty or 64 lowercase hex chars, got '$sha256'",
                )
            }
            return TransferCompletePayload(
                transferId = requireTransferId(obj),
                status = requireEnum(
                    requireString(obj, "status"),
                    Phase2Plan1Limits.STATUSES,
                    "transfer status",
                ),
                bytesTransferred = requireLongInRange(
                    obj,
                    "bytes_transferred",
                    0L,
                    Phase2Plan1Limits.MAX_BYTES_FILE,
                ),
                sha256 = sha256,
                savedName = optionalString(obj, "saved_name", ""),
                error = optionalString(obj, "error", ""),
            )
        }
    }
}

private fun requireTransferId(obj: JsonObject): String {
    val value = requireString(obj, "transfer_id")
    if (!TransferNaming.isValidTransferId(value)) {
        throw ProtocolException("Invalid transfer_id '$value'")
    }
    return value
}

private fun requireBool(obj: JsonObject, key: String): Boolean {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be a boolean")
    }
    return when (elem.content) {
        "true" -> true
        "false" -> false
        else -> throw ProtocolException("Field '$key' must be a boolean")
    }
}

private fun requireLongInRange(obj: JsonObject, key: String, min: Long, max: Long): Long {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be an integer")
    }
    val value = elem.content.toLongOrNull()
        ?: throw ProtocolException("Field '$key' must be an integer")
    if (value !in min..max) {
        throw ProtocolException("Field '$key' must be in $min..$max, got $value")
    }
    return value
}

private fun requireString(obj: JsonObject, key: String): String {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || !elem.isString) {
        throw ProtocolException("Field '$key' must be a string")
    }
    return elem.content
}

private fun requireNonBlankString(obj: JsonObject, key: String): String {
    val value = requireString(obj, key)
    if (value.isBlank()) {
        throw ProtocolException("Field '$key' must be a non-blank string")
    }
    return value
}

private fun optionalString(obj: JsonObject, key: String, default: String): String {
    if (!obj.containsKey(key)) return default
    return requireString(obj, key)
}

private fun requireEnum(value: String, allowed: Set<String>, label: String): String {
    if (value !in allowed) {
        throw ProtocolException("Invalid $label '$value'; expected one of ${allowed.sorted()}")
    }
    return value
}
