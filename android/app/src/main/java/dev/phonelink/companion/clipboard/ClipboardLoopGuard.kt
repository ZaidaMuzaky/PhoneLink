package dev.phonelink.companion.clipboard

import java.security.MessageDigest

private val SHA256_HEX_REGEX = Regex("^[0-9a-f]{64}\\z")
private val PNG_MAGIC = byteArrayOf(0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A)
private val JPEG_MAGIC = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte())
private val RIFF_MAGIC = byteArrayOf(0x52, 0x49, 0x46, 0x46)
private val WEBP_MAGIC = byteArrayOf(0x57, 0x45, 0x42, 0x50)

fun sha256Hex(bytes: ByteArray): String {
    val digest = MessageDigest.getInstance("SHA-256").digest(bytes)
    val chars = CharArray(digest.size * 2)
    val hex = "0123456789abcdef"
    for (i in digest.indices) {
        val v = digest[i].toInt() and 0xFF
        chars[i * 2] = hex[v ushr 4]
        chars[i * 2 + 1] = hex[v and 0x0F]
    }
    return String(chars)
}

fun detectImageMime(header: ByteArray): String? {
    if (header.size >= PNG_MAGIC.size && PNG_MAGIC.indices.all { header[it] == PNG_MAGIC[it] }) {
        return "image/png"
    }
    if (header.size >= JPEG_MAGIC.size && JPEG_MAGIC.indices.all { header[it] == JPEG_MAGIC[it] }) {
        return "image/jpeg"
    }
    if (
        header.size >= 12 &&
        RIFF_MAGIC.indices.all { header[it] == RIFF_MAGIC[it] } &&
        WEBP_MAGIC.indices.all { header[8 + it] == WEBP_MAGIC[it] }
    ) {
        return "image/webp"
    }
    return null
}

fun isSensitiveClip(extrasFlag: Boolean): Boolean = extrasFlag

private fun normalizeHash(value: String): String? {
    val lowered = value.lowercase()
    return if (SHA256_HEX_REGEX.matches(lowered)) lowered else null
}

class ClipboardLoopGuard(
    private val dedupeWindowMs: Long = 5_000L,
    private val clockMs: () -> Long = { System.nanoTime() / 1_000_000L },
) {
    private var lastRemoteHash: String? = null
    private var lastSentHash: String? = null
    private var lastSentMs: Long? = null

    @Synchronized
    fun recordRemote(sha256Hex: String) {
        normalizeHash(sha256Hex)?.let { lastRemoteHash = it }
    }

    @Synchronized
    fun recordSent(sha256Hex: String) {
        normalizeHash(sha256Hex)?.let {
            lastSentHash = it
            lastSentMs = clockMs()
        }
    }

    @Synchronized
    fun shouldSendLocal(sha256Hex: String, force: Boolean = false): Boolean {
        val normalized = normalizeHash(sha256Hex) ?: return false
        if (force) return true
        if (lastRemoteHash == normalized) return false
        val sentAt = lastSentMs
        if (lastSentHash == normalized && sentAt != null && (clockMs() - sentAt) < dedupeWindowMs) {
            return false
        }
        return true
    }
}
