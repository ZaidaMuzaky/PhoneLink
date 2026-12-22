package dev.phonelink.companion.transfer

import java.util.Locale

object ShareIntentParser {
    const val ACTION_SEND = "android.intent.action.SEND"
    const val ACTION_SEND_MULTIPLE = "android.intent.action.SEND_MULTIPLE"

    private const val CONTENT_SCHEME = "content://"
    private const val FILE_SCHEME = "file://"

    fun extractStreamUris(
        action: String?,
        singleStream: String?,
        multipleStreams: List<String>?,
        clipDataUris: List<String>?,
    ): List<String> {
        val candidates: List<String> = when (action) {
            ACTION_SEND -> buildList {
                if (singleStream != null) add(singleStream)
                if (clipDataUris != null) addAll(clipDataUris)
            }
            ACTION_SEND_MULTIPLE -> buildList {
                if (multipleStreams != null) addAll(multipleStreams)
                if (clipDataUris != null) addAll(clipDataUris)
            }
            else -> return emptyList()
        }

        val seen = LinkedHashSet<String>(candidates.size)
        for (raw in candidates) {
            val trimmed = raw.trim()
            if (isSupportedUri(trimmed)) {
                seen.add(trimmed)
            }
        }
        return ArrayList(seen)
    }

    private fun isSupportedUri(value: String): Boolean {
        if (value.isEmpty()) return false
        val lower = value.lowercase(Locale.ROOT)
        return (lower.startsWith(CONTENT_SCHEME) && value.length > CONTENT_SCHEME.length) ||
            (lower.startsWith(FILE_SCHEME) && value.length > FILE_SCHEME.length)
    }
}
