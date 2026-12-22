package dev.phonelink.companion.transfer

object TransferNaming {
    const val MAX_FILENAME_UTF8_BYTES = 255

    private val TRANSFER_ID_REGEX = Regex("^[A-Za-z0-9_-]{1,128}\\z")

    fun isValidTransferId(id: String): Boolean = TRANSFER_ID_REGEX.matches(id)

    fun sanitizeFilename(rawName: String, fallback: String = "file"): String {
        val safeFallback = fallback.ifEmpty { "file" }

        // Strip NUL bytes and ASCII control characters before path splitting.
        val cleaned = buildString(rawName.length) {
            for (ch in rawName) {
                val code = ch.code
                if (code >= 0x20 && code != 0x7F) {
                    append(ch)
                }
            }
        }

        // Strip Unix and Windows directory components.
        var base = cleaned.replace('\\', '/').substringAfterLast('/')

        // Repeatedly strip leading dots/whitespace and trailing whitespace.
        while (true) {
            val updated = base
                .trimStart { it == '.' || it == ' ' || it == '\t' || it == '\r' || it == '\n' }
                .trimEnd { it == ' ' || it == '\t' || it == '\r' || it == '\n' }
            if (updated == base) break
            base = updated
        }

        if (base.isEmpty()) return safeFallback
        return truncatePreservingExtension(base, MAX_FILENAME_UTF8_BYTES)
    }

    fun deduplicateName(existingNames: Set<String>, filename: String): String {
        val safe = sanitizeFilename(filename)
        if (safe !in existingNames) return safe

        val (stem, suffix) = splitStemAndSuffix(safe)
        val suffixBytes = suffix.toByteArray(Charsets.UTF_8).size
        var counter = 1
        while (true) {
            val tag = " ($counter)"
            val tagBytes = tag.toByteArray(Charsets.UTF_8).size
            val maxStemBytes = MAX_FILENAME_UTF8_BYTES - tagBytes - suffixBytes
            val candidate = if (maxStemBytes > 0) {
                "${truncateUtf8CodePoints(stem, maxStemBytes)}$tag$suffix"
            } else {
                truncateUtf8CodePoints("$stem$tag$suffix", MAX_FILENAME_UTF8_BYTES)
            }
            if (candidate !in existingNames) return candidate
            counter++
        }
    }

    private fun splitStemAndSuffix(filename: String): Pair<String, String> {
        val dotIdx = filename.lastIndexOf('.')
        return if (dotIdx in 1 until filename.length - 1) {
            filename.substring(0, dotIdx) to filename.substring(dotIdx)
        } else {
            filename to ""
        }
    }

    private fun truncatePreservingExtension(name: String, maxBytes: Int): String {
        if (name.toByteArray(Charsets.UTF_8).size <= maxBytes) return name
        val dotIdx = name.lastIndexOf('.')
        if (dotIdx in 1 until name.length - 1) {
            val stem = name.substring(0, dotIdx)
            val ext = name.substring(dotIdx)
            val extBytes = ext.toByteArray(Charsets.UTF_8).size
            if (extBytes < maxBytes) {
                return truncateUtf8CodePoints(stem, maxBytes - extBytes) + ext
            }
        }
        return truncateUtf8CodePoints(name, maxBytes)
    }

    private fun truncateUtf8CodePoints(text: String, maxBytes: Int): String {
        if (maxBytes <= 0) return ""
        var used = 0
        var i = 0
        while (i < text.length) {
            val cp = text.codePointAt(i)
            val charCount = Character.charCount(cp)
            val utf8Len = when {
                cp <= 0x7F -> 1
                cp <= 0x7FF -> 2
                cp <= 0xFFFF -> 3
                else -> 4
            }
            if (used + utf8Len > maxBytes) break
            used += utf8Len
            i += charCount
        }
        return text.substring(0, i)
    }
}
