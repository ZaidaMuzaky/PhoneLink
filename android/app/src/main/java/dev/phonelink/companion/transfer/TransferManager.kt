package dev.phonelink.companion.transfer

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.provider.MediaStore
import dev.phonelink.companion.net.TransferSession
import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Phase2Plan1Limits
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.TransferAcceptPayload
import dev.phonelink.companion.protocol.TransferCancelPayload
import dev.phonelink.companion.protocol.TransferCompletePayload
import dev.phonelink.companion.protocol.TransferFrame
import dev.phonelink.companion.protocol.TransferFrameCodec
import dev.phonelink.companion.protocol.TransferOfferPayload
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonPrimitive
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

interface TransferTarget {
    val outputStream: OutputStream
    val savedName: String
    fun commit()
    fun abort()
}

interface TransferSource {
    val filename: String
    val mimeType: String
    val sizeBytes: Long
    val photoId: String
    fun openInputStream(): InputStream
}

interface TransferStorage {
    fun prepareTarget(offer: TransferOfferPayload): TransferTarget
}

fun interface TransferConnector {
    suspend fun connect(transferId: String): Result<TransferSession>
}

class AndroidMediaStoreStorage(
    private val context: Context,
) : TransferStorage {
    private val reservationLock = Any()
    private val reservedNames = HashSet<String>()

    override fun prepareTarget(offer: TransferOfferPayload): TransferTarget {
        val resolver = context.contentResolver
        val mimeType = offer.mimeType.ifBlank { DEFAULT_MIME_TYPE }

        val safeName: String
        val uri: Uri
        val initialResolvedName: String
        synchronized(reservationLock) {
            val existingNames = queryExistingDisplayNames()
            val candidatePool = HashSet<String>(existingNames.size + reservedNames.size).apply {
                addAll(existingNames)
                addAll(reservedNames)
            }
            safeName = TransferNaming.deduplicateName(candidatePool, offer.filename)

            val values = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, safeName)
                put(MediaStore.MediaColumns.MIME_TYPE, mimeType)
                put(MediaStore.MediaColumns.RELATIVE_PATH, RELATIVE_PATH)
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }

            uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IOException("MediaStore returned null URI for '$safeName'")

            reservedNames.add(safeName)
            initialResolvedName = queryDisplayName(uri) ?: safeName
            if (initialResolvedName != safeName) {
                reservedNames.add(initialResolvedName)
            }
        }

        val out = try {
            resolver.openOutputStream(uri)
                ?: throw IOException("Unable to open output stream for '$initialResolvedName'")
        } catch (e: Exception) {
            runCatching { resolver.delete(uri, null, null) }
            releaseNames(safeName, initialResolvedName)
            throw e
        }

        return object : TransferTarget {
            private val streamClosed = AtomicBoolean(false)
            private val finalized = AtomicBoolean(false)

            @Volatile
            private var currentSavedName: String = initialResolvedName

            override val outputStream: OutputStream = out
            override val savedName: String
                get() = currentSavedName

            override fun commit() {
                if (!finalized.compareAndSet(false, true)) {
                    return
                }
                try {
                    if (streamClosed.compareAndSet(false, true)) {
                        out.close()
                    }
                    val updateValues = ContentValues().apply {
                        put(MediaStore.MediaColumns.IS_PENDING, 0)
                    }
                    val updated = resolver.update(uri, updateValues, null, null)
                    if (updated <= 0) {
                        throw IOException("Failed to clear IS_PENDING for '$currentSavedName'")
                    }
                    currentSavedName = queryDisplayName(uri) ?: currentSavedName
                } catch (e: Exception) {
                    runCatching { resolver.delete(uri, null, null) }
                    throw e
                } finally {
                    releaseNames(safeName, initialResolvedName)
                }
            }

            override fun abort() {
                if (!finalized.compareAndSet(false, true)) {
                    return
                }
                try {
                    if (streamClosed.compareAndSet(false, true)) {
                        runCatching { out.close() }
                    }
                    runCatching { resolver.delete(uri, null, null) }
                } finally {
                    releaseNames(safeName, initialResolvedName)
                }
            }
        }
    }

    private fun releaseNames(safeName: String, initialResolvedName: String) {
        synchronized(reservationLock) {
            reservedNames.remove(safeName)
            if (initialResolvedName != safeName) {
                reservedNames.remove(initialResolvedName)
            }
        }
    }

    private fun queryDisplayName(uri: Uri): String? = runCatching {
        context.contentResolver.query(
            uri,
            arrayOf(MediaStore.MediaColumns.DISPLAY_NAME),
            null,
            null,
            null,
        )?.use { cursor ->
            val nameIndex = cursor.getColumnIndex(MediaStore.MediaColumns.DISPLAY_NAME)
            if (nameIndex >= 0 && cursor.moveToFirst()) {
                cursor.getString(nameIndex)?.takeIf { it.isNotEmpty() }
            } else {
                null
            }
        }
    }.getOrNull()

    private fun queryExistingDisplayNames(): Set<String> {
        val names = HashSet<String>()
        val projection = arrayOf(MediaStore.MediaColumns.DISPLAY_NAME)
        val selection = "${MediaStore.MediaColumns.RELATIVE_PATH} = ? OR ${MediaStore.MediaColumns.RELATIVE_PATH} = ?"
        val selectionArgs = arrayOf(RELATIVE_PATH, "$RELATIVE_PATH/")

        runCatching {
            context.contentResolver.query(
                MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                projection,
                selection,
                selectionArgs,
                null,
            )?.use { cursor ->
                val nameIndex = cursor.getColumnIndex(MediaStore.MediaColumns.DISPLAY_NAME)
                if (nameIndex >= 0) {
                    while (cursor.moveToNext()) {
                        val name = cursor.getString(nameIndex)
                        if (!name.isNullOrEmpty()) {
                            names.add(name)
                        }
                    }
                }
            }
        }
        return names
    }

    companion object {
        const val RELATIVE_PATH = "Download/PhoneLink"
        private const val DEFAULT_MIME_TYPE = "application/octet-stream"
    }
}

class TransferManager(
    private val connector: TransferConnector,
    private val storage: TransferStorage,
    private val sendControl: suspend (Envelope) -> Unit,
    private val onRecordUpdate: (TransferRecord) -> Unit = TransferBridge::update,
    private val maxConcurrent: Int = DEFAULT_MAX_CONCURRENT,
    private val chunkBytes: Int = TransferFrameCodec.DEFAULT_CHUNK_BYTES,
    private val scope: CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.IO),
) {
    init {
        require(maxConcurrent > 0) { "maxConcurrent must be > 0, got $maxConcurrent" }
        val maxPayload = TransferFrameCodec.MAX_TRANSFER_FRAME_BYTES - TransferFrameCodec.HEADER_OVERHEAD
        require(chunkBytes in 1..maxPayload) {
            "chunkBytes must be in 1..$maxPayload, got $chunkBytes"
        }
    }

    private class PendingOutgoing(
        val offer: TransferOfferPayload,
        val source: TransferSource,
        val acceptDeferred: CompletableDeferred<TransferAcceptPayload> = CompletableDeferred(),
        @Volatile
        var offerJob: Job? = null,
    )

    private class ActiveTransfer(
        val offer: TransferOfferPayload,
    ) {
        val cancelled = AtomicBoolean(false)
        val cancelReason = AtomicReference("user_cancelled")
        val sessionRef = AtomicReference<TransferSession?>(null)
        val targetCommitted = AtomicBoolean(false)
        val targetAborted = AtomicBoolean(false)
        val remoteCompleted = AtomicBoolean(false)
        @Volatile
        var job: Job? = null
    }

    private val purposeHandlers = ConcurrentHashMap<String, (TransferOfferPayload) -> TransferTarget?>()
    private val pendingOutgoing = ConcurrentHashMap<String, PendingOutgoing>()
    private val activeTransfers = ConcurrentHashMap<String, ActiveTransfer>()
    private val transferMeta = ConcurrentHashMap<String, TransferOfferPayload>()
    private val outgoingCompletions = ConcurrentHashMap<String, CompletableDeferred<Unit>>()
    private val concurrencySemaphore = Semaphore(maxConcurrent)
    private val outgoingSemaphore = Semaphore(maxConcurrent)

    fun registerPurposeHandler(
        purpose: String,
        handler: (TransferOfferPayload) -> TransferTarget?,
    ) {
        purposeHandlers[purpose] = handler
    }

    suspend fun handleControlMessage(envelope: Envelope) {
        when (envelope.type) {
            MessageTypes.TRANSFER_OFFER -> handleIncomingOffer(envelope)
            MessageTypes.TRANSFER_ACCEPT -> handleIncomingAccept(envelope)
            MessageTypes.TRANSFER_CANCEL -> handleIncomingCancel(envelope)
            MessageTypes.TRANSFER_COMPLETE -> handleIncomingComplete(envelope)
        }
    }

    fun enqueueOutgoing(
        source: TransferSource,
        purpose: String = "file",
        transferId: String? = null,
    ): String {
        require(source.filename.isNotBlank()) { "Transfer filename must be non-blank" }
        val maxBytes = Phase2Plan1Limits.MAX_BYTES_BY_PURPOSE[purpose]
            ?: throw IllegalArgumentException("Unsupported transfer purpose '$purpose'")
        require(source.sizeBytes in 0L..maxBytes) {
            "Transfer size ${source.sizeBytes} outside 0..$maxBytes for purpose '$purpose'"
        }

        val id = transferId ?: "tx-${UUID.randomUUID().toString().replace("-", "")}"
        require(TransferNaming.isValidTransferId(id)) { "Invalid transferId '$id'" }

        val offer = TransferOfferPayload(
            transferId = id,
            direction = DIRECTION_PHONE_TO_DESKTOP,
            purpose = purpose,
            filename = source.filename,
            mimeType = source.mimeType,
            sizeBytes = source.sizeBytes,
            photoId = source.photoId,
        )
        val pending = PendingOutgoing(offer = offer, source = source)
        if (activeTransfers.containsKey(id) || transferMeta.putIfAbsent(id, offer) != null) {
            throw IllegalArgumentException("Duplicate transferId '$id'")
        }
        if (pendingOutgoing.putIfAbsent(id, pending) != null) {
            transferMeta.remove(id, offer)
            throw IllegalArgumentException("Duplicate transferId '$id'")
        }
        if (activeTransfers.containsKey(id)) {
            pendingOutgoing.remove(id, pending)
            transferMeta.remove(id, offer)
            throw IllegalArgumentException("Duplicate transferId '$id'")
        }
        emitRecord(offer, bytesTransferred = 0L, state = TransferRecord.STATE_PENDING)

        pending.offerJob = scope.launch {
            runQueuedOutgoing(pending)
        }
        return id
    }

    private suspend fun runQueuedOutgoing(pending: PendingOutgoing) {
        val offer = pending.offer
        val id = offer.transferId
        outgoingSemaphore.withPermit {
            if (!pendingOutgoing.containsKey(id)) {
                return@withPermit
            }
            try {
                sendControl(offer.toEnvelope())
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                val removed = pendingOutgoing.remove(id, pending)
                if (removed) {
                    transferMeta.remove(id, offer)
                    emitRecord(
                        offer = offer,
                        bytesTransferred = 0L,
                        state = TransferRecord.STATE_FAILED,
                        error = e.message ?: "send_failed",
                    )
                }
                return@withPermit
            }

            val accept = try {
                withTimeoutOrNull(ACCEPT_TIMEOUT_MS) {
                    pending.acceptDeferred.await()
                }
            } catch (e: CancellationException) {
                throw e
            }

            if (!pendingOutgoing.remove(id, pending)) {
                return@withPermit
            }

            if (accept == null) {
                transferMeta.remove(id, offer)
                emitRecord(
                    offer = offer,
                    bytesTransferred = 0L,
                    state = TransferRecord.STATE_FAILED,
                    error = "timeout",
                )
                withContext(NonCancellable) {
                    runCatching {
                        sendControl(TransferCancelPayload(id, "timeout").toEnvelope())
                    }
                }
                return@withPermit
            }

            if (!accept.accepted) {
                transferMeta.remove(id, offer)
                emitRecord(
                    offer = offer,
                    bytesTransferred = 0L,
                    state = TransferRecord.STATE_FAILED,
                    error = accept.reason,
                )
                return@withPermit
            }

            val completionDeferred = CompletableDeferred<Unit>()
            outgoingCompletions[id] = completionDeferred
            val active = ActiveTransfer(offer)
            active.job = currentCoroutineContext()[Job]
            activeTransfers[id] = active

            val eofSent = runOutgoingTransfer(offer, pending.source, active)
            if (eofSent) {
                try {
                    withTimeoutOrNull(COMPLETE_WAIT_TIMEOUT_MS) {
                        completionDeferred.await()
                    }
                } finally {
                    outgoingCompletions.remove(id, completionDeferred)
                }
            } else {
                outgoingCompletions.remove(id, completionDeferred)
            }
        }
    }

    fun cancelTransfer(transferId: String, reason: String = "user_cancelled") {
        cancelInternal(transferId, reason, notifyPeer = true)
    }

    fun cancelAll(reason: String = "disconnected") {
        val safeReason = if (reason in Phase2Plan1Limits.CANCEL_REASONS) reason else "user_cancelled"
        val notifyPeer = reason != "disconnected"
        val ids = HashSet<String>()
        ids.addAll(pendingOutgoing.keys)
        ids.addAll(activeTransfers.keys)
        for (id in ids) {
            cancelInternal(id, safeReason, notifyPeer = notifyPeer)
        }
        // Drain orphaned transferMeta entries (e.g. outgoing transfers that already sent FLAG_EOF
        // and are still awaiting peer transfer_complete).
        for (id in transferMeta.keys.toList()) {
            if (!pendingOutgoing.containsKey(id) && !activeTransfers.containsKey(id)) {
                outgoingCompletions.remove(id)?.complete(Unit)
                val meta = transferMeta.remove(id) ?: continue
                emitRecord(
                    offer = meta,
                    bytesTransferred = meta.sizeBytes,
                    state = TransferRecord.STATE_CANCELLED,
                    error = safeReason,
                )
            }
        }
    }

    private fun cancelInternal(transferId: String, reason: String, notifyPeer: Boolean) {
        val safeReason = if (reason in Phase2Plan1Limits.CANCEL_REASONS) reason else "user_cancelled"
        val pending = pendingOutgoing.remove(transferId)
        val active = activeTransfers[transferId]
        outgoingCompletions.remove(transferId)?.complete(Unit)

        if (pending != null) {
            pending.acceptDeferred.cancel()
            pending.offerJob?.cancel()
            transferMeta.remove(transferId)
            emitRecord(
                offer = pending.offer,
                bytesTransferred = 0L,
                state = TransferRecord.STATE_CANCELLED,
                error = safeReason,
            )
        }

        if (active != null) {
            active.cancelReason.set(safeReason)
            active.cancelled.set(true)
            val session = active.sessionRef.get()
            if (session != null) {
                runCatching { session.close() }
            } else {
                active.job?.cancel()
            }
        }

        if (notifyPeer && (pending != null || active != null)) {
            scope.launch {
                runCatching {
                    sendControl(TransferCancelPayload(transferId, safeReason).toEnvelope())
                }
            }
        }
    }

    private suspend fun handleIncomingOffer(envelope: Envelope) {
        val offer = try {
            TransferOfferPayload.fromJsonObject(envelope.payload)
        } catch (_: ProtocolException) {
            val rawId = (envelope.payload["transfer_id"] as? JsonPrimitive)
                ?.takeIf { it.isString }?.content
            val rawPurpose = (envelope.payload["purpose"] as? JsonPrimitive)
                ?.takeIf { it.isString }?.content
            val rawSize = (envelope.payload["size_bytes"] as? JsonPrimitive)
                ?.takeIf { !it.isString }?.content?.toLongOrNull()
            if (rawId != null && TransferNaming.isValidTransferId(rawId)) {
                val maxForPurpose = rawPurpose?.let { Phase2Plan1Limits.MAX_BYTES_BY_PURPOSE[it] }
                val reason = if (maxForPurpose != null && rawSize != null && rawSize > maxForPurpose) {
                    "too_large"
                } else {
                    "unsupported"
                }
                sendControl(TransferAcceptPayload(rawId, accepted = false, reason = reason).toEnvelope())
            }
            return
        }

        if (offer.direction != DIRECTION_DESKTOP_TO_PHONE) {
            sendControl(TransferAcceptPayload(offer.transferId, accepted = false, reason = "unsupported").toEnvelope())
            return
        }

        val active = ActiveTransfer(offer)
        if (activeTransfers.putIfAbsent(offer.transferId, active) != null) {
            sendControl(TransferAcceptPayload(offer.transferId, accepted = false, reason = "busy").toEnvelope())
            return
        }

        val target = try {
            purposeHandlers[offer.purpose]?.invoke(offer) ?: storage.prepareTarget(offer)
        } catch (e: Exception) {
            activeTransfers.remove(offer.transferId, active)
            emitRecord(
                offer = offer,
                bytesTransferred = 0L,
                state = TransferRecord.STATE_FAILED,
                error = e.message ?: "storage_error",
            )
            sendControl(TransferAcceptPayload(offer.transferId, accepted = false, reason = "storage_error").toEnvelope())
            return
        }

        transferMeta[offer.transferId] = offer
        emitRecord(offer = offer, bytesTransferred = 0L, state = TransferRecord.STATE_PENDING)
        try {
            sendControl(TransferAcceptPayload(offer.transferId, accepted = true, reason = "ok").toEnvelope())
        } catch (e: CancellationException) {
            runCatching { target.abort() }
            activeTransfers.remove(offer.transferId, active)
            transferMeta.remove(offer.transferId)
            throw e
        } catch (e: Exception) {
            runCatching { target.abort() }
            activeTransfers.remove(offer.transferId, active)
            transferMeta.remove(offer.transferId)
            emitRecord(
                offer = offer,
                bytesTransferred = 0L,
                state = TransferRecord.STATE_FAILED,
                error = e.message ?: "accept_send_failed",
            )
            return
        }

        active.job = scope.launch {
            runIncomingTransfer(offer, target, active)
        }
    }

    private suspend fun runIncomingTransfer(
        offer: TransferOfferPayload,
        target: TransferTarget,
        active: ActiveTransfer,
    ) {
        val digest = MessageDigest.getInstance("SHA-256")
        var expectedOffset = 0L
        var lastReportedBytes = -1L

        fun abortOnce() {
            if (!active.targetCommitted.get() && active.targetAborted.compareAndSet(false, true)) {
                runCatching { target.abort() }
            }
        }

        var session: TransferSession? = null
        try {
            concurrencySemaphore.withPermit {
                if (active.cancelled.get()) {
                    abortOnce()
                    val reason = active.cancelReason.get()
                    finishIncoming(offer, TransferRecord.STATE_CANCELLED, expectedOffset, "", "", reason)
                    return@withPermit
                }

                val connected = connector.connect(offer.transferId).getOrElse { err ->
                    throw IOException("Transfer connect failed: ${err.message ?: err::class.java.simpleName}", err)
                }
                session = connected
                active.sessionRef.set(connected)

                if (active.cancelled.get()) {
                    abortOnce()
                    val reason = active.cancelReason.get()
                    finishIncoming(offer, TransferRecord.STATE_CANCELLED, expectedOffset, "", "", reason)
                    return@withPermit
                }

                emitRecord(offer = offer, bytesTransferred = 0L, state = TransferRecord.STATE_ACTIVE)
                lastReportedBytes = 0L

                while (true) {
                    if (active.cancelled.get()) {
                        abortOnce()
                        val reason = active.cancelReason.get()
                        finishIncoming(offer, TransferRecord.STATE_CANCELLED, expectedOffset, "", "", reason)
                        return@withPermit
                    }

                    val frame = connected.readFrame()
                    if (active.cancelled.get()) {
                        abortOnce()
                        val reason = active.cancelReason.get()
                        finishIncoming(offer, TransferRecord.STATE_CANCELLED, expectedOffset, "", "", reason)
                        return@withPermit
                    }

                    when (frame.flags) {
                        TransferFrameCodec.FLAG_DATA -> {
                            if (frame.offset != expectedOffset) {
                                throw ProtocolException(
                                    "Transfer offset mismatch: expected $expectedOffset, got ${frame.offset}",
                                )
                            }
                            if (expectedOffset + frame.data.size.toLong() > offer.sizeBytes) {
                                throw ProtocolException(
                                    "Received bytes exceed offered size ${offer.sizeBytes}",
                                )
                            }
                            target.outputStream.write(frame.data)
                            digest.update(frame.data)
                            expectedOffset += frame.data.size.toLong()

                            if (expectedOffset - lastReportedBytes >= PROGRESS_INTERVAL_BYTES ||
                                expectedOffset == offer.sizeBytes
                            ) {
                                lastReportedBytes = expectedOffset
                                emitRecord(
                                    offer = offer,
                                    bytesTransferred = expectedOffset,
                                    state = TransferRecord.STATE_ACTIVE,
                                )
                            }
                        }

                        TransferFrameCodec.FLAG_EOF -> {
                            if (frame.offset != expectedOffset) {
                                throw ProtocolException(
                                    "Transfer EOF offset mismatch: expected $expectedOffset, got ${frame.offset}",
                                )
                            }
                            if (expectedOffset != offer.sizeBytes) {
                                throw ProtocolException(
                                    "Transfer EOF size mismatch: expected ${offer.sizeBytes}, got $expectedOffset",
                                )
                            }
                            val actualDigest = digest.digest()
                            if (!MessageDigest.isEqual(actualDigest, frame.data)) {
                                abortOnce()
                                finishIncoming(
                                    offer = offer,
                                    status = TransferRecord.STATE_FAILED,
                                    bytesTransferred = expectedOffset,
                                    sha256Hex = "",
                                    savedName = "",
                                    error = "checksum_mismatch",
                                )
                                return@withPermit
                            }

                            target.outputStream.flush()
                            target.commit()
                            active.targetCommitted.set(true)
                            finishIncoming(
                                offer = offer,
                                status = TransferRecord.STATE_COMPLETED,
                                bytesTransferred = expectedOffset,
                                sha256Hex = actualDigest.toHexLower(),
                                savedName = target.savedName,
                                error = "",
                            )
                            return@withPermit
                        }

                        TransferFrameCodec.FLAG_ABORT -> {
                            abortOnce()
                            finishIncoming(
                                offer = offer,
                                status = TransferRecord.STATE_CANCELLED,
                                bytesTransferred = expectedOffset,
                                sha256Hex = "",
                                savedName = "",
                                error = "peer_aborted",
                            )
                            return@withPermit
                        }

                        else -> throw ProtocolException("Unexpected transfer frame flags: ${frame.flags}")
                    }
                }
            }
        } catch (e: CancellationException) {
            abortOnce()
            if (active.cancelled.get()) {
                val reason = active.cancelReason.get()
                finishIncoming(offer, TransferRecord.STATE_CANCELLED, expectedOffset, "", "", reason)
            } else {
                emitRecord(
                    offer = offer,
                    bytesTransferred = expectedOffset,
                    state = TransferRecord.STATE_CANCELLED,
                    error = "cancelled",
                )
            }
            throw e
        } catch (e: Exception) {
            abortOnce()
            if (active.cancelled.get()) {
                val reason = active.cancelReason.get()
                finishIncoming(offer, TransferRecord.STATE_CANCELLED, expectedOffset, "", "", reason)
            } else {
                val errorMsg = e.message ?: e::class.java.simpleName
                finishIncoming(offer, TransferRecord.STATE_FAILED, expectedOffset, "", "", errorMsg)
            }
        } finally {
            runCatching { session?.close() }
            active.sessionRef.set(null)
            activeTransfers.remove(offer.transferId, active)
            transferMeta.remove(offer.transferId)
        }
    }

    private suspend fun finishIncoming(
        offer: TransferOfferPayload,
        status: String,
        bytesTransferred: Long,
        sha256Hex: String,
        savedName: String,
        error: String,
    ) {
        emitRecord(
            offer = offer,
            bytesTransferred = bytesTransferred,
            state = status,
            savedName = savedName,
            error = error,
        )
        withContext(NonCancellable) {
            runCatching {
                sendControl(
                    TransferCompletePayload(
                        transferId = offer.transferId,
                        status = status,
                        bytesTransferred = bytesTransferred,
                        sha256 = sha256Hex,
                        savedName = savedName,
                        error = error,
                    ).toEnvelope(),
                )
            }
        }
    }

    private fun handleIncomingAccept(envelope: Envelope) {
        val accept = try {
            TransferAcceptPayload.fromJsonObject(envelope.payload)
        } catch (_: ProtocolException) {
            return
        }

        val pending = pendingOutgoing[accept.transferId] ?: return
        pending.acceptDeferred.complete(accept)
    }

    private suspend fun runOutgoingTransfer(
        offer: TransferOfferPayload,
        source: TransferSource,
        active: ActiveTransfer,
    ): Boolean {
        var offset = 0L
        var lastReportedBytes = -1L
        var session: TransferSession? = null
        var eofSent = false

        try {
            if (active.cancelled.get()) {
                emitRecord(
                    offer = offer,
                    bytesTransferred = 0L,
                    state = TransferRecord.STATE_CANCELLED,
                    error = active.cancelReason.get(),
                )
                return false
            }

            val connected = connector.connect(offer.transferId).getOrElse { err ->
                throw IOException("Transfer connect failed: ${err.message ?: err::class.java.simpleName}", err)
            }
            session = connected
            active.sessionRef.set(connected)

            if (active.cancelled.get()) {
                runCatching {
                    connected.sendFrame(TransferFrame(TransferFrameCodec.FLAG_ABORT, 0L, ByteArray(0)))
                }
                emitRecord(
                    offer = offer,
                    bytesTransferred = 0L,
                    state = TransferRecord.STATE_CANCELLED,
                    error = active.cancelReason.get(),
                )
                return false
            }

            emitRecord(offer = offer, bytesTransferred = 0L, state = TransferRecord.STATE_ACTIVE)
            lastReportedBytes = 0L

            val digest = MessageDigest.getInstance("SHA-256")
            val buffer = ByteArray(chunkBytes)

            source.openInputStream().use { input ->
                while (true) {
                    if (active.cancelled.get()) {
                        runCatching {
                            connected.sendFrame(
                                TransferFrame(TransferFrameCodec.FLAG_ABORT, offset, ByteArray(0)),
                            )
                        }
                        emitRecord(
                            offer = offer,
                            bytesTransferred = offset,
                            state = TransferRecord.STATE_CANCELLED,
                            error = active.cancelReason.get(),
                        )
                        return false
                    }

                    val read = input.read(buffer)
                    if (read < 0) break
                    if (read == 0) continue

                    if (offset + read.toLong() > offer.sizeBytes) {
                        throw IOException("Source produced more bytes than declared size ${offer.sizeBytes}")
                    }

                    val chunk = if (read == buffer.size) buffer.copyOf() else buffer.copyOf(read)
                    digest.update(chunk)
                    connected.sendFrame(
                        TransferFrame(TransferFrameCodec.FLAG_DATA, offset, chunk),
                    )
                    offset += read.toLong()

                    if (offset - lastReportedBytes >= PROGRESS_INTERVAL_BYTES ||
                        offset == offer.sizeBytes
                    ) {
                        lastReportedBytes = offset
                        emitRecord(
                            offer = offer,
                            bytesTransferred = offset,
                            state = TransferRecord.STATE_ACTIVE,
                        )
                    }
                }
            }

            if (offset != offer.sizeBytes) {
                throw IOException("Source ended early: expected ${offer.sizeBytes} bytes, got $offset")
            }

            connected.sendFrame(
                TransferFrame(TransferFrameCodec.FLAG_EOF, offset, digest.digest()),
            )
            eofSent = true
            return true
        } catch (e: CancellationException) {
            if (!active.cancelled.get() && !active.remoteCompleted.get()) {
                emitRecord(
                    offer = offer,
                    bytesTransferred = offset,
                    state = TransferRecord.STATE_CANCELLED,
                    error = "cancelled",
                )
            }
            throw e
        } catch (e: Exception) {
            if (active.remoteCompleted.get()) {
                // Peer already reported terminal status via transfer_complete.
            } else if (active.cancelled.get()) {
                emitRecord(
                    offer = offer,
                    bytesTransferred = offset,
                    state = TransferRecord.STATE_CANCELLED,
                    error = active.cancelReason.get(),
                )
            } else {
                val err = e.message ?: e::class.java.simpleName
                runCatching {
                    session?.sendFrame(TransferFrame(TransferFrameCodec.FLAG_ABORT, offset, ByteArray(0)))
                }
                emitRecord(
                    offer = offer,
                    bytesTransferred = offset,
                    state = TransferRecord.STATE_FAILED,
                    error = err,
                )
                withContext(NonCancellable) {
                    runCatching {
                        sendControl(
                            TransferCompletePayload(
                                transferId = offer.transferId,
                                status = TransferRecord.STATE_FAILED,
                                bytesTransferred = offset,
                                sha256 = "",
                                savedName = "",
                                error = err,
                            ).toEnvelope(),
                        )
                    }
                }
            }
            return false
        } finally {
            runCatching { session?.close() }
            active.sessionRef.set(null)
            activeTransfers.remove(offer.transferId, active)
            if (!eofSent) {
                transferMeta.remove(offer.transferId)
            }
        }
    }

    private fun handleIncomingCancel(envelope: Envelope) {
        val cancel = try {
            TransferCancelPayload.fromJsonObject(envelope.payload)
        } catch (_: ProtocolException) {
            return
        }
        cancelInternal(cancel.transferId, cancel.reason, notifyPeer = false)
    }

    private fun handleIncomingComplete(envelope: Envelope) {
        val complete = try {
            TransferCompletePayload.fromJsonObject(envelope.payload)
        } catch (_: ProtocolException) {
            return
        }
        outgoingCompletions.remove(complete.transferId)?.complete(Unit)
        val meta = transferMeta.remove(complete.transferId)
            ?: activeTransfers[complete.transferId]?.offer
            ?: pendingOutgoing[complete.transferId]?.offer
            ?: return

        if (complete.status != TransferRecord.STATE_COMPLETED) {
            activeTransfers[complete.transferId]?.let { active ->
                active.remoteCompleted.set(true)
                runCatching { active.sessionRef.get()?.close() }
            }
        }

        onRecordUpdate(
            TransferRecord(
                transferId = complete.transferId,
                direction = meta.direction,
                purpose = meta.purpose,
                filename = meta.filename,
                mimeType = meta.mimeType,
                sizeBytes = meta.sizeBytes,
                bytesTransferred = complete.bytesTransferred,
                state = complete.status,
                savedName = complete.savedName,
                error = complete.error,
            ),
        )
    }

    private fun emitRecord(
        offer: TransferOfferPayload,
        bytesTransferred: Long,
        state: String,
        savedName: String = "",
        error: String = "",
    ) {
        onRecordUpdate(
            TransferRecord(
                transferId = offer.transferId,
                direction = offer.direction,
                purpose = offer.purpose,
                filename = offer.filename,
                mimeType = offer.mimeType,
                sizeBytes = offer.sizeBytes,
                bytesTransferred = bytesTransferred,
                state = state,
                savedName = savedName,
                error = error,
            ),
        )
    }

    private fun ByteArray.toHexLower(): String = buildString(size * 2) {
        for (b in this@toHexLower) {
            val v = b.toInt() and 0xFF
            append(HEX_CHARS[v ushr 4])
            append(HEX_CHARS[v and 0x0F])
        }
    }

    companion object {
        const val DEFAULT_MAX_CONCURRENT = 4
        private const val DIRECTION_PHONE_TO_DESKTOP = "phone_to_desktop"
        private const val DIRECTION_DESKTOP_TO_PHONE = "desktop_to_phone"
        private const val PROGRESS_INTERVAL_BYTES = 262_144L
        private const val ACCEPT_TIMEOUT_MS = 30_000L
        private const val COMPLETE_WAIT_TIMEOUT_MS = 15_000L
        private val HEX_CHARS = "0123456789abcdef".toCharArray()
    }
}
