package dev.phonelink.companion

import dev.phonelink.companion.clipboard.ClipboardLoopGuard
import dev.phonelink.companion.clipboard.ClipboardSyncActivity
import dev.phonelink.companion.clipboard.ClipboardSyncCoordinator
import dev.phonelink.companion.clipboard.sha256Hex
import dev.phonelink.companion.protocol.ClipboardSyncPayload
import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import dev.phonelink.companion.transfer.ShareContent
import dev.phonelink.companion.transfer.ShareIntentParser
import dev.phonelink.companion.transfer.TransferSource
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException
import java.io.InputStream

class ClipboardSyncFlowTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    private fun fakePngBytes(extra: String = "img"): ByteArray {
        val pngHeader = byteArrayOf(0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A)
        return pngHeader + extra.toByteArray(Charsets.UTF_8)
    }

    private fun makeSource(
        bytes: ByteArray,
        mimeType: String = "image/png",
        filename: String = "clipboard.png",
    ): TransferSource = object : TransferSource {
        override val filename: String = filename
        override val mimeType: String = mimeType
        override val sizeBytes: Long = bytes.size.toLong()
        override val photoId: String = ""
        override fun openInputStream(): InputStream = ByteArrayInputStream(bytes)
    }

    private fun newCoordinator(
        loopGuard: ClipboardLoopGuard = ClipboardLoopGuard(),
        sendControl: suspend (Envelope) -> Unit = {},
        enqueueOutgoingImage: (TransferSource, String) -> String = { _, id -> id },
        cancelTransfer: (String, String) -> Unit = { _, _ -> },
        onApplyText: (String, String) -> Boolean = { _, _ -> true },
        onApplyImage: (File, String, String) -> Boolean = { _, _, _ -> true },
        onCleanupFile: (File) -> Unit = { it.delete() },
    ): ClipboardSyncCoordinator = ClipboardSyncCoordinator(
        loopGuard = loopGuard,
        sendControl = sendControl,
        enqueueOutgoingImage = enqueueOutgoingImage,
        cancelTransfer = cancelTransfer,
        onApplyText = onApplyText,
        onApplyImage = onApplyImage,
        onCleanupFile = onCleanupFile,
    )

    @Test
    fun incomingTextSyncAppliesTextAndRecordsRemoteHash() = runTest {
        val loopGuard = ClipboardLoopGuard()
        val applied = mutableListOf<Pair<String, String>>()
        val coordinator = newCoordinator(
            loopGuard = loopGuard,
            onApplyText = { text, hash ->
                applied.add(text to hash)
                true
            },
        )
        val text = "Hello 你好 📋"
        val utf8 = text.toByteArray(Charsets.UTF_8)
        val hash = sha256Hex(utf8)
        val payload = ClipboardSyncPayload(
            contentType = "text",
            text = text,
            mimeType = "text/plain",
            sizeBytes = utf8.size.toLong(),
            contentHash = hash,
            transferId = "",
            source = "desktop",
        )

        coordinator.handleIncomingSync(payload)

        assertEquals(listOf(text to hash), applied)
        // Loop guard suppresses echo for force=false, allows force=true.
        assertFalse(loopGuard.shouldSendLocal(hash, force = false))
        assertTrue(loopGuard.shouldSendLocal(hash, force = true))
    }

    @Test
    fun incomingImageCorrelatesWhenMetaArrivesBeforeCommit() = runTest {
        val loopGuard = ClipboardLoopGuard()
        val bytes = fakePngBytes("meta-first")
        val hash = sha256Hex(bytes)
        val file = tempFolder.newFile("clip1.tmp").apply { writeBytes(bytes) }
        val appliedImages = mutableListOf<Triple<ByteArray, String, String>>()
        val coordinator = newCoordinator(
            loopGuard = loopGuard,
            onApplyImage = { f, mime, h ->
                appliedImages.add(Triple(f.readBytes(), mime, h))
                true
            },
        )
        val meta = ClipboardSyncPayload(
            contentType = "image",
            text = "",
            mimeType = "image/png",
            sizeBytes = bytes.size.toLong(),
            contentHash = hash,
            transferId = "tx-clip-meta-first",
            source = "desktop",
        )

        coordinator.handleIncomingSync(meta)
        assertTrue(appliedImages.isEmpty())

        coordinator.onIncomingImageCommitted(
            transferId = "tx-clip-meta-first",
            file = file,
            mimeType = "image/png",
            sizeBytes = bytes.size.toLong(),
            sha256Hex = hash,
        )

        assertEquals(1, appliedImages.size)
        assertTrue(appliedImages[0].first.contentEquals(bytes))
        assertEquals("image/png", appliedImages[0].second)
        assertEquals(hash, appliedImages[0].third)
        assertFalse("Temp file must be deleted after apply", file.exists())
        assertFalse(loopGuard.shouldSendLocal(hash, force = false))
    }

    @Test
    fun incomingImageCorrelatesWhenCommitArrivesBeforeMeta() = runTest {
        val loopGuard = ClipboardLoopGuard()
        val bytes = fakePngBytes("commit-first")
        val hash = sha256Hex(bytes)
        val file = tempFolder.newFile("clip2.tmp").apply { writeBytes(bytes) }
        val appliedImages = mutableListOf<Triple<ByteArray, String, String>>()
        val coordinator = newCoordinator(
            loopGuard = loopGuard,
            onApplyImage = { f, mime, h ->
                appliedImages.add(Triple(f.readBytes(), mime, h))
                true
            },
        )

        coordinator.onIncomingImageCommitted(
            transferId = "tx-clip-commit-first",
            file = file,
            mimeType = "image/png",
            sizeBytes = bytes.size.toLong(),
            sha256Hex = hash,
        )
        assertTrue(appliedImages.isEmpty())
        assertTrue("Temp file must wait until metadata arrives", file.exists())

        val meta = ClipboardSyncPayload(
            contentType = "image",
            text = "",
            mimeType = "image/png",
            sizeBytes = bytes.size.toLong(),
            contentHash = hash,
            transferId = "tx-clip-commit-first",
            source = "desktop",
        )
        coordinator.handleIncomingSync(meta)

        assertEquals(1, appliedImages.size)
        assertTrue(appliedImages[0].first.contentEquals(bytes))
        assertEquals("image/png", appliedImages[0].second)
        assertEquals(hash, appliedImages[0].third)
        assertFalse("Temp file must be deleted after apply", file.exists())
        assertFalse(loopGuard.shouldSendLocal(hash, force = false))
    }

    @Test
    fun incomingImageRejectsSha256MismatchAndDeletesTempFile() = runTest {
        val bytes = fakePngBytes("actual")
        val actualHash = sha256Hex(bytes)
        val wrongHash = sha256Hex(fakePngBytes("different"))
        val file = tempFolder.newFile("bad-hash.tmp").apply { writeBytes(bytes) }
        var applyCalls = 0
        val coordinator = newCoordinator(
            onApplyImage = { _, _, _ ->
                applyCalls++
                true
            },
        )
        val meta = ClipboardSyncPayload(
            contentType = "image",
            text = "",
            mimeType = "image/png",
            sizeBytes = bytes.size.toLong(),
            contentHash = wrongHash,
            transferId = "tx-clip-bad-hash",
            source = "desktop",
        )

        coordinator.handleIncomingSync(meta)
        coordinator.onIncomingImageCommitted("tx-clip-bad-hash", file, "image/png", bytes.size.toLong(), actualHash)

        assertEquals(0, applyCalls)
        assertFalse("Temp file must be deleted on hash mismatch", file.exists())
    }

    @Test
    fun incomingImageRejectsSizeMismatchAndDeletesTempFile() = runTest {
        val bytes = fakePngBytes("size")
        val hash = sha256Hex(bytes)
        val file = tempFolder.newFile("bad-size.tmp").apply { writeBytes(bytes) }
        var applyCalls = 0
        val coordinator = newCoordinator(
            onApplyImage = { _, _, _ ->
                applyCalls++
                true
            },
        )
        val meta = ClipboardSyncPayload(
            contentType = "image",
            text = "",
            mimeType = "image/png",
            sizeBytes = bytes.size.toLong() + 1L,
            contentHash = hash,
            transferId = "tx-clip-bad-size",
            source = "desktop",
        )

        coordinator.handleIncomingSync(meta)
        coordinator.onIncomingImageCommitted("tx-clip-bad-size", file, "image/png", bytes.size.toLong(), hash)

        assertEquals(0, applyCalls)
        assertFalse("Temp file must be deleted on size mismatch", file.exists())
    }

    @Test
    fun incomingImageRejectsMimeMismatchAndDeletesTempFile() = runTest {
        val bytes = fakePngBytes("mime")
        val hash = sha256Hex(bytes)
        val file = tempFolder.newFile("bad-mime.tmp").apply { writeBytes(bytes) }
        var applyCalls = 0
        val coordinator = newCoordinator(
            onApplyImage = { _, _, _ ->
                applyCalls++
                true
            },
        )
        val meta = ClipboardSyncPayload(
            contentType = "image",
            text = "",
            mimeType = "image/jpeg",
            sizeBytes = bytes.size.toLong(),
            contentHash = hash,
            transferId = "tx-clip-bad-mime",
            source = "desktop",
        )

        coordinator.handleIncomingSync(meta)
        coordinator.onIncomingImageCommitted("tx-clip-bad-mime", file, "image/png", bytes.size.toLong(), hash)

        assertEquals(0, applyCalls)
        assertFalse("Temp file must be deleted on MIME mismatch", file.exists())
    }

    @Test
    fun clearPendingDeletesAllPendingTempFiles() = runTest {
        val bytesA = fakePngBytes("a")
        val bytesB = fakePngBytes("b")
        val fileA = tempFolder.newFile("pending-a.tmp").apply { writeBytes(bytesA) }
        val fileB = tempFolder.newFile("pending-b.tmp").apply { writeBytes(bytesB) }
        val coordinator = newCoordinator()

        coordinator.onIncomingImageCommitted("tx-a", fileA, "image/png", bytesA.size.toLong(), sha256Hex(bytesA))
        coordinator.onIncomingImageCommitted("tx-b", fileB, "image/png", bytesB.size.toLong(), sha256Hex(bytesB))
        assertTrue(fileA.exists())
        assertTrue(fileB.exists())

        coordinator.clearPending()

        assertFalse(fileA.exists())
        assertFalse(fileB.exists())
    }

    @Test
    fun sendTextEnforcesUtf8CapRespectsLoopGuardAndRecordsAfterSend() = runTest {
        val loopGuard = ClipboardLoopGuard()
        val sentEnvelopes = mutableListOf<Envelope>()
        var failSend = false
        val coordinator = newCoordinator(
            loopGuard = loopGuard,
            sendControl = { env ->
                if (failSend) throw IOException("network down")
                sentEnvelopes.add(env)
            },
        )

        // Exceeds UTF-8 byte cap
        val tooLarge = "a".repeat(Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES + 1)
        assertFalse(coordinator.sendText(tooLarge, force = true))
        assertTrue(sentEnvelopes.isEmpty())

        // Send failure must NOT record sent hash
        val msg = "clipboard text"
        val hash = sha256Hex(msg.toByteArray(Charsets.UTF_8))
        failSend = true
        assertFalse(coordinator.sendText(msg, force = false))
        assertTrue("Hash must not be recorded on failed send", loopGuard.shouldSendLocal(hash, force = false))

        // Successful send records sent hash
        failSend = false
        assertTrue(coordinator.sendText(msg, force = false))
        assertEquals(1, sentEnvelopes.size)
        assertEquals(MessageTypes.CLIPBOARD_SYNC, sentEnvelopes[0].type)
        val parsed = ClipboardSyncPayload.fromJsonObject(sentEnvelopes[0].payload)
        assertEquals("text", parsed.contentType)
        assertEquals(msg, parsed.text)
        assertEquals("android", parsed.source)
        assertEquals(hash, parsed.contentHash)

        // Loop guard suppresses echo with force=false, allows force=true
        assertFalse(coordinator.sendText(msg, force = false))
        assertEquals(1, sentEnvelopes.size)
        assertTrue(coordinator.sendText(msg, force = true))
        assertEquals(2, sentEnvelopes.size)
    }

    @Test
    fun sendImageValidatesBoundsAndMimeAndEnqueuesWithClipboardSync() = runTest {
        val loopGuard = ClipboardLoopGuard()
        val sentEnvelopes = mutableListOf<Envelope>()
        val enqueued = mutableListOf<Pair<TransferSource, String>>()
        val cancelled = mutableListOf<Pair<String, String>>()
        val coordinator = newCoordinator(
            loopGuard = loopGuard,
            sendControl = { sentEnvelopes.add(it) },
            enqueueOutgoingImage = { src, id ->
                enqueued.add(src to id)
                id
            },
            cancelTransfer = { id, reason -> cancelled.add(id to reason) },
        )

        // Unsupported MIME rejected
        val badMime = makeSource(fakePngBytes(), mimeType = "image/gif")
        assertNull(coordinator.sendImage(badMime, sha256Hex(fakePngBytes()), force = true))

        // Zero size rejected
        val emptySrc = makeSource(ByteArray(0), mimeType = "image/png")
        assertNull(coordinator.sendImage(emptySrc, sha256Hex(ByteArray(0)), force = true))

        // Oversized rejected
        val oversizedSrc = object : TransferSource {
            override val filename = "big.png"
            override val mimeType = "image/png"
            override val sizeBytes = Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES + 1L
            override val photoId = ""
            override fun openInputStream(): InputStream = ByteArrayInputStream(ByteArray(0))
        }
        assertNull(coordinator.sendImage(oversizedSrc, sha256Hex(fakePngBytes()), force = true))
        assertTrue(enqueued.isEmpty())
        assertTrue(sentEnvelopes.isEmpty())

        // Valid send succeeds
        val bytes = fakePngBytes("valid-out")
        val hash = sha256Hex(bytes)
        val validSrc = makeSource(bytes, mimeType = "image/png")
        val txId = coordinator.sendImage(validSrc, hash, force = false)
        assertNotNull(txId)
        assertTrue(txId!!.startsWith("tx-clip-"))
        assertEquals(1, enqueued.size)
        assertEquals(txId, enqueued[0].second)
        assertEquals(1, sentEnvelopes.size)
        val payload = ClipboardSyncPayload.fromJsonObject(sentEnvelopes[0].payload)
        assertEquals("image", payload.contentType)
        assertEquals(txId, payload.transferId)
        assertEquals("image/png", payload.mimeType)
        assertEquals(bytes.size.toLong(), payload.sizeBytes)
        assertEquals(hash, payload.contentHash)
        assertEquals("android", payload.source)
        assertTrue(cancelled.isEmpty())
        assertFalse(loopGuard.shouldSendLocal(hash, force = false))
    }

    @Test
    fun sendImageCancelsOutgoingTransferWhenSendControlFails() = runTest {
        val loopGuard = ClipboardLoopGuard()
        val enqueuedIds = mutableListOf<String>()
        val cancelled = mutableListOf<Pair<String, String>>()
        val coordinator = newCoordinator(
            loopGuard = loopGuard,
            sendControl = { throw IOException("control socket broken") },
            enqueueOutgoingImage = { _, id ->
                enqueuedIds.add(id)
                id
            },
            cancelTransfer = { id, reason -> cancelled.add(id to reason) },
        )

        val bytes = fakePngBytes("fail-send")
        val hash = sha256Hex(bytes)
        val txId = coordinator.sendImage(makeSource(bytes), hash, force = true)

        assertNull(txId)
        assertEquals(1, enqueuedIds.size)
        assertEquals(listOf(enqueuedIds[0] to "io_error"), cancelled)
        assertTrue("Hash must not be recorded when sendControl fails", loopGuard.shouldSendLocal(hash, force = false))
    }

    @Test
    fun shareIntentParserClassifiesPlainTextAndStreamPrecedence() {
        assertEquals(
            ShareContent.PlainText("hello world"),
            ShareIntentParser.classifyShare(
                action = ShareIntentParser.ACTION_SEND,
                mimeType = "text/plain",
                extraText = "hello world",
                singleStream = null,
                multipleStreams = null,
                clipDataUris = null,
            ),
        )

        assertEquals(
            ShareContent.PlainText("charset text"),
            ShareIntentParser.classifyShare(
                action = ShareIntentParser.ACTION_SEND,
                mimeType = "text/plain; charset=utf-8",
                extraText = "charset text",
                singleStream = null,
                multipleStreams = null,
                clipDataUris = null,
            ),
        )

        // Stream wins over EXTRA_TEXT
        assertEquals(
            ShareContent.Files(listOf("content://media/1")),
            ShareIntentParser.classifyShare(
                action = ShareIntentParser.ACTION_SEND,
                mimeType = "text/plain",
                extraText = "caption",
                singleStream = "content://media/1",
                multipleStreams = null,
                clipDataUris = null,
            ),
        )

        assertEquals(
            ShareContent.Empty,
            ShareIntentParser.classifyShare(
                action = ShareIntentParser.ACTION_SEND_MULTIPLE,
                mimeType = "text/plain",
                extraText = "ignored",
                singleStream = null,
                multipleStreams = null,
                clipDataUris = null,
            ),
        )

        assertEquals(
            ShareContent.Empty,
            ShareIntentParser.classifyShare(
                action = ShareIntentParser.ACTION_SEND,
                mimeType = "image/png",
                extraText = "not plain text",
                singleStream = null,
                multipleStreams = null,
                clipDataUris = null,
            ),
        )

        assertEquals(
            ShareContent.Empty,
            ShareIntentParser.classifyShare(
                action = ShareIntentParser.ACTION_SEND,
                mimeType = "text/plain",
                extraText = "",
                singleStream = null,
                multipleStreams = null,
                clipDataUris = null,
            ),
        )

        assertEquals(
            ShareContent.Empty,
            ShareIntentParser.classifyShare(
                action = ShareIntentParser.ACTION_SEND,
                mimeType = "text/plain",
                extraText = null,
                singleStream = null,
                multipleStreams = null,
                clipDataUris = null,
            ),
        )
    }

    @Test
    fun shouldSuppressFocusAutoSyncRespectsInitialZeroAndWindow() {
        // Initial 0L never suppresses
        assertFalse(ClipboardSyncActivity.shouldSuppressFocusAutoSync(nowMs = 1_000L, lastMs = 0L))
        assertFalse(ClipboardSyncActivity.shouldSuppressFocusAutoSync(nowMs = 0L, lastMs = 0L))

        // Within window suppresses
        assertTrue(ClipboardSyncActivity.shouldSuppressFocusAutoSync(nowMs = 10_000L, lastMs = 10_000L))
        assertTrue(ClipboardSyncActivity.shouldSuppressFocusAutoSync(nowMs = 12_499L, lastMs = 10_000L))

        // At or after window allows sync
        assertFalse(ClipboardSyncActivity.shouldSuppressFocusAutoSync(nowMs = 12_500L, lastMs = 10_000L))
        assertFalse(ClipboardSyncActivity.shouldSuppressFocusAutoSync(nowMs = 20_000L, lastMs = 10_000L))

        // Negative clock delta does not suppress
        assertFalse(ClipboardSyncActivity.shouldSuppressFocusAutoSync(nowMs = 9_999L, lastMs = 10_000L))
    }
}
