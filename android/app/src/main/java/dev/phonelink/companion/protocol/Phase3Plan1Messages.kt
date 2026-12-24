package dev.phonelink.companion.protocol

import dev.phonelink.companion.transfer.TransferNaming
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import java.util.UUID

object Phase3Plan1Limits {
    const val MMS_PLACEHOLDER_TEXT: String = "[MMS attachment — view on phone]"
    const val SMS_LIST_LIMIT_MIN: Int = 1
    const val SMS_LIST_LIMIT_MAX: Int = 100
    const val MAX_SIMS: Int = 8
    const val SMS_SEND_BODY_MAX_CHARS: Int = 2_000
    const val CONTACTS_QUERY_MAX_CHARS: Int = 128
    const val CONTACTS_LIMIT_MIN: Int = 1
    const val CONTACTS_LIMIT_MAX: Int = 50
    const val SMS_BODY_PREVIEW_MAX_CHARS: Int = 512

    val DIRECTIONS: Set<String> = setOf("incoming", "outgoing")
    val MESSAGE_STATUSES: Set<String> = setOf("received", "sending", "sent", "delivered", "failed")
    val SEND_STATUSES: Set<String> = setOf("sent", "delivered", "failed")
    val SEND_ERRORS: Set<String> = setOf(
        "",
        "permission_denied",
        "invalid_address",
        "no_service",
        "radio_off",
        "send_error",
    )
    val CHANGED_REASONS: Set<String> = setOf("sms_received", "sms_store_changed", "permission_changed")

    private val CURSOR_REGEX = Regex("^[0-9]+:[0-9]+\\z")

    fun isValidSmsCursor(cursor: String): Boolean {
        if (!CURSOR_REGEX.matches(cursor)) return false
        val colon = cursor.indexOf(':')
        val ts = cursor.substring(0, colon).toLongOrNull() ?: return false
        val id = cursor.substring(colon + 1).toLongOrNull() ?: return false
        return ts >= 0L && id >= 0L
    }
}

data class SmsSimInfoPayload(
    val subId: Int,
    val displayName: String,
    val slotIndex: Int,
    val isDefault: Boolean,
) {
    fun validate() {
        if (subId < -1) {
            throw ProtocolException("Field 'sub_id' must be >= -1, got $subId")
        }
        if (slotIndex < -1) {
            throw ProtocolException("Field 'slot_index' must be >= -1, got $slotIndex")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("sub_id", JsonPrimitive(subId))
            put("display_name", JsonPrimitive(displayName))
            put("slot_index", JsonPrimitive(slotIndex))
            put("is_default", JsonPrimitive(isDefault))
        }
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsSimInfoPayload {
            val payload = SmsSimInfoPayload(
                subId = requireSmsIntMin(obj, "sub_id", -1),
                displayName = requireSmsString(obj, "display_name"),
                slotIndex = requireSmsIntMin(obj, "slot_index", -1),
                isDefault = requireSmsBool(obj, "is_default"),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsThreadPayload(
    val threadId: String,
    val address: String,
    val displayName: String,
    val snippet: String,
    val timestampMs: Long,
    val isMms: Boolean,
    val isGroup: Boolean,
    val unreadHint: Boolean,
    val subId: Int,
) {
    fun validate() {
        if (threadId.isBlank()) {
            throw ProtocolException("Field 'thread_id' must be a non-blank string")
        }
        if (timestampMs < 0L) {
            throw ProtocolException("Field 'timestamp_ms' must be >= 0, got $timestampMs")
        }
        if (subId < -1) {
            throw ProtocolException("Field 'sub_id' must be >= -1, got $subId")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("thread_id", JsonPrimitive(threadId))
            put("address", JsonPrimitive(address))
            put("display_name", JsonPrimitive(displayName))
            put("snippet", JsonPrimitive(snippet))
            put("timestamp_ms", JsonPrimitive(timestampMs))
            put("is_mms", JsonPrimitive(isMms))
            put("is_group", JsonPrimitive(isGroup))
            put("unread_hint", JsonPrimitive(unreadHint))
            put("sub_id", JsonPrimitive(subId))
        }
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsThreadPayload {
            val payload = SmsThreadPayload(
                threadId = requireSmsNonBlankString(obj, "thread_id"),
                address = requireSmsString(obj, "address"),
                displayName = requireSmsString(obj, "display_name"),
                snippet = requireSmsString(obj, "snippet"),
                timestampMs = requireSmsLongMin(obj, "timestamp_ms", 0L),
                isMms = requireSmsBool(obj, "is_mms"),
                isGroup = requireSmsBool(obj, "is_group"),
                unreadHint = requireSmsBool(obj, "unread_hint"),
                subId = requireSmsIntMin(obj, "sub_id", -1),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsThreadsRequestPayload(
    val limit: Int = 30,
    val cursor: String = "",
) {
    fun validate() {
        if (limit !in Phase3Plan1Limits.SMS_LIST_LIMIT_MIN..Phase3Plan1Limits.SMS_LIST_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'limit' must be in ${Phase3Plan1Limits.SMS_LIST_LIMIT_MIN}..${Phase3Plan1Limits.SMS_LIST_LIMIT_MAX}, got $limit",
            )
        }
        if (cursor.isNotEmpty() && !Phase3Plan1Limits.isValidSmsCursor(cursor)) {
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
        type = MessageTypes.SMS_THREADS_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsThreadsRequestPayload {
            val payload = SmsThreadsRequestPayload(
                limit = requireSmsIntInRange(
                    obj,
                    "limit",
                    Phase3Plan1Limits.SMS_LIST_LIMIT_MIN,
                    Phase3Plan1Limits.SMS_LIST_LIMIT_MAX,
                ),
                cursor = requireSmsString(obj, "cursor"),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsThreadsResponsePayload(
    val permissionGranted: Boolean,
    val sims: List<SmsSimInfoPayload>,
    val threads: List<SmsThreadPayload>,
    val nextCursor: String = "",
    val hasMore: Boolean,
) {
    fun validate() {
        if (sims.size > Phase3Plan1Limits.MAX_SIMS) {
            throw ProtocolException("Field 'sims' exceeds ${Phase3Plan1Limits.MAX_SIMS} items, got ${sims.size}")
        }
        if (threads.size > Phase3Plan1Limits.SMS_LIST_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'threads' exceeds ${Phase3Plan1Limits.SMS_LIST_LIMIT_MAX} items, got ${threads.size}",
            )
        }
        sims.forEach { it.validate() }
        threads.forEach { it.validate() }
        if (nextCursor.isNotEmpty() && !Phase3Plan1Limits.isValidSmsCursor(nextCursor)) {
            throw ProtocolException("Invalid next_cursor '$nextCursor'")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("permission_granted", JsonPrimitive(permissionGranted))
            put("sims", buildJsonArray { sims.forEach { add(it.toJsonObject()) } })
            put("threads", buildJsonArray { threads.forEach { add(it.toJsonObject()) } })
            put("next_cursor", JsonPrimitive(nextCursor))
            put("has_more", JsonPrimitive(hasMore))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SMS_THREADS_RESPONSE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsThreadsResponsePayload {
            val rawSims = obj["sims"] as? JsonArray
                ?: throw ProtocolException("Field 'sims' must be a JSON array")
            val sims = rawSims.map { elem ->
                val itemObj = elem as? JsonObject
                    ?: throw ProtocolException("Each entry in 'sims' must be a JSON object")
                SmsSimInfoPayload.fromJsonObject(itemObj)
            }
            val rawThreads = obj["threads"] as? JsonArray
                ?: throw ProtocolException("Field 'threads' must be a JSON array")
            val threads = rawThreads.map { elem ->
                val itemObj = elem as? JsonObject
                    ?: throw ProtocolException("Each entry in 'threads' must be a JSON object")
                SmsThreadPayload.fromJsonObject(itemObj)
            }
            val payload = SmsThreadsResponsePayload(
                permissionGranted = requireSmsBool(obj, "permission_granted"),
                sims = sims,
                threads = threads,
                nextCursor = requireSmsString(obj, "next_cursor"),
                hasMore = requireSmsBool(obj, "has_more"),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsMessagePayload(
    val msgId: String,
    val threadId: String,
    val direction: String,
    val body: String,
    val timestampMs: Long,
    val isMms: Boolean,
    val status: String,
    val subId: Int,
) {
    fun validate() {
        if (msgId.isBlank()) {
            throw ProtocolException("Field 'msg_id' must be a non-blank string")
        }
        if (threadId.isBlank()) {
            throw ProtocolException("Field 'thread_id' must be a non-blank string")
        }
        if (direction !in Phase3Plan1Limits.DIRECTIONS) {
            throw ProtocolException(
                "Invalid sms direction '$direction'; expected one of ${Phase3Plan1Limits.DIRECTIONS.sorted()}",
            )
        }
        if (timestampMs < 0L) {
            throw ProtocolException("Field 'timestamp_ms' must be >= 0, got $timestampMs")
        }
        if (status !in Phase3Plan1Limits.MESSAGE_STATUSES) {
            throw ProtocolException(
                "Invalid sms status '$status'; expected one of ${Phase3Plan1Limits.MESSAGE_STATUSES.sorted()}",
            )
        }
        if (subId < -1) {
            throw ProtocolException("Field 'sub_id' must be >= -1, got $subId")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("msg_id", JsonPrimitive(msgId))
            put("thread_id", JsonPrimitive(threadId))
            put("direction", JsonPrimitive(direction))
            put("body", JsonPrimitive(body))
            put("timestamp_ms", JsonPrimitive(timestampMs))
            put("is_mms", JsonPrimitive(isMms))
            put("status", JsonPrimitive(status))
            put("sub_id", JsonPrimitive(subId))
        }
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsMessagePayload {
            val payload = SmsMessagePayload(
                msgId = requireSmsNonBlankString(obj, "msg_id"),
                threadId = requireSmsNonBlankString(obj, "thread_id"),
                direction = requireSmsString(obj, "direction"),
                body = requireSmsString(obj, "body"),
                timestampMs = requireSmsLongMin(obj, "timestamp_ms", 0L),
                isMms = requireSmsBool(obj, "is_mms"),
                status = requireSmsString(obj, "status"),
                subId = requireSmsIntMin(obj, "sub_id", -1),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsMessagesRequestPayload(
    val threadId: String,
    val limit: Int = 50,
    val cursor: String = "",
) {
    fun validate() {
        if (threadId.isBlank()) {
            throw ProtocolException("Field 'thread_id' must be a non-blank string")
        }
        if (limit !in Phase3Plan1Limits.SMS_LIST_LIMIT_MIN..Phase3Plan1Limits.SMS_LIST_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'limit' must be in ${Phase3Plan1Limits.SMS_LIST_LIMIT_MIN}..${Phase3Plan1Limits.SMS_LIST_LIMIT_MAX}, got $limit",
            )
        }
        if (cursor.isNotEmpty() && !Phase3Plan1Limits.isValidSmsCursor(cursor)) {
            throw ProtocolException("Invalid cursor '$cursor'")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("thread_id", JsonPrimitive(threadId))
            put("limit", JsonPrimitive(limit))
            put("cursor", JsonPrimitive(cursor))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SMS_MESSAGES_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsMessagesRequestPayload {
            val payload = SmsMessagesRequestPayload(
                threadId = requireSmsNonBlankString(obj, "thread_id"),
                limit = requireSmsIntInRange(
                    obj,
                    "limit",
                    Phase3Plan1Limits.SMS_LIST_LIMIT_MIN,
                    Phase3Plan1Limits.SMS_LIST_LIMIT_MAX,
                ),
                cursor = requireSmsString(obj, "cursor"),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsMessagesResponsePayload(
    val permissionGranted: Boolean,
    val threadId: String,
    val messages: List<SmsMessagePayload>,
    val nextCursor: String = "",
    val hasMore: Boolean,
) {
    fun validate() {
        if (threadId.isBlank()) {
            throw ProtocolException("Field 'thread_id' must be a non-blank string")
        }
        if (messages.size > Phase3Plan1Limits.SMS_LIST_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'messages' exceeds ${Phase3Plan1Limits.SMS_LIST_LIMIT_MAX} items, got ${messages.size}",
            )
        }
        messages.forEach { it.validate() }
        if (nextCursor.isNotEmpty() && !Phase3Plan1Limits.isValidSmsCursor(nextCursor)) {
            throw ProtocolException("Invalid next_cursor '$nextCursor'")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("permission_granted", JsonPrimitive(permissionGranted))
            put("thread_id", JsonPrimitive(threadId))
            put("messages", buildJsonArray { messages.forEach { add(it.toJsonObject()) } })
            put("next_cursor", JsonPrimitive(nextCursor))
            put("has_more", JsonPrimitive(hasMore))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SMS_MESSAGES_RESPONSE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsMessagesResponsePayload {
            val rawMessages = obj["messages"] as? JsonArray
                ?: throw ProtocolException("Field 'messages' must be a JSON array")
            val messages = rawMessages.map { elem ->
                val itemObj = elem as? JsonObject
                    ?: throw ProtocolException("Each entry in 'messages' must be a JSON object")
                SmsMessagePayload.fromJsonObject(itemObj)
            }
            val payload = SmsMessagesResponsePayload(
                permissionGranted = requireSmsBool(obj, "permission_granted"),
                threadId = requireSmsNonBlankString(obj, "thread_id"),
                messages = messages,
                nextCursor = requireSmsString(obj, "next_cursor"),
                hasMore = requireSmsBool(obj, "has_more"),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsSendRequestPayload(
    val requestId: String,
    val address: String,
    val body: String,
    val subId: Int = -1,
) {
    fun validate() {
        if (!TransferNaming.isValidTransferId(requestId)) {
            throw ProtocolException("Invalid request_id '$requestId'")
        }
        if (address.isBlank()) {
            throw ProtocolException("Field 'address' must be a non-blank string")
        }
        if (body.isEmpty()) {
            throw ProtocolException("Field 'body' must be a non-empty string")
        }
        if (body.length > Phase3Plan1Limits.SMS_SEND_BODY_MAX_CHARS) {
            throw ProtocolException(
                "Field 'body' exceeds ${Phase3Plan1Limits.SMS_SEND_BODY_MAX_CHARS} chars (got ${body.length})",
            )
        }
        if (subId < -1) {
            throw ProtocolException("Field 'sub_id' must be >= -1, got $subId")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("request_id", JsonPrimitive(requestId))
            put("address", JsonPrimitive(address))
            put("body", JsonPrimitive(body))
            put("sub_id", JsonPrimitive(subId))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SMS_SEND_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsSendRequestPayload {
            val payload = SmsSendRequestPayload(
                requestId = requireSmsString(obj, "request_id"),
                address = requireSmsNonBlankString(obj, "address"),
                body = requireSmsString(obj, "body"),
                subId = requireSmsIntMin(obj, "sub_id", -1),
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsSendResultPayload(
    val requestId: String,
    val status: String,
    val error: String = "",
    val msgId: String = "",
    val threadId: String = "",
) {
    fun validate() {
        if (!TransferNaming.isValidTransferId(requestId)) {
            throw ProtocolException("Invalid request_id '$requestId'")
        }
        if (status !in Phase3Plan1Limits.SEND_STATUSES) {
            throw ProtocolException(
                "Invalid sms send status '$status'; expected one of ${Phase3Plan1Limits.SEND_STATUSES.sorted()}",
            )
        }
        if (error !in Phase3Plan1Limits.SEND_ERRORS) {
            throw ProtocolException(
                "Invalid sms send error '$error'; expected one of ${Phase3Plan1Limits.SEND_ERRORS.sorted()}",
            )
        }
        if (status == "failed" && error.isEmpty()) {
            throw ProtocolException("Field 'error' must be non-empty when status is 'failed'")
        }
        if (status != "failed" && error.isNotEmpty()) {
            throw ProtocolException("Field 'error' must be empty when status is '$status', got '$error'")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("request_id", JsonPrimitive(requestId))
            put("status", JsonPrimitive(status))
            put("error", JsonPrimitive(error))
            put("msg_id", JsonPrimitive(msgId))
            put("thread_id", JsonPrimitive(threadId))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SMS_SEND_RESULT,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsSendResultPayload {
            val payload = SmsSendResultPayload(
                requestId = requireSmsString(obj, "request_id"),
                status = requireSmsString(obj, "status"),
                error = requireSmsString(obj, "error"),
                msgId = requireSmsString(obj, "msg_id"),
                threadId = requireSmsString(obj, "thread_id"),
            )
            payload.validate()
            return payload
        }
    }
}

data class ContactEntryPayload(
    val contactId: String,
    val displayName: String,
    val phoneNumber: String,
    val phoneLabel: String,
) {
    fun validate() {
        if (contactId.isBlank()) {
            throw ProtocolException("Field 'contact_id' must be a non-blank string")
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("contact_id", JsonPrimitive(contactId))
            put("display_name", JsonPrimitive(displayName))
            put("phone_number", JsonPrimitive(phoneNumber))
            put("phone_label", JsonPrimitive(phoneLabel))
        }
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): ContactEntryPayload {
            val payload = ContactEntryPayload(
                contactId = requireSmsNonBlankString(obj, "contact_id"),
                displayName = requireSmsString(obj, "display_name"),
                phoneNumber = requireSmsString(obj, "phone_number"),
                phoneLabel = requireSmsString(obj, "phone_label"),
            )
            payload.validate()
            return payload
        }
    }
}

data class ContactsSearchRequestPayload(
    val query: String,
    val limit: Int = 20,
) {
    fun validate() {
        if (query.length > Phase3Plan1Limits.CONTACTS_QUERY_MAX_CHARS) {
            throw ProtocolException(
                "Field 'query' exceeds ${Phase3Plan1Limits.CONTACTS_QUERY_MAX_CHARS} chars (got ${query.length})",
            )
        }
        if (limit !in Phase3Plan1Limits.CONTACTS_LIMIT_MIN..Phase3Plan1Limits.CONTACTS_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'limit' must be in ${Phase3Plan1Limits.CONTACTS_LIMIT_MIN}..${Phase3Plan1Limits.CONTACTS_LIMIT_MAX}, got $limit",
            )
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("query", JsonPrimitive(query))
            put("limit", JsonPrimitive(limit))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.CONTACTS_SEARCH_REQUEST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): ContactsSearchRequestPayload {
            val payload = ContactsSearchRequestPayload(
                query = requireSmsString(obj, "query"),
                limit = requireSmsIntInRange(
                    obj,
                    "limit",
                    Phase3Plan1Limits.CONTACTS_LIMIT_MIN,
                    Phase3Plan1Limits.CONTACTS_LIMIT_MAX,
                ),
            )
            payload.validate()
            return payload
        }
    }
}

data class ContactsSearchResponsePayload(
    val permissionGranted: Boolean,
    val contacts: List<ContactEntryPayload>,
) {
    fun validate() {
        if (contacts.size > Phase3Plan1Limits.CONTACTS_LIMIT_MAX) {
            throw ProtocolException(
                "Field 'contacts' exceeds ${Phase3Plan1Limits.CONTACTS_LIMIT_MAX} items, got ${contacts.size}",
            )
        }
        contacts.forEach { it.validate() }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("permission_granted", JsonPrimitive(permissionGranted))
            put("contacts", buildJsonArray { contacts.forEach { add(it.toJsonObject()) } })
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.CONTACTS_SEARCH_RESPONSE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): ContactsSearchResponsePayload {
            val rawContacts = obj["contacts"] as? JsonArray
                ?: throw ProtocolException("Field 'contacts' must be a JSON array")
            val contacts = rawContacts.map { elem ->
                val itemObj = elem as? JsonObject
                    ?: throw ProtocolException("Each entry in 'contacts' must be a JSON object")
                ContactEntryPayload.fromJsonObject(itemObj)
            }
            val payload = ContactsSearchResponsePayload(
                permissionGranted = requireSmsBool(obj, "permission_granted"),
                contacts = contacts,
            )
            payload.validate()
            return payload
        }
    }
}

data class SmsChangedPayload(
    val reason: String,
    val threadId: String = "",
    val sender: String = "",
    val displayName: String = "",
    val bodyPreview: String = "",
) {
    fun validate() {
        if (reason !in Phase3Plan1Limits.CHANGED_REASONS) {
            throw ProtocolException(
                "Invalid sms_changed reason '$reason'; expected one of ${Phase3Plan1Limits.CHANGED_REASONS.sorted()}",
            )
        }
        if (bodyPreview.length > Phase3Plan1Limits.SMS_BODY_PREVIEW_MAX_CHARS) {
            throw ProtocolException(
                "Field 'body_preview' exceeds ${Phase3Plan1Limits.SMS_BODY_PREVIEW_MAX_CHARS} chars (got ${bodyPreview.length})",
            )
        }
    }

    fun toJsonObject(): JsonObject {
        validate()
        return buildJsonObject {
            put("reason", JsonPrimitive(reason))
            put("thread_id", JsonPrimitive(threadId))
            put("sender", JsonPrimitive(sender))
            put("display_name", JsonPrimitive(displayName))
            put("body_preview", JsonPrimitive(bodyPreview))
        }
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SMS_CHANGED,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): SmsChangedPayload {
            val payload = SmsChangedPayload(
                reason = requireSmsString(obj, "reason"),
                threadId = requireSmsString(obj, "thread_id"),
                sender = requireSmsString(obj, "sender"),
                displayName = requireSmsString(obj, "display_name"),
                bodyPreview = requireSmsString(obj, "body_preview"),
            )
            payload.validate()
            return payload
        }
    }
}

private fun requireSmsBool(obj: JsonObject, key: String): Boolean {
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

private fun requireSmsIntMin(obj: JsonObject, key: String, min: Int): Int {
    val value = requireSmsLongMin(obj, key, min.toLong())
    if (value > Int.MAX_VALUE.toLong()) {
        throw ProtocolException("Field '$key' exceeds Int.MAX_VALUE: $value")
    }
    return value.toInt()
}

private fun requireSmsIntInRange(obj: JsonObject, key: String, min: Int, max: Int): Int {
    val value = requireSmsLongMin(obj, key, min.toLong())
    if (value > max.toLong()) {
        throw ProtocolException("Field '$key' must be in $min..$max, got $value")
    }
    return value.toInt()
}

private fun requireSmsLongMin(obj: JsonObject, key: String, min: Long): Long {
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

private fun requireSmsString(obj: JsonObject, key: String): String {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || !elem.isString) {
        throw ProtocolException("Field '$key' must be a string")
    }
    return elem.content
}

private fun requireSmsNonBlankString(obj: JsonObject, key: String): String {
    val value = requireSmsString(obj, key)
    if (value.isBlank()) {
        throw ProtocolException("Field '$key' must be a non-blank string")
    }
    return value
}
