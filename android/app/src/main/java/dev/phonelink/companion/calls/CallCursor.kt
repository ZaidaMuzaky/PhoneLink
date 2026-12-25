package dev.phonelink.companion.calls

data class ParsedCallCursor(
    val timestampMs: Long,
    val id: Long,
)

object CallCursor {
    private val CURSOR_PATTERN = Regex("^[0-9]+:[0-9]+\\z")

    fun format(timestampMs: Long, id: Long): String {
        require(timestampMs >= 0L) { "timestampMs must be >= 0, got $timestampMs" }
        require(id >= 0L) { "id must be >= 0, got $id" }
        return "$timestampMs:$id"
    }

    fun parse(raw: String): ParsedCallCursor? {
        if (!CURSOR_PATTERN.matches(raw)) return null
        val sep = raw.indexOf(':')
        if (sep <= 0 || sep >= raw.lastIndex) return null
        val timestampMs = raw.substring(0, sep).toLongOrNull()?.takeIf { it >= 0L } ?: return null
        val id = raw.substring(sep + 1).toLongOrNull()?.takeIf { it >= 0L } ?: return null
        return ParsedCallCursor(timestampMs = timestampMs, id = id)
    }
}
