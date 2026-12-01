package dev.phonelink.companion.security

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.security.MessageDigest
import java.util.Locale

private val HEX_32_REGEX = Regex("^[0-9a-fA-F]{32}$")
private val HEX_64_REGEX = Regex("^[0-9a-fA-F]{64}$")

data class PairingPayload(
    val v: Int,
    val ips: List<String>,
    val port: Int,
    val token: String,
    val certSha256: String,
    val host: String,
) {
    companion object {
        fun parse(rawJson: String): Result<PairingPayload> = runCatching {
            val root = Json.parseToJsonElement(rawJson) as? JsonObject
                ?: throw IllegalArgumentException("Pairing payload must be a JSON object")

            val vElem = root["v"] as? JsonPrimitive
            val v = if (vElem != null && !vElem.isString) vElem.content.toIntOrNull() else null
            if (v != 1) {
                throw IllegalArgumentException("Unsupported pairing payload version: ${root["v"]}")
            }

            val ipsArray = root["ips"] as? JsonArray
                ?: throw IllegalArgumentException("Pairing payload 'ips' must be a JSON array")
            if (ipsArray.isEmpty()) {
                throw IllegalArgumentException("Pairing payload 'ips' must be non-empty")
            }
            val ips = ipsArray.map { elem ->
                val prim = elem as? JsonPrimitive
                if (prim == null || !prim.isString || prim.content.isBlank()) {
                    throw IllegalArgumentException("Pairing payload 'ips' must contain non-empty strings")
                }
                prim.content
            }

            val portElem = root["port"] as? JsonPrimitive
            val port = if (portElem != null && !portElem.isString) portElem.content.toIntOrNull() else null
            if (port == null || port !in 1..65535) {
                throw IllegalArgumentException("Pairing payload 'port' must be in 1..65535")
            }

            val tokenElem = root["token"] as? JsonPrimitive
            val token = if (tokenElem != null && tokenElem.isString) tokenElem.content else null
            if (token == null || !HEX_32_REGEX.matches(token)) {
                throw IllegalArgumentException("Pairing payload 'token' must be a 32-char hex string")
            }

            val certElem = root["cert_sha256"] as? JsonPrimitive
            val certSha256 = if (certElem != null && certElem.isString) certElem.content else null
            if (certSha256 == null || !HEX_64_REGEX.matches(certSha256)) {
                throw IllegalArgumentException("Pairing payload 'cert_sha256' must be a 64-char hex string")
            }

            val hostElem = root["host"] as? JsonPrimitive
            val host = if (hostElem != null && hostElem.isString) hostElem.content else null
            if (host.isNullOrBlank()) {
                throw IllegalArgumentException("Pairing payload 'host' must be a non-empty string")
            }

            PairingPayload(
                v = v,
                ips = ips,
                port = port,
                token = token.lowercase(Locale.ROOT),
                certSha256 = certSha256.lowercase(Locale.ROOT),
                host = host,
            )
        }
    }
}

fun deriveVerificationCode(desktopFpHex: String, clientFpHex: String): String {
    val material =
        "phonelink-v1-sas:${desktopFpHex.lowercase(Locale.ROOT)}:${clientFpHex.lowercase(Locale.ROOT)}"
            .toByteArray(Charsets.US_ASCII)
    val digest = MessageDigest.getInstance("SHA-256").digest(material)
    val value = ((digest[0].toLong() and 0xFFL) shl 24) or
        ((digest[1].toLong() and 0xFFL) shl 16) or
        ((digest[2].toLong() and 0xFFL) shl 8) or
        (digest[3].toLong() and 0xFFL)
    val code = value % 1_000_000L
    return String.format(Locale.ROOT, "%06d", code)
}
