package dev.phonelink.companion.protocol

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import java.util.UUID

object MessageTypes {
    const val PAIR_REQUEST = "pair_request"
    const val PAIR_CONFIRM = "pair_confirm"
    const val PAIR_RESULT = "pair_result"
    const val HELLO = "hello"
    const val PING = "ping"
    const val PONG = "pong"

    const val DEVICE_STATUS = "device_status"
    const val LOCK_STATE = "lock_state"
    const val QUICK_TOGGLE = "quick_toggle"
    const val QUICK_TOGGLE_STATE = "quick_toggle_state"
    const val MEDIA_METADATA = "media_metadata"
    const val MEDIA_ACTION = "media_action"
    const val NOTIFICATION_SYNC = "notification_sync"
    const val NOTIFICATION_POST = "notification_post"
    const val NOTIFICATION_DISMISS = "notification_dismiss"
    const val NOTIFICATION_REPLY = "notification_reply"
    const val NOTIFICATION_APPS = "notification_apps"
    const val NOTIFICATION_FILTER_UPDATE = "notification_filter_update"

    const val SCREEN_START = "screen_start"
    const val SCREEN_STOP = "screen_stop"
    const val SCREEN_CONFIG = "screen_config"
    const val REQUEST_KEYFRAME = "request_keyframe"
    const val INPUT_EVENT = "input_event"

    const val TRANSFER_OFFER = "transfer_offer"
    const val TRANSFER_ACCEPT = "transfer_accept"
    const val TRANSFER_CANCEL = "transfer_cancel"
    const val TRANSFER_COMPLETE = "transfer_complete"

    const val CLIPBOARD_SYNC = "clipboard_sync"

    const val PHOTOS_LIST_REQUEST = "photos_list_request"
    const val PHOTOS_LIST_RESPONSE = "photos_list_response"
    const val PHOTO_THUMBNAIL_REQUEST = "photo_thumbnail_request"
    const val PHOTO_THUMBNAIL_RESPONSE = "photo_thumbnail_response"
    const val PHOTO_DOWNLOAD_REQUEST = "photo_download_request"
    const val PHOTOS_CHANGED = "photos_changed"

    const val SMS_THREADS_REQUEST = "sms_threads_request"
    const val SMS_THREADS_RESPONSE = "sms_threads_response"
    const val SMS_MESSAGES_REQUEST = "sms_messages_request"
    const val SMS_MESSAGES_RESPONSE = "sms_messages_response"
    const val SMS_SEND_REQUEST = "sms_send_request"
    const val SMS_SEND_RESULT = "sms_send_result"
    const val CONTACTS_SEARCH_REQUEST = "contacts_search_request"
    const val CONTACTS_SEARCH_RESPONSE = "contacts_search_response"
    const val SMS_CHANGED = "sms_changed"

    const val CALL_STATE = "call_state"
    const val CALL_ACTION = "call_action"
    const val CALL_ACTION_RESULT = "call_action_result"
    const val CALL_LOG_REQUEST = "call_log_request"
    const val CALL_LOG_RESPONSE = "call_log_response"
    const val CALLS_CHANGED = "calls_changed"
}

@Serializable
data class Envelope(
    val v: Int,
    val id: String,
    val type: String,
    val ts: Long,
    val payload: JsonObject,
)

fun makeEnvelope(
    type: String,
    payload: JsonObject = JsonObject(emptyMap()),
    id: String = UUID.randomUUID().toString(),
    ts: Long = System.currentTimeMillis(),
): Envelope = Envelope(
    v = 1,
    id = id,
    type = type,
    ts = ts,
    payload = payload,
)

fun makePairRequest(
    mode: String,
    credential: String,
    deviceId: String,
    deviceName: String,
    clientCertPem: String,
): Envelope = makeEnvelope(
    type = MessageTypes.PAIR_REQUEST,
    payload = buildJsonObject {
        put("mode", JsonPrimitive(mode))
        put("credential", JsonPrimitive(credential))
        put("device_id", JsonPrimitive(deviceId))
        put("device_name", JsonPrimitive(deviceName))
        put("client_cert_pem", JsonPrimitive(clientCertPem))
    },
)

fun makeHello(
    channel: String,
    sessionId: String,
    deviceId: String,
    deviceName: String,
    appVersion: String = "0.1.0",
    capabilities: List<String> = listOf(
        "notifications",
        "device_status",
        "quick_toggles",
        "media",
        "screen",
        "files",
        "clipboard",
        "photos",
        "sms",
        "calls",
    ),
): Envelope = makeEnvelope(
    type = MessageTypes.HELLO,
    payload = buildJsonObject {
        put("channel", JsonPrimitive(channel))
        put("session_id", JsonPrimitive(sessionId))
        put("device_id", JsonPrimitive(deviceId))
        put("device_name", JsonPrimitive(deviceName))
        put("app_version", JsonPrimitive(appVersion))
        put(
            "capabilities",
            buildJsonArray {
                capabilities.forEach { add(JsonPrimitive(it)) }
            },
        )
    },
)

fun makePing(): Envelope = makeEnvelope(type = MessageTypes.PING)

fun makePong(): Envelope = makeEnvelope(type = MessageTypes.PONG)
