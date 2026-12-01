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
    capabilities: List<String> = listOf("notifications", "screen"),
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
