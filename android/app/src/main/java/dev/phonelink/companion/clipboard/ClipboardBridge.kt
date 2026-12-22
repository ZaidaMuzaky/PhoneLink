package dev.phonelink.companion.clipboard

import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import androidx.core.content.FileProvider
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest
import java.util.Locale
import java.util.UUID

sealed class LocalClip {
    data class Text(
        val text: String,
        val sizeBytes: Int,
        val sha256Hex: String,
    ) : LocalClip()

    data class Image(
        val uriString: String,
        val bytes: ByteArray,
        val mimeType: String,
        val sizeBytes: Int,
        val sha256Hex: String,
    ) : LocalClip() {
        override fun equals(other: Any?): Boolean {
            if (this === other) return true
            if (other !is Image) return false
            return uriString == other.uriString &&
                bytes.contentEquals(other.bytes) &&
                mimeType == other.mimeType &&
                sizeBytes == other.sizeBytes &&
                sha256Hex == other.sha256Hex
        }

        override fun hashCode(): Int {
            var result = uriString.hashCode()
            result = 31 * result + bytes.contentHashCode()
            result = 31 * result + mimeType.hashCode()
            result = 31 * result + sizeBytes
            result = 31 * result + sha256Hex.hashCode()
            return result
        }
    }

    data object SensitiveSkipped : LocalClip()

    data class TooLarge(
        val contentType: String,
        val sizeBytes: Long,
    ) : LocalClip()

    data object Empty : LocalClip()
}

object ClipboardBridge {
    const val CLIPBOARD_CACHE_SUBDIR = "clipboard"
    const val MAX_CACHED_CLIPBOARD_IMAGES = 5
    const val EXTRA_IS_SENSITIVE_KEY = "android.content.extra.IS_SENSITIVE"

    fun pruneCacheDir(
        dir: File,
        maxFiles: Int = MAX_CACHED_CLIPBOARD_IMAGES,
        keepFile: File? = null,
    ) {
        if (!dir.exists() || !dir.isDirectory) return
        val files = dir.listFiles()?.filter { it.isFile && !it.name.endsWith(".tmp") } ?: return
        val limit = maxFiles.coerceAtLeast(0)
        if (files.size <= limit) return
        val keepCanonical = keepFile?.let {
            try {
                it.canonicalPath
            } catch (_: IOException) {
                it.absolutePath
            }
        }
        val candidates = files.filter { f ->
            if (keepCanonical == null) {
                true
            } else {
                val fCanonical = try {
                    f.canonicalPath
                } catch (_: IOException) {
                    f.absolutePath
                }
                fCanonical != keepCanonical
            }
        }
        val sorted = candidates.sortedWith(compareBy<File>({ it.lastModified() }, { it.name }))
        val toDelete = (files.size - limit).coerceAtMost(sorted.size)
        for (i in 0 until toDelete) {
            sorted[i].delete()
        }
    }

    fun imageExtensionForMime(mimeType: String): String = when (mimeType) {
        "image/png" -> "png"
        "image/jpeg" -> "jpg"
        "image/webp" -> "webp"
        else -> throw IllegalArgumentException("Unsupported clipboard image MIME type: $mimeType")
    }

    fun readStreamBounded(input: InputStream, maxBytes: Int): ByteArray? {
        if (maxBytes < 0) return null
        val limit = maxBytes.toLong() + 1L
        val buffer = ByteArray(minOf(8_192L, limit).toInt())
        val out = ByteArrayOutputStream()
        var total = 0L
        return try {
            while (total < limit) {
                val toRead = minOf(buffer.size.toLong(), limit - total).toInt()
                val n = input.read(buffer, 0, toRead)
                if (n < 0) break
                if (n == 0) continue
                out.write(buffer, 0, n)
                total += n
            }
            out.toByteArray()
        } catch (_: IOException) {
            null
        }
    }

    fun extractLocalClip(
        isSensitive: Boolean,
        text: CharSequence?,
        imageUriString: String?,
        readImageBytes: (() -> ByteArray?)?,
        loopGuard: ClipboardLoopGuard,
        force: Boolean,
    ): LocalClip {
        if (isSensitiveClip(isSensitive)) {
            return LocalClip.SensitiveSkipped
        }
        if (text != null) {
            val textStr = text.toString()
            if (textStr.isNotEmpty()) {
                val utf8 = textStr.toByteArray(Charsets.UTF_8)
                if (utf8.size > Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES) {
                    return LocalClip.TooLarge("text", utf8.size.toLong())
                }
                val hash = sha256Hex(utf8)
                if (!loopGuard.shouldSendLocal(hash, force = force)) {
                    return LocalClip.Empty
                }
                return LocalClip.Text(textStr, utf8.size, hash)
            }
            if (imageUriString == null || readImageBytes == null) {
                return LocalClip.Empty
            }
        }
        if (imageUriString != null && readImageBytes != null) {
            val bytes = readImageBytes() ?: return LocalClip.Empty
            if (bytes.isEmpty()) return LocalClip.Empty
            if (bytes.size.toLong() > Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES) {
                return LocalClip.TooLarge("image", bytes.size.toLong())
            }
            val mime = detectImageMime(bytes) ?: return LocalClip.Empty
            val hash = sha256Hex(bytes)
            if (!loopGuard.shouldSendLocal(hash, force = force)) {
                return LocalClip.Empty
            }
            return LocalClip.Image(imageUriString, bytes, mime, bytes.size, hash)
        }
        return LocalClip.Empty
    }

    fun stageRemoteImage(
        sourceFile: File,
        cacheDir: File,
        mimeType: String,
        expectedHashHex: String,
        maxFiles: Int = MAX_CACHED_CLIPBOARD_IMAGES,
    ): File? {
        if (!sourceFile.isFile) return null
        val maxBytes = Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES
        val expectedLength = sourceFile.length()
        if (expectedLength !in 1L..maxBytes) return null
        if (mimeType !in Phase2Plan2Limits.IMAGE_MIME_TYPES) return null
        val normalizedExpected = expectedHashHex.lowercase(Locale.ROOT)
        if (!Phase2Plan2Limits.SHA256_REGEX.matches(normalizedExpected)) return null

        val header = ByteArray(12)
        val headerLen = try {
            FileInputStream(sourceFile).use { input ->
                var off = 0
                while (off < header.size) {
                    val n = input.read(header, off, header.size - off)
                    if (n < 0) break
                    off += n
                }
                off
            }
        } catch (_: IOException) {
            return null
        }
        if (headerLen <= 0 || detectImageMime(header.copyOf(headerLen)) != mimeType) return null

        if (!cacheDir.exists() && !cacheDir.mkdirs()) return null
        if (!cacheDir.isDirectory) return null

        val ext = imageExtensionForMime(mimeType)
        val id = "${System.currentTimeMillis()}-${UUID.randomUUID().toString().take(8)}"
        val tmpFile = File(cacheDir, ".clip-$id.tmp")
        val destFile = File(cacheDir, "clip-$id.$ext")
        var moved = false

        return try {
            val digest = MessageDigest.getInstance("SHA-256")
            val buffer = ByteArray(8_192)
            val streamHeader = ByteArray(12)
            var streamHeaderLen = 0
            var total = 0L

            FileInputStream(sourceFile).use { input ->
                FileOutputStream(tmpFile).use { output ->
                    while (true) {
                        val n = input.read(buffer)
                        if (n < 0) break
                        if (streamHeaderLen < streamHeader.size) {
                            val copyLen = minOf(n, streamHeader.size - streamHeaderLen)
                            System.arraycopy(buffer, 0, streamHeader, streamHeaderLen, copyLen)
                            streamHeaderLen += copyLen
                        }
                        total += n
                        if (total > maxBytes) {
                            tmpFile.delete()
                            return null
                        }
                        digest.update(buffer, 0, n)
                        output.write(buffer, 0, n)
                    }
                    output.flush()
                }
            }

            if (total !in 1L..maxBytes) {
                tmpFile.delete()
                return null
            }
            if (streamHeaderLen <= 0 || detectImageMime(streamHeader.copyOf(streamHeaderLen)) != mimeType) {
                tmpFile.delete()
                return null
            }
            val actualHash = digestToHex(digest.digest())
            if (actualHash != normalizedExpected) {
                tmpFile.delete()
                return null
            }
            if (!tmpFile.renameTo(destFile)) {
                tmpFile.delete()
                return null
            }
            moved = true
            pruneCacheDir(cacheDir, maxFiles, keepFile = destFile)
            destFile
        } catch (_: Exception) {
            tmpFile.delete()
            if (moved) destFile.delete()
            null
        }
    }

    fun isClipSensitive(description: ClipDescription?): Boolean =
        isSensitiveClip(description?.extras?.getBoolean(EXTRA_IS_SENSITIVE_KEY, false) == true)

    fun readLocalClip(
        context: Context,
        loopGuard: ClipboardLoopGuard,
        force: Boolean,
    ): LocalClip {
        val cm = context.getSystemService(ClipboardManager::class.java) ?: return LocalClip.Empty
        val clip = try {
            cm.primaryClip
        } catch (_: SecurityException) {
            return LocalClip.Empty
        } ?: return LocalClip.Empty

        if (isClipSensitive(clip.description)) {
            return LocalClip.SensitiveSkipped
        }
        if (clip.itemCount <= 0) {
            return LocalClip.Empty
        }
        val item = clip.getItemAt(0)
        val uri = item.uri
        val isImageMime = uri != null && (
            clip.description?.hasMimeType("image/*") == true ||
                try {
                    context.contentResolver.getType(uri)?.startsWith("image/") == true
                } catch (_: SecurityException) {
                    false
                }
            )
        val imageUri = if (isImageMime) uri else null
        val maxImageBytes = Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES.toInt()
        return extractLocalClip(
            isSensitive = false,
            text = item.text,
            imageUriString = imageUri?.toString(),
            readImageBytes = imageUri?.let { targetUri ->
                {
                    try {
                        context.contentResolver.openInputStream(targetUri)?.use { stream ->
                            readStreamBounded(stream, maxImageBytes)
                        }
                    } catch (_: IOException) {
                        null
                    } catch (_: SecurityException) {
                        null
                    }
                }
            },
            loopGuard = loopGuard,
            force = force,
        )
    }

    fun applyRemoteText(
        context: Context,
        text: String,
        hashHex: String,
        loopGuard: ClipboardLoopGuard,
    ): Boolean {
        val utf8 = text.toByteArray(Charsets.UTF_8)
        if (utf8.size > Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES) return false
        val normalized = hashHex.lowercase(Locale.ROOT)
        if (!Phase2Plan2Limits.SHA256_REGEX.matches(normalized)) return false
        if (sha256Hex(utf8) != normalized) return false
        val cm = context.getSystemService(ClipboardManager::class.java) ?: return false
        return try {
            loopGuard.recordRemote(normalized)
            cm.setPrimaryClip(ClipData.newPlainText("PhoneLink", text))
            true
        } catch (_: SecurityException) {
            false
        }
    }

    fun applyRemoteImage(
        context: Context,
        sourceFile: File,
        mimeType: String,
        hashHex: String,
        loopGuard: ClipboardLoopGuard,
    ): Boolean {
        val cm = context.getSystemService(ClipboardManager::class.java) ?: return false
        val cacheDir = File(context.cacheDir, CLIPBOARD_CACHE_SUBDIR)
        val stagedFile = stageRemoteImage(
            sourceFile = sourceFile,
            cacheDir = cacheDir,
            mimeType = mimeType,
            expectedHashHex = hashHex,
            maxFiles = MAX_CACHED_CLIPBOARD_IMAGES,
        ) ?: return false
        return try {
            val contentUri = FileProvider.getUriForFile(
                context,
                "${context.packageName}.fileprovider",
                stagedFile,
            )
            loopGuard.recordRemote(hashHex.lowercase(Locale.ROOT))
            cm.setPrimaryClip(ClipData.newUri(context.contentResolver, "PhoneLink Image", contentUri))
            true
        } catch (_: IllegalArgumentException) {
            false
        } catch (_: SecurityException) {
            false
        }
    }

    private fun digestToHex(digest: ByteArray): String {
        val chars = CharArray(digest.size * 2)
        val hex = "0123456789abcdef"
        for (i in digest.indices) {
            val v = digest[i].toInt() and 0xFF
            chars[i * 2] = hex[v ushr 4]
            chars[i * 2 + 1] = hex[v and 0x0F]
        }
        return String(chars)
    }
}
