package dev.phonelink.companion

import dev.phonelink.companion.clipboard.ClipboardBridge
import dev.phonelink.companion.clipboard.ClipboardLoopGuard
import dev.phonelink.companion.clipboard.LocalClip
import dev.phonelink.companion.clipboard.sha256Hex
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.util.Locale

class ClipboardBridgeTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    private val pngBytes = byteArrayOf(
        0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,
        0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
    )
    private val jpegBytes = byteArrayOf(
        0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte(), 0xE0.toByte(),
        0x00, 0x10, 0x4A, 0x46, 0x49, 0x46, 0x00, 0x01,
    )
    private val webpBytes = byteArrayOf(
        0x52, 0x49, 0x46, 0x46, 0x24, 0x00, 0x00, 0x00,
        0x57, 0x45, 0x42, 0x50, 0x56, 0x50, 0x38, 0x20,
    )

    @Test
    fun pruneCacheDirKeepsFiveNewestOfEight() {
        val dir = tempFolder.newFolder("clip-cache")
        val baseTime = 1_700_000_000_000L
        val files = (1..8).map { i ->
            val f = File(dir, "clip-$i.png")
            f.writeBytes(byteArrayOf(i.toByte()))
            assertTrue(f.setLastModified(baseTime + i * 1_000L))
            f
        }

        ClipboardBridge.pruneCacheDir(dir)

        val remaining = dir.listFiles()?.map { it.name }?.sorted()
        assertEquals(listOf("clip-4.png", "clip-5.png", "clip-6.png", "clip-7.png", "clip-8.png"), remaining)
        assertFalse(files[0].exists())
        assertFalse(files[1].exists())
        assertFalse(files[2].exists())
        assertTrue(files[3].exists())
    }

    @Test
    fun pruneCacheDirBreaksTiesByNameAndIgnoresMissingDir() {
        val missing = File(tempFolder.root, "does-not-exist")
        ClipboardBridge.pruneCacheDir(missing)

        val dir = tempFolder.newFolder("tie-cache")
        val sameTime = 1_700_000_000_000L
        listOf("a.png", "b.png", "c.png", "d.png", "e.png", "f.png").forEach { name ->
            val f = File(dir, name)
            f.writeText("x")
            assertTrue(f.setLastModified(sameTime))
        }

        ClipboardBridge.pruneCacheDir(dir, maxFiles = 5)
        assertEquals(listOf("b.png", "c.png", "d.png", "e.png", "f.png"), dir.list()?.sorted())
    }

    @Test
    fun pruneCacheDirSkipsTmpFilesAndPreservesOldestKeepFile() {
        val dir = tempFolder.newFolder("keep-tmp-cache")
        val baseTime = 1_700_000_000_000L
        val oldest = File(dir, "clip-1-keep.png").apply {
            writeText("keep")
            assertTrue(setLastModified(baseTime))
        }
        (2..6).forEach { i ->
            val f = File(dir, "clip-$i.png")
            f.writeText("x")
            assertTrue(f.setLastModified(baseTime + i * 1_000L))
        }
        val tmpFile = File(dir, ".clip-in-flight.tmp").apply {
            writeText("partial")
            assertTrue(setLastModified(baseTime - 10_000L))
        }

        ClipboardBridge.pruneCacheDir(dir, maxFiles = 5, keepFile = oldest)

        assertTrue("keepFile must be preserved even when oldest", oldest.exists())
        assertTrue(".tmp file must not be deleted by pruneCacheDir", tmpFile.exists())
        assertFalse("second oldest non-keep file must be evicted", File(dir, "clip-2.png").exists())
        val committedRemaining = dir.listFiles()
            ?.filter { it.isFile && !it.name.endsWith(".tmp") }
            ?.map { it.name }
            ?.sorted()
        assertEquals(
            listOf("clip-1-keep.png", "clip-3.png", "clip-4.png", "clip-5.png", "clip-6.png"),
            committedRemaining,
        )
    }

    @Test
    fun extractLocalClipSkipsSensitiveEvenWhenForcedAndDoesNotReadImage() {
        val guard = ClipboardLoopGuard()
        var imageReadCalled = false

        val textResult = ClipboardBridge.extractLocalClip(
            isSensitive = true,
            text = "hunter2",
            imageUriString = null,
            readImageBytes = null,
            loopGuard = guard,
            force = true,
        )
        assertEquals(LocalClip.SensitiveSkipped, textResult)

        val imageResult = ClipboardBridge.extractLocalClip(
            isSensitive = true,
            text = null,
            imageUriString = "content://example/secret.png",
            readImageBytes = {
                imageReadCalled = true
                pngBytes
            },
            loopGuard = guard,
            force = true,
        )
        assertEquals(LocalClip.SensitiveSkipped, imageResult)
        assertFalse(imageReadCalled)
    }

    @Test
    fun extractLocalClipHandlesUtf8EmojiByteBudget() {
        val guard = ClipboardLoopGuard()
        val emoji = "\uD83D\uDE00" // 4 UTF-8 bytes
        val exactCount = Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES / 4
        val exactText = emoji.repeat(exactCount)
        assertEquals(Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES, exactText.toByteArray(Charsets.UTF_8).size)

        val ok = ClipboardBridge.extractLocalClip(
            isSensitive = false,
            text = exactText,
            imageUriString = null,
            readImageBytes = null,
            loopGuard = guard,
            force = false,
        )
        assertTrue(ok is LocalClip.Text)
        ok as LocalClip.Text
        assertEquals(Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES, ok.sizeBytes)
        assertEquals(sha256Hex(exactText.toByteArray(Charsets.UTF_8)), ok.sha256Hex)

        val tooLargeText = exactText + emoji
        val tooLarge = ClipboardBridge.extractLocalClip(
            isSensitive = false,
            text = tooLargeText,
            imageUriString = null,
            readImageBytes = null,
            loopGuard = guard,
            force = true,
        )
        assertEquals(LocalClip.TooLarge("text", Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES + 4L), tooLarge)
    }

    @Test
    fun extractLocalClipReturnsEmptyForBlankOrMissingContent() {
        val guard = ClipboardLoopGuard()
        assertEquals(
            LocalClip.Empty,
            ClipboardBridge.extractLocalClip(false, "", null, null, guard, false),
        )
        assertEquals(
            LocalClip.Empty,
            ClipboardBridge.extractLocalClip(false, null, null, null, guard, false),
        )
    }

    @Test
    fun extractLocalClipAcceptsValidImageMagicsAndRejectsInvalidOrOversize() {
        val guard = ClipboardLoopGuard()

        val cases = listOf(
            "image/png" to pngBytes,
            "image/jpeg" to jpegBytes,
            "image/webp" to webpBytes,
        )
        for ((expectedMime, bytes) in cases) {
            val result = ClipboardBridge.extractLocalClip(
                isSensitive = false,
                text = null,
                imageUriString = "content://media/item/$expectedMime",
                readImageBytes = { bytes },
                loopGuard = guard,
                force = false,
            )
            assertTrue("Expected image for $expectedMime, got $result", result is LocalClip.Image)
            result as LocalClip.Image
            assertEquals(expectedMime, result.mimeType)
            assertEquals(bytes.size, result.sizeBytes)
            assertEquals(sha256Hex(bytes), result.sha256Hex)
            assertArrayEquals(bytes, result.bytes)
        }

        val rejectedPayloads = listOf(
            "<svg xmlns=\"http://www.w3.org/2000/svg\"></svg>".toByteArray(),
            byteArrayOf(0x7F, 0x45, 0x4C, 0x46, 0x02, 0x01, 0x01, 0x00), // ELF
            "<!DOCTYPE html><html></html>".toByteArray(),
        )
        for (payload in rejectedPayloads) {
            val result = ClipboardBridge.extractLocalClip(
                isSensitive = false,
                text = null,
                imageUriString = "content://media/bad",
                readImageBytes = { payload },
                loopGuard = guard,
                force = true,
            )
            assertEquals(LocalClip.Empty, result)
        }

        val oversizeLen = Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES.toInt() + 1
        val oversize = ByteArray(oversizeLen).also {
            System.arraycopy(pngBytes, 0, it, 0, pngBytes.size)
        }
        val tooLarge = ClipboardBridge.extractLocalClip(
            isSensitive = false,
            text = null,
            imageUriString = "content://media/huge.png",
            readImageBytes = { oversize },
            loopGuard = guard,
            force = true,
        )
        assertEquals(LocalClip.TooLarge("image", oversizeLen.toLong()), tooLarge)
    }

    @Test
    fun extractLocalClipSuppressesEchoUnlessForced() {
        var now = 1_000L
        val guard = ClipboardLoopGuard(dedupeWindowMs = 5_000L, clockMs = { now })
        val text = "copied from desktop"
        val hash = sha256Hex(text.toByteArray(Charsets.UTF_8))

        guard.recordRemote(hash)
        assertEquals(
            LocalClip.Empty,
            ClipboardBridge.extractLocalClip(false, text, null, null, guard, force = false),
        )
        val forced = ClipboardBridge.extractLocalClip(false, text, null, null, guard, force = true)
        assertTrue(forced is LocalClip.Text)

        val imgHash = sha256Hex(pngBytes)
        guard.recordSent(imgHash)
        assertEquals(
            LocalClip.Empty,
            ClipboardBridge.extractLocalClip(false, null, "content://img/1", { pngBytes }, guard, force = false),
        )
        val forcedImg = ClipboardBridge.extractLocalClip(false, null, "content://img/1", { pngBytes }, guard, force = true)
        assertTrue(forcedImg is LocalClip.Image)
    }

    @Test
    fun stageRemoteImageValidatesStagesAndPrunes() {
        val cacheDir = File(tempFolder.root, "clipboard-cache")
        val validSource = tempFolder.newFile("incoming.png").apply { writeBytes(pngBytes) }
        val validHash = sha256Hex(pngBytes)

        // Seed 6 older files to verify pruning down to 5 total including new staged file
        cacheDir.mkdirs()
        val baseTime = 1_700_000_000_000L
        (1..6).forEach { i ->
            val old = File(cacheDir, "old-$i.png")
            old.writeBytes(pngBytes)
            assertTrue(old.setLastModified(baseTime + i * 1_000L))
        }

        val staged = ClipboardBridge.stageRemoteImage(
            sourceFile = validSource,
            cacheDir = cacheDir,
            mimeType = "image/png",
            expectedHashHex = validHash.uppercase(Locale.ROOT),
            maxFiles = 5,
        )
        assertNotNull(staged)
        assertTrue(staged!!.exists())
        assertTrue(staged.name.endsWith(".png"))
        assertEquals(cacheDir.canonicalPath, staged.parentFile?.canonicalPath)
        assertArrayEquals(pngBytes, staged.readBytes())
        assertEquals(5, cacheDir.listFiles()?.count { it.isFile })

        // Reject wrong MIME for valid PNG bytes
        val beforeCount = cacheDir.listFiles()?.size ?: 0
        assertNull(
            ClipboardBridge.stageRemoteImage(validSource, cacheDir, "image/jpeg", validHash),
        )
        // Reject hash mismatch
        val wrongHash = "0".repeat(64)
        assertNull(
            ClipboardBridge.stageRemoteImage(validSource, cacheDir, "image/png", wrongHash),
        )
        // Reject invalid hash format
        assertNull(
            ClipboardBridge.stageRemoteImage(validSource, cacheDir, "image/png", "not-a-hash"),
        )
        // Reject non-image bytes
        val corruptSource = tempFolder.newFile("corrupt.png").apply { writeText("<html>not png</html>") }
        assertNull(
            ClipboardBridge.stageRemoteImage(
                corruptSource,
                cacheDir,
                "image/png",
                sha256Hex(corruptSource.readBytes()),
            ),
        )
        // Reject empty file
        val emptySource = tempFolder.newFile("empty.png")
        assertNull(
            ClipboardBridge.stageRemoteImage(
                emptySource,
                cacheDir,
                "image/png",
                sha256Hex(ByteArray(0)),
            ),
        )
        // Reject missing file
        assertNull(
            ClipboardBridge.stageRemoteImage(
                File(tempFolder.root, "missing.png"),
                cacheDir,
                "image/png",
                validHash,
            ),
        )
        // No temp/partial files leaked
        assertEquals(beforeCount, cacheDir.listFiles()?.size ?: 0)
    }

    @Test
    fun readStreamBoundedEnforcesMaxPlusOneAndHandlesIoError() {
        val exact = ClipboardBridge.readStreamBounded(ByteArrayInputStream(ByteArray(10) { 1 }), maxBytes = 10)
        assertNotNull(exact)
        assertEquals(10, exact!!.size)

        var totalBytesRead = 0
        val infiniteStream = object : InputStream() {
            override fun read(): Int {
                totalBytesRead++
                return 0x42
            }

            override fun read(b: ByteArray, off: Int, len: Int): Int {
                val n = minOf(len, 16)
                for (i in 0 until n) b[off + i] = 0x42
                totalBytesRead += n
                return n
            }
        }
        val capped = ClipboardBridge.readStreamBounded(infiniteStream, maxBytes = 32)
        assertNotNull(capped)
        assertEquals(33, capped!!.size)
        assertEquals(33, totalBytesRead)

        val failingStream = object : InputStream() {
            override fun read(): Int = throw IOException("boom")
        }
        assertNull(ClipboardBridge.readStreamBounded(failingStream, maxBytes = 100))
        assertNull(ClipboardBridge.readStreamBounded(ByteArrayInputStream(byteArrayOf(1)), maxBytes = -1))
    }

    @Test
    fun imageExtensionForMimeMapsSupportedTypes() {
        assertEquals("png", ClipboardBridge.imageExtensionForMime("image/png"))
        assertEquals("jpg", ClipboardBridge.imageExtensionForMime("image/jpeg"))
        assertEquals("webp", ClipboardBridge.imageExtensionForMime("image/webp"))
        try {
            ClipboardBridge.imageExtensionForMime("image/svg+xml")
            fail("Expected IllegalArgumentException for image/svg+xml")
        } catch (_: IllegalArgumentException) {
            // Expected
        }
    }
}
