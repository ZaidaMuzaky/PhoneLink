package dev.phonelink.companion.protocol

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import java.util.UUID

object Phase3Plan2Limits {
    const val CALL_ID_MAX_CHARS: Int = 128
    const val CALL_NUMBER_MAX_CHARS: Int = 64
    const val CALL_LOG_LIMIT_MIN: Int = 1
    const val CALL_LOG_LIMIT_MAX: Int = 100

    val STATES: Set<String> = setOf("idle", "ringing", "dialing", "active")
    val DIRECTIONS: Set<String> = setOf("", "incoming", "outgoing")
    val ACTIONS: Set<String> = setOf("answer", "decline", "hangup", "mute", "unmute", "dial", "dtmf")
    val ACTION_REASONS: Set<String> = setOf("ok", "permission_denied", "no_active_call", "unsupported", "error")
    val CALL_LOG_TYPES: Set<String> = setOf(
        "incoming",
        "outgoing",
        "missed",
        "rejected",
        "blocked",
        "voicemail",
        "unknown",
    )
    val CHANGED_REASONS: Set<String> = setOf("call_log_changed", "permission_changed")
    val DTMF_DIGITS: Set<Char> = "0123456789*#".toSet()

    private val CURSOR_REGEX = Regex("^[0-9]+:[0-9]+\\z")

    fun isValidCallCursor(cursor: String): Boolean {
        if (!CURSOR_REGEX.matches(cursor)) return false
        val colon = cursor.indexOf(':')
        val ts = cursor.substring(0, colon).toLongOrNull() ?: return false
        val id = cursor.substring(colon + 1).toLongOrNull() ?: return false
        return ts >= 0L && id >= 0L
    }
}

data class CallStatePayload(
    val state: String,
    val callId: String = "",
    val number: String = "",
    val displayName: String = "",
    val direction: String = "",
    val startedAtMs: Long = 0L,
    val muted: Boolean = false,
    val btHfpActive: Boolean = false,
) {
    fun validate() {
        if (state !in Phase3Plan2Limits.STATES) {
            throw ProtocolException(
                "Invalid call state '$state'; expected one of ${Phase3Plan2Limits.STATES.sorted()}",
            )
        }
        if (callId.length > Phase3Plan2Limits.CALL_ID_MAX_CHARS) {
            throw ProtocolException(
                "Field 'call_id' exceeds ${Phase3Plan2Limits.CALL_ID_MAX_CHARS} chars (got ${callId.length})",
            )
        }
        if (direction !in Phase3Plan2Limits.DIRECTIONS) {
            throw ProtocolException(
                "Invalid call direction '$direction'; expected one of ${Phase3Plan2Limits.DIRECTIONS.sorted()}",
            )
        }
        if (state == "idle") {
            if (callId.isNotEmpty()) {
                throw ProtocolException("Field 'call_id' must be empty when state is 'idle'")
            }
            if (direction.isNotEmpty()) {
                throw ProtocolException("Field 'direction' must be empty when state is 'idle'")
            }
        }
        if (startedAtMs < 0L) {
            throw ProtocolException("Field 'started_at_ms' must be >= 0, got $startedAtMs")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("state", JsonPrimitive(state))
            put("call_id", JsonPrimitive(callId))
            put("number", JsonPrimitive(number))
            put("display_name", JsonPrimitive(displayName))
            put("direction", JsonPrimitive(direction))
            put("started_at_ms", JsonPrimitive(startedAtMs))
            put("muted", JsonPrimitive(muted))
            put("bt_hfp_active", JsonPrimitive(btHfpActive))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.CALL_STATE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        val IDLE = CallStatePayload(state = "idle")

        fun fromJsonObject(obj: JsonObject): CallStatePayload {
            val payload = CallStatePayload(
                state = requireCallString(obj, "state"),
                callId = requireCallString(obj, "call_id"),
                number = requireCallString(obj, "number"),
                displayName = requireCallString(obj, "display_name"),
                direction = requireCallString(obj, "direction"),
                startedAtMs = requireCallLongMin(obj, "started_at_ms", 0L),
                muted = requireCallBool(obj, "muted"),
                btHfpActive = requireCallBool(obj, "bt_hfp_active"),
            )
            payload.validate()
            return payload
        }
    }
}

data class CallActionPayload(
    val action: String,
    val number: String = "",
    val digit: String = "",
    val subId: Int = -1,
) {
    fun validate() {
        if (action !in Phase3Plan2Limits.ACTIONS) {
            throw ProtocolException(
                "Invalid call action '$action'; expected one of ${Phase3Plan2Limits.ACTIONS.sorted()}",
            )
        }
        if (subId < -1) {
            throw ProtocolException("Field 'sub_id' must be >= -1, got $subId")
        }
        when (action) {
            "dial" -> {
                if (number.isBlank()) {
                    throw ProtocolException("Field 'number' must be non-blank when action is 'dial'")
                }
                if (number.length > Phase3Plan2Limits.CALL_NUMBER_MAX_CHARS) {
                    throw ProtocolException(
                        "Field 'number' exceeds ${Phase3Plan2Limits.CALL_NUMBER_MAX_CHARS} chars (got ${number.length})",
                    )
                }
                if (digit.isNotEmpty()) {
                    throw ProtocolException("Field 'digit' must be empty when action is 'dial'")
                }
            }
            "dtmf" -> {
                if (number.isNotEmpty()) {
                    throw ProtocolException("Field 'number' must be empty when action is 'dtmf'")
                }
                if (digit.length != 1 || digit[0] !in Phase3Plan2Limits.DTMF_DIGITS) {
                    throw ProtocolException("Field 'digit' must be a single DTMF char in 0-9*#, got '$digit'")
                }
            }
            else -> {
                if (number.isNotEmpty()) {
                    throw ProtocolException("Field 'number' must be empty when action is '$action'")
                }
                if (digit.isNotEmpty()) {
                    throw ProtocolException("Field 'digit' must be empty when action is '$action'")
                }
            }
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("action", JsonPrimitive(action))
            put("number", JsonPrimitive(number))
            put("digit", JsonPrimitive(digit))
            put("sub_id", JsonPrimitive(subId))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.CALL_ACTION,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): CallActionPayload {
            val payload = CallActionPayload(
                action = requireCallString(obj, "action"),
                number = requireCallString(obj, "number"),
                digit = requireCallString(obj, "digit"),
                subId = requireCallIntMin(obj, "sub_id", -1),
            )
            payload.validate()
            return payload
        }
    }
}

data class CallActionResultPayload(
    val action: String,
    val accepted: Boolean,
    val reason: String,
) {
    fun validate() {
        if (action !in Phase3Plan2Limits.ACTIONS) {
            throw ProtocolException(
                "Invalid call action '$action'; expected one of ${Phase3Plan2Limits.ACTIONS.sorted()}",
            )
        }
        if (reason !in Phase3Plan2Limits.ACTION_REASONS) {
            throw ProtocolException(
                "Invalid call action reason '$reason'; expected one of ${Phase3Plan2Limits.ACTION_REASONS.sorted()}",
            )
        }
        if (accepted && reason != "ok") {
            throw ProtocolException("Field 'reason' must be 'ok' when accepted is true, got '$reason'")
        }
        if (!accepted && reason == "ok") {
            throw ProtocolException("Field 'reason' cannot be 'ok' when accepted is false")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("action", JsonPrimitive(action))
            put("accepted", JsonPrimitive(accepted))
            put("reason", JsonPrimitive(reason))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.CALL_ACTION_RESULT,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): CallActionResultPayload {
            val payload = CallActionResultPayload(
                action = requireCallString(obj, "action"),
                accepted = requireCallBool(obj, "accepted"),
                reason = requireCallString(obj, "reason"),
            )
            payload.validate()
            return payload
        }
    }
}

data class CallLogRequestPayload(
    val limit: Int = 40,
    val cursor: String = "",
) {
    fun validate() {
        if (limit !in Phase3Plan2Limits.CALL_LOG_LIMIT_MIN..Phase3Plan2Limits.CALL_LOG_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'limit' must be in ${Phase3Plan2Limits.CALL_LOG_LIMIT_MIN}..${Phase3Plan2Limits.CALL_LOG_LIMIT_MAX}, got $limit",
            )
        }
        if (cursor.isNotEmpty() && !Phase3Plan2Limits.isValidCallCursor(cursor)) {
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
        type = MessageTypes.CALL_LOG_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): CallLogRequestPayload {
            val payload = CallLogRequestPayload(
                limit = requireCallIntInRange(
                    obj,
                    "limit",
                    Phase3Plan2Limits.CALL_LOG_LIMIT_MIN,
                    Phase3Plan2Limits.CALL_LOG_LIMIT_MAX,
                ),
                cursor = requireCallString(obj, "cursor"),
            )
            payload.validate()
            return payload
        }
    }
}

data class CallLogEntryPayload(
    val entryId: String,
    val number: String,
    val displayName: String,
    val callType: String,
    val timestampMs: Long,
    val durationSec: Long,
    val subId: Int,
) {
    fun validate() {
        if (entryId.isBlank()) {
            throw ProtocolException("Field 'entry_id' must be a non-blank string")
        }
        if (callType !in Phase3Plan2Limits.CALL_LOG_TYPES) {
            throw ProtocolException(
                "Invalid call_type '$callType'; expected one of ${Phase3Plan2Limits.CALL_LOG_TYPES.sorted()}",
            )
        }
        if (timestampMs < 0L) {
            throw ProtocolException("Field 'timestamp_ms' must be >= 0, got $timestampMs")
        }
        if (durationSec < 0L) {
            throw ProtocolException("Field 'duration_sec' must be >= 0, got $durationSec")
        }
        if (subId < -1) {
            throw ProtocolException("Field 'sub_id' must be >= -1, got $subId")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("entry_id", JsonPrimitive(entryId))
            put("number", JsonPrimitive(number))
            put("display_name", JsonPrimitive(displayName))
            put("call_type", JsonPrimitive(callType))
            put("timestamp_ms", JsonPrimitive(timestampMs))
            put("duration_sec", JsonPrimitive(durationSec))
            put("sub_id", JsonPrimitive(subId))
        }
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): CallLogEntryPayload {
            val payload = CallLogEntryPayload(
                entryId = requireCallNonBlankString(obj, "entry_id"),
                number = requireCallString(obj, "number"),
                displayName = requireCallString(obj, "display_name"),
                callType = requireCallString(obj, "call_type"),
                timestampMs = requireCallLongMin(obj, "timestamp_ms", 0L),
                durationSec = requireCallLongMin(obj, "duration_sec", 0L),
                subId = requireCallIntMin(obj, "sub_id", -1),
            )
            payload.validate()
            return payload
        }
    }
}

data class CallLogResponsePayload(
    val permissionGranted: Boolean,
    val entries: List<CallLogEntryPayload>,
    val nextCursor: String = "",
    val hasMore: Boolean,
) {
    fun validate() {
        if (entries.size > Phase3Plan2Limits.CALL_LOG_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'entries' exceeds ${Phase3Plan2Limits.CALL_LOG_LIMIT_MAX} items, got ${entries.size}",
            )
        }
        entries.forEach { it.validate() }
        if (nextCursor.isNotEmpty() && !Phase3Plan2Limits.isValidCallCursor(nextCursor)) {
            throw ProtocolException("Invalid next_cursor '$nextCursor'")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("permission_granted", JsonPrimitive(permissionGranted))
            put("entries", buildJsonArray { entries.forEach { add(it.toJsonObject()) } })
            put("next_cursor", JsonPrimitive(nextCursor))
            put("has_more", JsonPrimitive(hasMore))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.CALL_LOG_RESPONSE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): CallLogResponsePayload {
            val rawEntries = obj["entries"] as? JsonArray
                ?: throw ProtocolException("Field 'entries' must be a JSON array")
            val entries = rawEntries.map { elem ->
                val itemObj = elem as? JsonObject
                    ?: throw ProtocolException("Each entry in 'entries' must be a JSON object")
                CallLogEntryPayload.fromJsonObject(itemObj)
            }
            val payload = CallLogResponsePayload(
                permissionGranted = requireCallBool(obj, "permission_granted"),
                entries = entries,
                nextCursor = requireCallString(obj, "next_cursor"),
                hasMore = requireCallBool(obj, "has_more"),
            )
            payload.validate()
            return payload
        }
    }
}

data class CallsChangedPayload(
    val reason: String,
) {
    fun validate() {
        if (reason !in Phase3Plan2Limits.CHANGED_REASONS) {
            throw ProtocolException(
                "Invalid calls_changed reason '$reason'; expected one of ${Phase3Plan2Limits.CHANGED_REASONS.sorted()}",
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
        type = MessageTypes.CALLS_CHANGED,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): CallsChangedPayload {
            val payload = CallsChangedPayload(
                reason = requireCallString(obj, "reason"),
            )
            payload.validate()
            return payload
        }
    }
}

private fun requireCallBool(obj: JsonObject, key: String): Boolean {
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

private fun requireCallIntMin(obj: JsonObject, key: String, min: Int): Int {
    val value = requireCallLongMin(obj, key, min.toLong())
    if (value > Int.MAX_VALUE.toLong()) {
        throw ProtocolException("Field '$key' exceeds Int.MAX_VALUE: $value")
    }
    return value.toInt()
}

private fun requireCallIntInRange(obj: JsonObject, key: String, min: Int, max: Int): Int {
    val value = requireCallLongMin(obj, key, min.toLong())
    if (value > max.toLong()) {
        throw ProtocolException("Field '$key' must be in $min..$max, got $value")
    }
    return value.toInt()
}

private fun requireCallLongMin(obj: JsonObject, key: String, min: Long): Long {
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

private fun requireCallString(obj: JsonObject, key: String): String {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || !elem.isString) {
        throw ProtocolException("Field '$key' must be a string")
    }
    return elem.content
}

private fun requireCallNonBlankString(obj: JsonObject, key: String): String {
    val value = requireCallString(obj, key)
    if (value.isBlank()) {
        throw ProtocolException("Field '$key' must be a non-blank string")
    }
    return value
}
