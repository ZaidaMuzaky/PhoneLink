package dev.phonelink.companion.clipboard

import dev.phonelink.companion.protocol.ClipboardSyncPayload
import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import dev.phonelink.companion.transfer.TransferSource
import kotlinx.coroutines.CancellationException
import java.io.File
import java.util.Locale
import java.util.UUID

data class CompletedClipboardImage(
    val transferId: String,
    val file: File,
    val mimeType: String,
    val sizeBytes: Long,
    val sha256Hex: String,
)

class ClipboardSyncCoordinator(
    private val loopGuard: ClipboardLoopGuard,
    private val sendControl: suspend (Envelope) -> Unit,
    private val enqueueOutgoingImage: (source: TransferSource, transferId: String) -> String,
    private val cancelTransfer: (transferId: String, reason: String) -> Unit,
    private val onApplyText: (text: String, sha256Hex: String) -> Boolean,
    private val onApplyImage: (file: File, mimeType: String, sha256Hex: String) -> Boolean,
    private val onCleanupFile: (File) -> Unit = { it.delete() },
    private val maxPending: Int = DEFAULT_MAX_PENDING,
) {
    init {
        require(maxPending > 0) { "maxPending must be > 0, got $maxPending" }
    }

    private val lock = Any()
    private val pendingMeta = LinkedHashMap<String, ClipboardSyncPayload>()
    private val completedImages = LinkedHashMap<String, CompletedClipboardImage>()

    suspend fun handleIncomingSync(payload: ClipboardSyncPayload) {
        when (payload.contentType) {
            "text" -> {
                val normalizedHash = payload.contentHash.lowercase(Locale.ROOT)
                val applied = onApplyText(payload.text, normalizedHash)
                if (applied) {
                    loopGuard.recordRemote(normalizedHash)
                }
            }

            "image" -> {
                val matched: CompletedClipboardImage?
                val evictedFiles = mutableListOf<File>()
                synchronized(lock) {
                    matched = completedImages.remove(payload.transferId)
                    if (matched == null) {
                        while (!pendingMeta.containsKey(payload.transferId) && pendingMeta.size >= maxPending) {
                            val it = pendingMeta.entries.iterator()
                            if (it.hasNext()) {
                                it.next()
                                it.remove()
                            }
                        }
                        pendingMeta[payload.transferId] = payload
                    }
                }
                for (file in evictedFiles) {
                    runCatching { onCleanupFile(file) }
                }
                if (matched != null) {
                    tryCorrelate(payload, matched)
                }
            }
        }
    }

    fun onIncomingImageCommitted(
        transferId: String,
        file: File,
        mimeType: String,
        sizeBytes: Long,
        sha256Hex: String,
    ) {
        val entry = CompletedClipboardImage(
            transferId = transferId,
            file = file,
            mimeType = mimeType,
            sizeBytes = sizeBytes,
            sha256Hex = sha256Hex.lowercase(Locale.ROOT),
        )
        val matchedMeta: ClipboardSyncPayload?
        val filesToCleanup = mutableListOf<File>()
        synchronized(lock) {
            matchedMeta = pendingMeta.remove(transferId)
            if (matchedMeta == null) {
                val previous = completedImages.remove(transferId)
                if (previous != null && previous.file != file) {
                    filesToCleanup.add(previous.file)
                }
                while (completedImages.size >= maxPending) {
                    val it = completedImages.entries.iterator()
                    if (it.hasNext()) {
                        filesToCleanup.add(it.next().value.file)
                        it.remove()
                    }
                }
                completedImages[transferId] = entry
            }
        }
        for (stale in filesToCleanup) {
            runCatching { onCleanupFile(stale) }
        }
        if (matchedMeta != null) {
            tryCorrelate(matchedMeta, entry)
        }
    }

    suspend fun sendText(text: String, force: Boolean = true): Boolean {
        val utf8 = text.toByteArray(Charsets.UTF_8)
        if (utf8.size > Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES) {
            return false
        }
        val hash = sha256Hex(utf8)
        if (!loopGuard.shouldSendLocal(hash, force = force)) {
            return false
        }
        val payload = ClipboardSyncPayload(
            contentType = "text",
            text = text,
            mimeType = "text/plain",
            sizeBytes = utf8.size.toLong(),
            contentHash = hash,
            transferId = "",
            source = "android",
        )
        return try {
            sendControl(payload.toEnvelope())
            loopGuard.recordSent(hash)
            true
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            false
        }
    }

    suspend fun sendImage(
        source: TransferSource,
        sha256Hex: String,
        force: Boolean = true,
    ): String? {
        if (source.sizeBytes !in 1L..Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES) {
            return null
        }
        if (source.mimeType !in Phase2Plan2Limits.IMAGE_MIME_TYPES) {
            return null
        }
        val normalizedHash = sha256Hex.lowercase(Locale.ROOT)
        if (!Phase2Plan2Limits.SHA256_REGEX.matches(normalizedHash)) {
            return null
        }
        if (!loopGuard.shouldSendLocal(normalizedHash, force = force)) {
            return null
        }
        val transferId = "tx-clip-${UUID.randomUUID().toString().replace("-", "").take(16)}"
        val enqueuedId = try {
            enqueueOutgoingImage(source, transferId)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            return null
        }
        val payload = ClipboardSyncPayload(
            contentType = "image",
            text = "",
            mimeType = source.mimeType,
            sizeBytes = source.sizeBytes,
            contentHash = normalizedHash,
            transferId = enqueuedId,
            source = "android",
        )
        try {
            sendControl(payload.toEnvelope())
        } catch (e: CancellationException) {
            runCatching { cancelTransfer(enqueuedId, "io_error") }
            throw e
        } catch (_: Exception) {
            runCatching { cancelTransfer(enqueuedId, "io_error") }
            return null
        }
        loopGuard.recordSent(normalizedHash)
        return enqueuedId
    }

    fun clearPending() {
        val filesToDelete: List<File>
        synchronized(lock) {
            pendingMeta.clear()
            filesToDelete = completedImages.values.map { it.file }
            completedImages.clear()
        }
        for (file in filesToDelete) {
            runCatching { onCleanupFile(file) }
        }
    }

    private fun tryCorrelate(
        meta: ClipboardSyncPayload,
        completed: CompletedClipboardImage,
    ) {
        val normalizedMetaHash = meta.contentHash.lowercase(Locale.ROOT)
        val valid = completed.sizeBytes in 1L..Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES &&
            completed.sizeBytes == meta.sizeBytes &&
            completed.mimeType == meta.mimeType &&
            completed.sha256Hex.equals(normalizedMetaHash, ignoreCase = true)
        if (!valid) {
            runCatching { onCleanupFile(completed.file) }
            return
        }
        try {
            val applied = onApplyImage(completed.file, meta.mimeType, normalizedMetaHash)
            if (applied) {
                loopGuard.recordRemote(normalizedMetaHash)
            }
        } finally {
            runCatching { onCleanupFile(completed.file) }
        }
    }

    companion object {
        const val DEFAULT_MAX_PENDING = 16
    }
}
