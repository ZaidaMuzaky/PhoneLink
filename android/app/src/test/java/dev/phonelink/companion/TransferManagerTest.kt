package dev.phonelink.companion

import dev.phonelink.companion.net.TransferSession
import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.TransferAcceptPayload
import dev.phonelink.companion.protocol.TransferCancelPayload
import dev.phonelink.companion.protocol.TransferCompletePayload
import dev.phonelink.companion.protocol.TransferFrame
import dev.phonelink.companion.protocol.TransferFrameCodec
import dev.phonelink.companion.protocol.TransferOfferPayload
import dev.phonelink.companion.transfer.TransferBridge
import dev.phonelink.companion.transfer.TransferConnector
import dev.phonelink.companion.transfer.TransferManager
import dev.phonelink.companion.transfer.TransferRecord
import dev.phonelink.companion.transfer.TransferSource
import dev.phonelink.companion.transfer.TransferStorage
import dev.phonelink.companion.transfer.TransferTarget
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.io.PipedInputStream
import java.io.PipedOutputStream
import java.security.MessageDigest
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

class TransferManagerTest {

    private fun sha256Bytes(data: ByteArray): ByteArray =
        MessageDigest.getInstance("SHA-256").digest(data)

    private fun sha256Hex(data: ByteArray): String =
        sha256Bytes(data).joinToString("") { "%02x".format(it) }

    private class PipePairSession(
        pipeBufferBytes: Int = 256 * 1024,
        private val onClose: () -> Unit = {},
    ) {
        private val peerToClientIn = PipedInputStream(pipeBufferBytes)
        private val peerToClientOut = PipedOutputStream(peerToClientIn)
        private val clientToPeerIn = PipedInputStream(pipeBufferBytes)
        private val clientToPeerOut = PipedOutputStream(clientToPeerIn)
        private val closed = AtomicBoolean(false)

        val clientSession: TransferSession = object : TransferSession {
            override fun sendFrame(frame: TransferFrame) {
                val encoded = TransferFrameCodec.encode(frame)
                clientToPeerOut.write(encoded)
                clientToPeerOut.flush()
            }

            override fun readFrame(): TransferFrame =
                TransferFrameCodec.read(peerToClientIn)

            override fun close() {
                if (closed.compareAndSet(false, true)) {
                    runCatching { peerToClientOut.close() }
                    runCatching { peerToClientIn.close() }
                    runCatching { clientToPeerOut.close() }
                    onClose()
                }
            }
        }

        fun peerSend(frame: TransferFrame) {
            val encoded = TransferFrameCodec.encode(frame)
            peerToClientOut.write(encoded)
            peerToClientOut.flush()
        }

        fun peerRead(): TransferFrame = TransferFrameCodec.read(clientToPeerIn)

        fun peerClose() {
            runCatching { peerToClientOut.close() }
            runCatching { clientToPeerIn.close() }
        }
    }

    private class FakeTransferTarget(override val savedName: String) : TransferTarget {
        val buffer = ByteArrayOutputStream()
        override val outputStream: OutputStream = buffer
        val commitCount = AtomicInteger(0)
        val abortCount = AtomicInteger(0)

        override fun commit() {
            commitCount.incrementAndGet()
        }

        override fun abort() {
            abortCount.incrementAndGet()
        }
    }

    private class FakeTransferStorage(
        private val nameMapper: (TransferOfferPayload) -> String = { it.filename },
    ) : TransferStorage {
        val targets = mutableMapOf<String, FakeTransferTarget>()

        override fun prepareTarget(offer: TransferOfferPayload): TransferTarget {
            val target = FakeTransferTarget(nameMapper(offer))
            targets[offer.transferId] = target
            return target
        }
    }

    private class ByteTransferSource(
        override val filename: String,
        override val mimeType: String,
        private val bytes: ByteArray,
        override val photoId: String = "",
    ) : TransferSource {
        override val sizeBytes: Long = bytes.size.toLong()
        override fun openInputStream(): InputStream = ByteArrayInputStream(bytes)
    }

    @Test
    fun incomingFileVerifiedAndCommitted() = runBlocking {
        val payload = ByteArray(150_000) { (it % 251).toByte() }
        val offer = TransferOfferPayload(
            transferId = "tx-in-ok-1",
            direction = "desktop_to_phone",
            purpose = "file",
            filename = "旅行写真.bin",
            mimeType = "application/octet-stream",
            sizeBytes = payload.size.toLong(),
        )
        val pipe = PipePairSession()
        val storage = FakeTransferStorage { "旅行写真.bin" }
        val sent = CopyOnWriteArrayList<Envelope>()
        val records = CopyOnWriteArrayList<TransferRecord>()
        val completed = CompletableDeferred<TransferCompletePayload>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.success(pipe.clientSession) },
                storage = storage,
                sendControl = { env ->
                    sent.add(env)
                    if (env.type == MessageTypes.TRANSFER_COMPLETE) {
                        completed.complete(TransferCompletePayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = { records.add(it) },
                scope = scope,
            )

            manager.handleControlMessage(offer.toEnvelope())

            val acceptEnv = sent.first { it.type == MessageTypes.TRANSFER_ACCEPT }
            val accept = TransferAcceptPayload.fromJsonObject(acceptEnv.payload)
            assertTrue(accept.accepted)
            assertEquals("ok", accept.reason)

            // Stream 3 DATA chunks + EOF
            val chunkSize = 60_000
            var offset = 0
            while (offset < payload.size) {
                val end = minOf(offset + chunkSize, payload.size)
                pipe.peerSend(
                    TransferFrame(
                        TransferFrameCodec.FLAG_DATA,
                        offset.toLong(),
                        payload.copyOfRange(offset, end),
                    ),
                )
                offset = end
            }
            pipe.peerSend(
                TransferFrame(
                    TransferFrameCodec.FLAG_EOF,
                    payload.size.toLong(),
                    sha256Bytes(payload),
                ),
            )

            val done = withTimeout(5_000) { completed.await() }
            assertEquals("tx-in-ok-1", done.transferId)
            assertEquals("completed", done.status)
            assertEquals(payload.size.toLong(), done.bytesTransferred)
            assertEquals(sha256Hex(payload), done.sha256)
            assertEquals("旅行写真.bin", done.savedName)
            assertEquals("", done.error)

            val target = storage.targets.getValue("tx-in-ok-1")
            assertEquals(1, target.commitCount.get())
            assertEquals(0, target.abortCount.get())
            assertArrayEquals(payload, target.buffer.toByteArray())
            assertEquals(TransferRecord.STATE_COMPLETED, records.last().state)
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun incomingZeroByteFileCommitted() = runBlocking {
        val empty = ByteArray(0)
        val offer = TransferOfferPayload(
            transferId = "tx-in-zero",
            direction = "desktop_to_phone",
            purpose = "file",
            filename = "empty.txt",
            mimeType = "text/plain",
            sizeBytes = 0L,
        )
        val pipe = PipePairSession()
        val storage = FakeTransferStorage()
        val sent = CopyOnWriteArrayList<Envelope>()
        val completed = CompletableDeferred<TransferCompletePayload>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.success(pipe.clientSession) },
                storage = storage,
                sendControl = { env ->
                    sent.add(env)
                    if (env.type == MessageTypes.TRANSFER_COMPLETE) {
                        completed.complete(TransferCompletePayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = {},
                scope = scope,
            )

            manager.handleControlMessage(offer.toEnvelope())
            pipe.peerSend(
                TransferFrame(
                    TransferFrameCodec.FLAG_EOF,
                    0L,
                    sha256Bytes(empty),
                ),
            )

            val done = withTimeout(5_000) { completed.await() }
            assertEquals("completed", done.status)
            assertEquals(0L, done.bytesTransferred)
            assertEquals(sha256Hex(empty), done.sha256)

            val target = storage.targets.getValue("tx-in-zero")
            assertEquals(1, target.commitCount.get())
            assertEquals(0, target.abortCount.get())
            assertEquals(0, target.buffer.size())
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun incomingChecksumMismatchAbortsWithoutCommit() = runBlocking {
        val payload = "hello world".toByteArray(Charsets.UTF_8)
        val offer = TransferOfferPayload(
            transferId = "tx-in-bad-sha",
            direction = "desktop_to_phone",
            purpose = "file",
            filename = "bad.txt",
            mimeType = "text/plain",
            sizeBytes = payload.size.toLong(),
        )
        val pipe = PipePairSession()
        val storage = FakeTransferStorage()
        val completed = CompletableDeferred<TransferCompletePayload>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.success(pipe.clientSession) },
                storage = storage,
                sendControl = { env ->
                    if (env.type == MessageTypes.TRANSFER_COMPLETE) {
                        completed.complete(TransferCompletePayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = {},
                scope = scope,
            )

            manager.handleControlMessage(offer.toEnvelope())
            pipe.peerSend(TransferFrame(TransferFrameCodec.FLAG_DATA, 0L, payload))
            val wrongDigest = sha256Bytes(payload).copyOf().also { it[0] = (it[0].toInt() xor 0xFF).toByte() }
            pipe.peerSend(TransferFrame(TransferFrameCodec.FLAG_EOF, payload.size.toLong(), wrongDigest))

            val done = withTimeout(5_000) { completed.await() }
            assertEquals("failed", done.status)
            assertEquals("", done.sha256)
            assertEquals("", done.savedName)

            val target = storage.targets.getValue("tx-in-bad-sha")
            assertEquals(0, target.commitCount.get())
            assertEquals(1, target.abortCount.get())
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun incomingAbortFrameCleansUp() = runBlocking {
        val payload = ByteArray(1024) { 0x42 }
        val offer = TransferOfferPayload(
            transferId = "tx-in-abort",
            direction = "desktop_to_phone",
            purpose = "file",
            filename = "aborted.bin",
            mimeType = "application/octet-stream",
            sizeBytes = 2048L,
        )
        val pipe = PipePairSession()
        val storage = FakeTransferStorage()
        val completed = CompletableDeferred<TransferCompletePayload>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.success(pipe.clientSession) },
                storage = storage,
                sendControl = { env ->
                    if (env.type == MessageTypes.TRANSFER_COMPLETE) {
                        completed.complete(TransferCompletePayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = {},
                scope = scope,
            )

            manager.handleControlMessage(offer.toEnvelope())
            pipe.peerSend(TransferFrame(TransferFrameCodec.FLAG_DATA, 0L, payload))
            pipe.peerSend(TransferFrame(TransferFrameCodec.FLAG_ABORT, payload.size.toLong(), ByteArray(0)))

            val done = withTimeout(5_000) { completed.await() }
            assertEquals("cancelled", done.status)

            val target = storage.targets.getValue("tx-in-abort")
            assertEquals(0, target.commitCount.get())
            assertEquals(1, target.abortCount.get())
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun outgoingStreamsChunksAndCompletes() = runBlocking {
        val payload = ByteArray(130_000) { ((it * 7) % 256).toByte() }
        val chunkBytes = 32_768
        val pipe = PipePairSession(pipeBufferBytes = 256 * 1024)
        val storage = FakeTransferStorage()
        val offerReceived = CompletableDeferred<TransferOfferPayload>()
        val records = CopyOnWriteArrayList<TransferRecord>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.success(pipe.clientSession) },
                storage = storage,
                sendControl = { env ->
                    if (env.type == MessageTypes.TRANSFER_OFFER) {
                        offerReceived.complete(TransferOfferPayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = { records.add(it) },
                chunkBytes = chunkBytes,
                scope = scope,
            )

            val txId = manager.enqueueOutgoing(
                source = ByteTransferSource("clip.bin", "application/octet-stream", payload),
                purpose = "file",
                transferId = "tx-out-1",
            )
            assertEquals("tx-out-1", txId)

            val offer = withTimeout(5_000) { offerReceived.await() }
            assertEquals("phone_to_desktop", offer.direction)
            assertEquals("file", offer.purpose)
            assertEquals(payload.size.toLong(), offer.sizeBytes)

            manager.handleControlMessage(
                TransferAcceptPayload(txId, accepted = true, reason = "ok").toEnvelope(),
            )

            val received = ByteArrayOutputStream()
            var expectedOffset = 0L
            var sawEof = false
            withTimeout(5_000) {
                while (!sawEof) {
                    val frame = pipe.peerRead()
                    assertEquals(expectedOffset, frame.offset)
                    when (frame.flags) {
                        TransferFrameCodec.FLAG_DATA -> {
                            assertTrue(frame.data.size in 1..chunkBytes)
                            received.write(frame.data)
                            expectedOffset += frame.data.size
                        }
                        TransferFrameCodec.FLAG_EOF -> {
                            assertArrayEquals(sha256Bytes(payload), frame.data)
                            sawEof = true
                        }
                        else -> throw AssertionError("Unexpected flags: ${frame.flags}")
                    }
                }
            }
            assertArrayEquals(payload, received.toByteArray())

            // Peer reports completion
            manager.handleControlMessage(
                TransferCompletePayload(
                    transferId = txId,
                    status = "completed",
                    bytesTransferred = payload.size.toLong(),
                    sha256 = sha256Hex(payload),
                    savedName = "clip.bin",
                    error = "",
                ).toEnvelope(),
            )
            assertEquals(TransferRecord.STATE_COMPLETED, records.last().state)
            assertEquals("clip.bin", records.last().savedName)
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun concurrencyLimitEnforcedForTenFiles() = runBlocking {
        val total = 10
        val maxAllowed = 4
        val activeCount = AtomicInteger(0)
        val peakCount = AtomicInteger(0)
        val finishedCount = AtomicInteger(0)
        val allFinished = CompletableDeferred<Unit>()
        val offers = CopyOnWriteArrayList<TransferOfferPayload>()
        val allOffered = CompletableDeferred<Unit>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            lateinit var manager: TransferManager
            manager = TransferManager(
                connector = TransferConnector { transferId ->
                    val nowActive = activeCount.incrementAndGet()
                    peakCount.updateAndGet { prev -> maxOf(prev, nowActive) }
                    val session = object : TransferSession {
                        override fun sendFrame(frame: TransferFrame) {
                            Thread.sleep(30)
                            if (frame.flags == TransferFrameCodec.FLAG_EOF) {
                                scope.launch {
                                    manager.handleControlMessage(
                                        TransferCompletePayload(
                                            transferId = transferId,
                                            status = "completed",
                                            bytesTransferred = frame.offset,
                                            sha256 = frame.data.joinToString("") { "%02x".format(it) },
                                            savedName = "$transferId.bin",
                                            error = "",
                                        ).toEnvelope(),
                                    )
                                }
                            }
                        }

                        override fun readFrame(): TransferFrame {
                            throw IOException("Unused")
                        }

                        override fun close() {
                            activeCount.decrementAndGet()
                            if (finishedCount.incrementAndGet() == total) {
                                allFinished.complete(Unit)
                            }
                        }
                    }
                    Result.success(session)
                },
                storage = FakeTransferStorage(),
                sendControl = { env ->
                    if (env.type == MessageTypes.TRANSFER_OFFER) {
                        val offer = TransferOfferPayload.fromJsonObject(env.payload)
                        offers.add(offer)
                        if (offers.size == total) {
                            allOffered.complete(Unit)
                        }
                        scope.launch {
                            manager.handleControlMessage(
                                TransferAcceptPayload(offer.transferId, accepted = true, reason = "ok").toEnvelope(),
                            )
                        }
                    }
                },
                onRecordUpdate = {},
                maxConcurrent = maxAllowed,
                chunkBytes = 1024,
                scope = scope,
            )

            val data = ByteArray(1024) { 0x11 }
            repeat(total) { idx ->
                manager.enqueueOutgoing(
                    source = ByteTransferSource("f$idx.bin", "application/octet-stream", data),
                    purpose = "file",
                    transferId = "tx-conc-$idx",
                )
            }

            withTimeout(10_000) { allOffered.await() }
            withTimeout(10_000) { allFinished.await() }
            assertFalse("Expected peak <= $maxAllowed, got ${peakCount.get()}", peakCount.get() > maxAllowed)
            assertTrue("Expected concurrent execution (>1), got ${peakCount.get()}", peakCount.get() >= 2)
        } finally {
            scope.cancel()
        }
    }

    @Test
    fun incomingOffsetMismatchAbortsWithoutCommit() = runBlocking {
        val payload = ByteArray(100) { 0x55 }
        val offer = TransferOfferPayload(
            transferId = "tx-in-offset",
            direction = "desktop_to_phone",
            purpose = "file",
            filename = "offset.bin",
            mimeType = "application/octet-stream",
            sizeBytes = payload.size.toLong(),
        )
        val pipe = PipePairSession()
        val storage = FakeTransferStorage()
        val completed = CompletableDeferred<TransferCompletePayload>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.success(pipe.clientSession) },
                storage = storage,
                sendControl = { env ->
                    if (env.type == MessageTypes.TRANSFER_COMPLETE) {
                        completed.complete(TransferCompletePayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = {},
                scope = scope,
            )

            manager.handleControlMessage(offer.toEnvelope())
            pipe.peerSend(TransferFrame(TransferFrameCodec.FLAG_DATA, 10L, payload))

            val done = withTimeout(5_000) { completed.await() }
            assertEquals("failed", done.status)
            assertEquals("", done.savedName)
            val target = storage.targets.getValue("tx-in-offset")
            assertEquals(0, target.commitCount.get())
            assertEquals(1, target.abortCount.get())
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun cancelActiveIncomingAbortsAndNotifiesPeer() = runBlocking {
        val offer = TransferOfferPayload(
            transferId = "tx-in-cancel",
            direction = "desktop_to_phone",
            purpose = "file",
            filename = "cancel.bin",
            mimeType = "application/octet-stream",
            sizeBytes = 4096L,
        )
        val pipe = PipePairSession()
        val storage = FakeTransferStorage()
        val connected = CompletableDeferred<Unit>()
        val cancelSent = CompletableDeferred<TransferCancelPayload>()
        val completed = CompletableDeferred<TransferCompletePayload>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            val manager = TransferManager(
                connector = TransferConnector {
                    connected.complete(Unit)
                    Result.success(pipe.clientSession)
                },
                storage = storage,
                sendControl = { env ->
                    when (env.type) {
                        MessageTypes.TRANSFER_CANCEL ->
                            cancelSent.complete(TransferCancelPayload.fromJsonObject(env.payload))
                        MessageTypes.TRANSFER_COMPLETE ->
                            completed.complete(TransferCompletePayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = {},
                scope = scope,
            )

            manager.handleControlMessage(offer.toEnvelope())
            withTimeout(5_000) { connected.await() }
            manager.cancelTransfer("tx-in-cancel", "user_cancelled")

            val cancelMsg = withTimeout(5_000) { cancelSent.await() }
            val done = withTimeout(5_000) { completed.await() }
            assertEquals("user_cancelled", cancelMsg.reason)
            assertEquals("cancelled", done.status)
            val target = storage.targets.getValue("tx-in-cancel")
            assertEquals(0, target.commitCount.get())
            assertEquals(1, target.abortCount.get())
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun transferBridgeCapsFinishedRecordsAndClears() {
        TransferBridge.clearAll()
        try {
            repeat(TransferBridge.MAX_FINISHED_RECORDS + 15) { i ->
                TransferBridge.update(
                    TransferRecord(
                        transferId = "tx-done-$i",
                        direction = "desktop_to_phone",
                        purpose = "file",
                        filename = "f$i.bin",
                        mimeType = "application/octet-stream",
                        sizeBytes = 10L,
                        bytesTransferred = 10L,
                        state = TransferRecord.STATE_COMPLETED,
                    ),
                )
            }
            TransferBridge.update(
                TransferRecord(
                    transferId = "tx-active",
                    direction = "phone_to_desktop",
                    purpose = "file",
                    filename = "active.bin",
                    mimeType = "application/octet-stream",
                    sizeBytes = 100L,
                    bytesTransferred = 50L,
                    state = TransferRecord.STATE_ACTIVE,
                ),
            )
            assertEquals(TransferBridge.MAX_FINISHED_RECORDS + 1, TransferBridge.transfers.value.size)
            assertEquals("tx-active", TransferBridge.transfers.value.first().transferId)

            TransferBridge.clearFinished()
            assertEquals(1, TransferBridge.transfers.value.size)
            assertEquals("tx-active", TransferBridge.transfers.value.first().transferId)
        } finally {
            TransferBridge.clearAll()
        }
    }

    @Test
    fun cancelAllResolvesOutgoingAwaitingCompleteAfterEof() = runBlocking {
        val payload = ByteArray(1024) { 0x2A }
        val pipe = PipePairSession()
        val storage = FakeTransferStorage()
        val offerReceived = CompletableDeferred<TransferOfferPayload>()
        val sessionClosed = CompletableDeferred<Unit>()
        val records = CopyOnWriteArrayList<TransferRecord>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        val closingSession = object : TransferSession {
            override fun sendFrame(frame: TransferFrame) = pipe.clientSession.sendFrame(frame)
            override fun readFrame(): TransferFrame = pipe.clientSession.readFrame()
            override fun close() {
                pipe.clientSession.close()
                sessionClosed.complete(Unit)
            }
        }

        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.success(closingSession) },
                storage = storage,
                sendControl = { env ->
                    if (env.type == MessageTypes.TRANSFER_OFFER) {
                        offerReceived.complete(TransferOfferPayload.fromJsonObject(env.payload))
                    }
                },
                onRecordUpdate = { records.add(it) },
                chunkBytes = 1024,
                scope = scope,
            )

            val txId = manager.enqueueOutgoing(
                source = ByteTransferSource("await.bin", "application/octet-stream", payload),
                purpose = "file",
                transferId = "tx-await-eof",
            )
            withTimeout(5_000) { offerReceived.await() }
            manager.handleControlMessage(
                TransferAcceptPayload(txId, accepted = true, reason = "ok").toEnvelope(),
            )

            // Drain DATA + EOF frames from peer side, deliberately withholding transfer_complete.
            withTimeout(5_000) {
                val dataFrame = pipe.peerRead()
                assertEquals(TransferFrameCodec.FLAG_DATA, dataFrame.flags)
                val eofFrame = pipe.peerRead()
                assertEquals(TransferFrameCodec.FLAG_EOF, eofFrame.flags)
                assertArrayEquals(sha256Bytes(payload), eofFrame.data)
            }
            withTimeout(5_000) { sessionClosed.await() }

            // Wait briefly so runOutgoingTransfer finishes its finally block (removed from activeTransfers).
            val deadline = System.currentTimeMillis() + 2_000L
            while (records.none { it.transferId == txId && it.state == TransferRecord.STATE_ACTIVE && it.bytesTransferred == payload.size.toLong() } &&
                System.currentTimeMillis() < deadline
            ) {
                Thread.sleep(10)
            }
            // Ensure activeTransfers has finished unwinding after session.close().
            Thread.sleep(50)

            manager.cancelAll("disconnected")

            val finalRecord = records.last { it.transferId == txId }
            assertEquals(TransferRecord.STATE_CANCELLED, finalRecord.state)
            assertEquals("disconnected", finalRecord.error)
            assertEquals(payload.size.toLong(), finalRecord.bytesTransferred)
        } finally {
            pipe.peerClose()
            scope.cancel()
        }
    }

    @Test
    fun enqueueOutgoingRejectsBlankFilenameAndDuplicateTransferId() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        try {
            val manager = TransferManager(
                connector = TransferConnector { Result.failure(IOException("unused")) },
                storage = FakeTransferStorage(),
                sendControl = {},
                onRecordUpdate = {},
                scope = scope,
            )

            var blankRejected = false
            try {
                manager.enqueueOutgoing(
                    source = ByteTransferSource("   ", "text/plain", ByteArray(1)),
                    purpose = "file",
                    transferId = "tx-blank-name",
                )
            } catch (_: IllegalArgumentException) {
                blankRejected = true
            }
            assertTrue("Expected blank filename to throw IllegalArgumentException", blankRejected)

            val id = manager.enqueueOutgoing(
                source = ByteTransferSource("dup.txt", "text/plain", ByteArray(1)),
                purpose = "file",
                transferId = "tx-dup-1",
            )
            assertEquals("tx-dup-1", id)

            var duplicateRejected = false
            try {
                manager.enqueueOutgoing(
                    source = ByteTransferSource("dup2.txt", "text/plain", ByteArray(1)),
                    purpose = "file",
                    transferId = "tx-dup-1",
                )
            } catch (_: IllegalArgumentException) {
                duplicateRejected = true
            }
            assertTrue("Expected duplicate transferId to throw IllegalArgumentException", duplicateRejected)
        } finally {
            scope.cancel()
        }
    }

    @Test
    fun outgoingTenFilesRespectsPeerMaxConcurrentFourWithoutBusyRejections() = runBlocking {
        val total = 10
        val maxAllowed = 4
        val peerInFlight = AtomicInteger(0)
        val peakPeerInFlight = AtomicInteger(0)
        val busyRejections = AtomicInteger(0)
        val completedCount = AtomicInteger(0)
        val allCompleted = CompletableDeferred<Unit>()
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        try {
            lateinit var manager: TransferManager
            manager = TransferManager(
                connector = TransferConnector { transferId ->
                    val session = object : TransferSession {
                        override fun sendFrame(frame: TransferFrame) {
                            Thread.sleep(15)
                            if (frame.flags == TransferFrameCodec.FLAG_EOF) {
                                peerInFlight.decrementAndGet()
                                scope.launch {
                                    manager.handleControlMessage(
                                        TransferCompletePayload(
                                            transferId = transferId,
                                            status = "completed",
                                            bytesTransferred = frame.offset,
                                            sha256 = frame.data.joinToString("") { "%02x".format(it) },
                                            savedName = "$transferId.bin",
                                            error = "",
                                        ).toEnvelope(),
                                    )
                                }
                            }
                        }

                        override fun readFrame(): TransferFrame {
                            throw IOException("Unused")
                        }

                        override fun close() = Unit
                    }
                    Result.success(session)
                },
                storage = FakeTransferStorage(),
                sendControl = { env ->
                    if (env.type == MessageTypes.TRANSFER_OFFER) {
                        val offer = TransferOfferPayload.fromJsonObject(env.payload)
                        val cur = peerInFlight.incrementAndGet()
                        peakPeerInFlight.updateAndGet { prev -> maxOf(prev, cur) }
                        if (cur > maxAllowed) {
                            peerInFlight.decrementAndGet()
                            busyRejections.incrementAndGet()
                            manager.handleControlMessage(
                                TransferAcceptPayload(offer.transferId, accepted = false, reason = "busy").toEnvelope(),
                            )
                        } else {
                            manager.handleControlMessage(
                                TransferAcceptPayload(offer.transferId, accepted = true, reason = "ok").toEnvelope(),
                            )
                        }
                    }
                },
                onRecordUpdate = { rec ->
                    if (rec.state == TransferRecord.STATE_COMPLETED && completedCount.incrementAndGet() == total) {
                        allCompleted.complete(Unit)
                    }
                },
                maxConcurrent = maxAllowed,
                chunkBytes = 1024,
                scope = scope,
            )

            val data = ByteArray(1024) { 0x33 }
            repeat(total) { idx ->
                manager.enqueueOutgoing(
                    source = ByteTransferSource("batch_$idx.bin", "application/octet-stream", data),
                    purpose = "file",
                    transferId = "tx-peer-conc-$idx",
                )
            }

            withTimeout(10_000) { allCompleted.await() }
            assertEquals("Expected zero busy rejections from strict peer", 0, busyRejections.get())
            assertTrue(
                "Expected peak peer in-flight offers <= $maxAllowed, got ${peakPeerInFlight.get()}",
                peakPeerInFlight.get() <= maxAllowed,
            )
            assertEquals(total, completedCount.get())
        } finally {
            scope.cancel()
        }
    }
}
