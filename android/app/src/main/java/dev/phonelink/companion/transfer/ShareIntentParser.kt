package dev.phonelink.companion.transfer

import java.util.Locale

sealed class ShareContent {
    data class Files(val uris: List<String>) : ShareContent()
    data class PlainText(val text: String) : ShareContent()
    data object Empty : ShareContent()
}

object ShareIntentParser {
    const val ACTION_SEND = "android.intent.action.SEND"
    const val ACTION_SEND_MULTIPLE = "android.intent.action.SEND_MULTIPLE"

    private const val CONTENT_SCHEME = "content://"
    private const val FILE_SCHEME = "file://"

    fun classifyShare(
        action: String?,
        mimeType: String?,
        extraText: String?,
        singleStream: String?,
        multipleStreams: List<String>?,
        clipDataUris: List<String>?,
    ): ShareContent {
        val streamUris = extractStreamUris(
            action = action,
            singleStream = singleStream,
            multipleStreams = multipleStreams,
            clipDataUris = clipDataUris,
        )
        if (streamUris.isNotEmpty()) {
            return ShareContent.Files(streamUris)
        }
        if (action == ACTION_SEND && isPlainTextMime(mimeType) && !extraText.isNullOrEmpty()) {
            return ShareContent.PlainText(extraText)
        }
        return ShareContent.Empty
    }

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

    private fun isPlainTextMime(mimeType: String?): Boolean {
        if (mimeType == null) return false
        val normalized = mimeType.trim().lowercase(Locale.ROOT)
        return normalized == "text/plain" || normalized.startsWith("text/plain;")
    }

    private fun isSupportedUri(value: String): Boolean {
        if (value.isEmpty()) return false
        val lower = value.lowercase(Locale.ROOT)
        return (lower.startsWith(CONTENT_SCHEME) && value.length > CONTENT_SCHEME.length) ||
            (lower.startsWith(FILE_SCHEME) && value.length > FILE_SCHEME.length)
    }
}
