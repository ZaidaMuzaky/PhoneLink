package dev.phonelink.companion.photos

data class ParsedCursor(
    val dateAddedSec: Long,
    val id: Long,
)

object PhotoCursor {
    private val CURSOR_PATTERN = Regex("^[0-9]+:[0-9]+\\z")

    fun format(dateAddedSec: Long, id: Long): String {
        require(dateAddedSec >= 0L) { "dateAddedSec must be >= 0, got $dateAddedSec" }
        require(id >= 0L) { "id must be >= 0, got $id" }
        return "$dateAddedSec:$id"
    }

    fun parse(raw: String): ParsedCursor? {
        if (!CURSOR_PATTERN.matches(raw)) return null
        val sep = raw.indexOf(':')
        if (sep <= 0 || sep >= raw.lastIndex) return null
        val dateAddedSec = raw.substring(0, sep).toLongOrNull()?.takeIf { it >= 0L } ?: return null
        val id = raw.substring(sep + 1).toLongOrNull()?.takeIf { it >= 0L } ?: return null
        return ParsedCursor(dateAddedSec = dateAddedSec, id = id)
    }
}
