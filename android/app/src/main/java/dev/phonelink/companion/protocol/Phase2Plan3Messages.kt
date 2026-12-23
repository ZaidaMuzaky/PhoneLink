package dev.phonelink.companion.protocol

import dev.phonelink.companion.transfer.TransferNaming
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import java.util.Base64
import java.util.UUID

object Phase2Plan3Limits {
    const val LIST_LIMIT_MIN: Int = 1
    const val LIST_LIMIT_MAX: Int = 100
    const val THUMB_MAX_IDS: Int = 20
    const val THUMB_DIM_MIN: Int = 96
    const val THUMB_DIM_MAX: Int = 512
    const val THUMB_MAX_BYTES: Int = 49_152
    const val THUMB_MAX_B64_CHARS: Int = ((THUMB_MAX_BYTES + 2) / 3) * 4

    val THUMB_ERRORS: Set<String> = setOf("", "not_found", "permission_denied", "decode_error")
    val CHANGED_REASONS: Set<String> = setOf("media_store_changed", "permission_changed")
    private val CURSOR_REGEX = Regex("^[0-9]+:[0-9]+\\z")

    fun isValidCursor(cursor: String): Boolean = CURSOR_REGEX.matches(cursor)
}

data class PhotosListRequestPayload(
    val limit: Int = 40,
    val cursor: String = "",
) {
    fun validate() {
        if (limit !in Phase2Plan3Limits.LIST_LIMIT_MIN..Phase2Plan3Limits.LIST_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'limit' must be in ${Phase2Plan3Limits.LIST_LIMIT_MIN}..${Phase2Plan3Limits.LIST_LIMIT_MAX}, got $limit",
            )
        }
        if (cursor.isNotEmpty() && !Phase2Plan3Limits.isValidCursor(cursor)) {
            throw ProtocolException("Invalid cursor '$cursor'")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("limit", JsonPrimitive(limit))
            put("cursor", JsonPrimitive(cursor))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.PHOTOS_LIST_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): PhotosListRequestPayload {
            val payload = PhotosListRequestPayload(
                limit = requireIntInRange(
                    obj,
                    "limit",
                    Phase2Plan3Limits.LIST_LIMIT_MIN,
                    Phase2Plan3Limits.LIST_LIMIT_MAX,
                ),
                cursor = requireString(obj, "cursor"),
            )
            payload.validate()
            return payload
        }
    }
}

data class PhotoItemPayload(
    val photoId: String,
    val filename: String,
    val mimeType: String,
    val sizeBytes: Long,
    val width: Int,
    val height: Int,
    val dateTakenMs: Long,
) {
    fun validate() {
        if (photoId.isBlank()) {
            throw ProtocolException("Field 'photo_id' must be a non-blank string")
        }
        if (sizeBytes < 0L) {
            throw ProtocolException("Field 'size_bytes' must be >= 0, got $sizeBytes")
        }
        if (width < 0) {
            throw ProtocolException("Field 'width' must be >= 0, got $width")
        }
        if (height < 0) {
            throw ProtocolException("Field 'height' must be >= 0, got $height")
        }
        if (dateTakenMs < 0L) {
            throw ProtocolException("Field 'date_taken_ms' must be >= 0, got $dateTakenMs")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("photo_id", JsonPrimitive(photoId))
            put("filename", JsonPrimitive(filename))
            put("mime_type", JsonPrimitive(mimeType))
            put("size_bytes", JsonPrimitive(sizeBytes))
            put("width", JsonPrimitive(width))
            put("height", JsonPrimitive(height))
            put("date_taken_ms", JsonPrimitive(dateTakenMs))
        }
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): PhotoItemPayload {
            val item = PhotoItemPayload(
                photoId = requireNonBlankString(obj, "photo_id"),
                filename = requireString(obj, "filename"),
                mimeType = requireString(obj, "mime_type"),
                sizeBytes = requireLongMin(obj, "size_bytes", 0L),
                width = requireIntMin(obj, "width", 0),
                height = requireIntMin(obj, "height", 0),
                dateTakenMs = requireLongMin(obj, "date_taken_ms", 0L),
            )
            item.validate()
            return item
        }
    }
}

data class PhotosListResponsePayload(
    val permissionGranted: Boolean,
    val partialAccess: Boolean,
    val photos: List<PhotoItemPayload>,
    val nextCursor: String = "",
    val hasMore: Boolean,
) {
    fun validate() {
        if (photos.size > Phase2Plan3Limits.LIST_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'photos' exceeds ${Phase2Plan3Limits.LIST_LIMIT_MAX} items, got ${photos.size}",
            )
        }
        photos.forEach { it.validate() }
        if (nextCursor.isNotEmpty() && !Phase2Plan3Limits.isValidCursor(nextCursor)) {
            throw ProtocolException("Invalid next_cursor '$nextCursor'")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("permission_granted", JsonPrimitive(permissionGranted))
            put("partial_access", JsonPrimitive(partialAccess))
            put(
                "photos",
                buildJsonArray {
                    photos.forEach { add(it.toJsonObject()) }
                },
            )
            put("next_cursor", JsonPrimitive(nextCursor))
            put("has_more", JsonPrimitive(hasMore))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.PHOTOS_LIST_RESPONSE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): PhotosListResponsePayload {
            val rawPhotos = obj["photos"] as? JsonArray
                ?: throw ProtocolException("Field 'photos' must be a JSON array")
            val photos = rawPhotos.map { elem ->
                val itemObj = elem as? JsonObject
                    ?: throw ProtocolException("Each entry in 'photos' must be a JSON object")
                PhotoItemPayload.fromJsonObject(itemObj)
            }
            val payload = PhotosListResponsePayload(
                permissionGranted = requireBool(obj, "permission_granted"),
                partialAccess = requireBool(obj, "partial_access"),
                photos = photos,
                nextCursor = requireString(obj, "next_cursor"),
                hasMore = requireBool(obj, "has_more"),
            )
            payload.validate()
            return payload
        }
    }
}

data class PhotoThumbnailRequestPayload(
    val photoIds: List<String>,
    val maxDim: Int = 256,
) {
    fun validate() {
        if (photoIds.isEmpty() || photoIds.size > Phase2Plan3Limits.THUMB_MAX_IDS) {
            throw ProtocolException(
                "Field 'photo_ids' must contain 1..${Phase2Plan3Limits.THUMB_MAX_IDS} items, got ${photoIds.size}",
            )
        }
        for (photoId in photoIds) {
            if (photoId.isBlank()) {
                throw ProtocolException("Entries in 'photo_ids' must be non-blank strings")
            }
        }
        if (maxDim !in Phase2Plan3Limits.THUMB_DIM_MIN..Phase2Plan3Limits.THUMB_DIM_MAX) {
            throw ProtocolException(
                "Field 'max_dim' must be in ${Phase2Plan3Limits.THUMB_DIM_MIN}..${Phase2Plan3Limits.THUMB_DIM_MAX}, got $maxDim",
            )
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put(
                "photo_ids",
                buildJsonArray {
                    photoIds.forEach { add(JsonPrimitive(it)) }
                },
            )
            put("max_dim", JsonPrimitive(maxDim))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.PHOTO_THUMBNAIL_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): PhotoThumbnailRequestPayload {
            val rawIds = obj["photo_ids"] as? JsonArray
                ?: throw ProtocolException("Field 'photo_ids' must be a JSON array")
            val photoIds = rawIds.map { elem ->
                val prim = elem as? JsonPrimitive
                if (prim == null || !prim.isString) {
                    throw ProtocolException("Entries in 'photo_ids' must be non-blank strings")
                }
                prim.content
            }
            val payload = PhotoThumbnailRequestPayload(
                photoIds = photoIds,
                maxDim = requireIntInRange(
                    obj,
                    "max_dim",
                    Phase2Plan3Limits.THUMB_DIM_MIN,
                    Phase2Plan3Limits.THUMB_DIM_MAX,
                ),
            )
            payload.validate()
            return payload
        }
    }
}

data class PhotoThumbnailResponsePayload(
    val photoId: String,
    val mimeType: String,
    val width: Int,
    val height: Int,
    val dataB64: String,
    val error: String = "",
) {
    fun validate() {
        if (photoId.isBlank()) {
            throw ProtocolException("Field 'photo_id' must be a non-blank string")
        }
        if (width < 0) {
            throw ProtocolException("Field 'width' must be >= 0, got $width")
        }
        if (height < 0) {
            throw ProtocolException("Field 'height' must be >= 0, got $height")
        }
        if (error !in Phase2Plan3Limits.THUMB_ERRORS) {
            throw ProtocolException(
                "Invalid photo thumbnail error '$error'; expected one of ${Phase2Plan3Limits.THUMB_ERRORS.sorted()}",
            )
        }
        validateThumbnailB64(dataB64, error)
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("photo_id", JsonPrimitive(photoId))
            put("mime_type", JsonPrimitive(mimeType))
            put("width", JsonPrimitive(width))
            put("height", JsonPrimitive(height))
            put("data_b64", JsonPrimitive(dataB64))
            put("error", JsonPrimitive(error))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.PHOTO_THUMBNAIL_RESPONSE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): PhotoThumbnailResponsePayload {
            val payload = PhotoThumbnailResponsePayload(
                photoId = requireNonBlankString(obj, "photo_id"),
                mimeType = requireString(obj, "mime_type"),
                width = requireIntMin(obj, "width", 0),
                height = requireIntMin(obj, "height", 0),
                dataB64 = requireString(obj, "data_b64"),
                error = requireString(obj, "error"),
            )
            payload.validate()
            return payload
        }
    }
}

data class PhotoDownloadRequestPayload(
    val transferId: String,
    val photoId: String,
) {
    fun validate() {
        if (!TransferNaming.isValidTransferId(transferId)) {
            throw ProtocolException("Invalid transfer_id '$transferId'")
        }
        if (photoId.isBlank()) {
            throw ProtocolException("Field 'photo_id' must be a non-blank string")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("transfer_id", JsonPrimitive(transferId))
            put("photo_id", JsonPrimitive(photoId))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.PHOTO_DOWNLOAD_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): PhotoDownloadRequestPayload {
            val payload = PhotoDownloadRequestPayload(
                transferId = requireString(obj, "transfer_id"),
                photoId = requireNonBlankString(obj, "photo_id"),
            )
            payload.validate()
            return payload
        }
    }
}

data class PhotosChangedPayload(
    val reason: String,
) {
    fun validate() {
        if (reason !in Phase2Plan3Limits.CHANGED_REASONS) {
            throw ProtocolException(
                "Invalid photos_changed reason '$reason'; expected one of ${Phase2Plan3Limits.CHANGED_REASONS.sorted()}",
            )
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("reason", JsonPrimitive(reason))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.PHOTOS_CHANGED,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): PhotosChangedPayload {
            val payload = PhotosChangedPayload(
                reason = requireString(obj, "reason"),
            )
            payload.validate()
            return payload
        }
    }
}

private fun validateThumbnailB64(dataB64: String, error: String) {
    if (error.isNotEmpty()) {
        if (dataB64.isNotEmpty()) {
            throw ProtocolException("Field 'data_b64' must be empty when 'error' is non-empty")
        }
        return
    }
    if (dataB64.isEmpty()) return
    if (dataB64.length > Phase2Plan3Limits.THUMB_MAX_B64_CHARS) {
        throw ProtocolException(
            "Field 'data_b64' encoded length ${dataB64.length} exceeds ${Phase2Plan3Limits.THUMB_MAX_B64_CHARS} chars",
        )
    }
    val decoded = try {
        Base64.getDecoder().decode(dataB64)
    } catch (e: IllegalArgumentException) {
        throw ProtocolException("Field 'data_b64' is not valid strict base64: ${e.message}")
    }
    if (decoded.size > Phase2Plan3Limits.THUMB_MAX_BYTES) {
        throw ProtocolException(
            "Field 'data_b64' decoded size ${decoded.size} exceeds ${Phase2Plan3Limits.THUMB_MAX_BYTES} bytes",
        )
    }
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

private fun requireIntMin(obj: JsonObject, key: String, min: Int): Int {
    val value = requireLongMin(obj, key, min.toLong())
    if (value > Int.MAX_VALUE.toLong()) {
        throw ProtocolException("Field '$key' exceeds Int.MAX_VALUE: $value")
    }
    return value.toInt()
}

private fun requireIntInRange(obj: JsonObject, key: String, min: Int, max: Int): Int {
    val value = requireLongMin(obj, key, min.toLong())
    if (value > max.toLong()) {
        throw ProtocolException("Field '$key' must be in $min..$max, got $value")
    }
    return value.toInt()
}

private fun requireLongMin(obj: JsonObject, key: String, min: Long): Long {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be an integer")
    }
    val value = elem.content.toLongOrNull()
        ?: throw ProtocolException("Field '$key' must be an integer")
    if (value < min) {
        throw ProtocolException("Field '$key' must be >= $min, got $value")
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
