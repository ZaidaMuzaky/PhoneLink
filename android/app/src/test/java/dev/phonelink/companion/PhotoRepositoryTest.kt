package dev.phonelink.companion

import dev.phonelink.companion.photos.ParsedCursor
import dev.phonelink.companion.photos.PhotoCursor
import dev.phonelink.companion.photos.PhotoRow
import dev.phonelink.companion.photos.buildMediaStoreSelection
import dev.phonelink.companion.photos.compressToThumbnailBudget
import dev.phonelink.companion.photos.paginatePhotoRows
import dev.phonelink.companion.photos.parsePhotoId
import dev.phonelink.companion.protocol.Phase2Plan3Limits
import dev.phonelink.companion.protocol.PhotoItemPayload
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PhotoRepositoryTest {

    @Test
    fun photoCursorRoundTripAndZeroValues() {
        val formatted = PhotoCursor.format(dateAddedSec = 1733068000L, id = 42L)
        assertEquals("1733068000:42", formatted)
        assertEquals(ParsedCursor(1733068000L, 42L), PhotoCursor.parse(formatted))

        val zeroFormatted = PhotoCursor.format(dateAddedSec = 0L, id = 0L)
        assertEquals("0:0", zeroFormatted)
        assertEquals(ParsedCursor(0L, 0L), PhotoCursor.parse(zeroFormatted))

        val maxFormatted = PhotoCursor.format(dateAddedSec = Long.MAX_VALUE, id = Long.MAX_VALUE)
        assertEquals(ParsedCursor(Long.MAX_VALUE, Long.MAX_VALUE), PhotoCursor.parse(maxFormatted))
    }

    @Test(expected = IllegalArgumentException::class)
    fun photoCursorFormatRejectsNegativeDate() {
        PhotoCursor.format(-1L, 10L)
    }

    @Test(expected = IllegalArgumentException::class)
    fun photoCursorFormatRejectsNegativeId() {
        PhotoCursor.format(10L, -1L)
    }

    @Test
    fun photoCursorParseRejectsMalformedInputs() {
        val invalid = listOf(
            "",
            " ",
            "123",
            "123:",
            ":456",
            ":",
            "123:456:789",
            "-1:42",
            "42:-1",
            "+1:42",
            "1:+42",
            " 123:456",
            "123:456 ",
            "123 :456",
            "123: 456",
            "123:456\n",
            "abc:456",
            "123:def",
            "9223372036854775808:1", // Long.MAX_VALUE + 1 overflow
            "1:9223372036854775808", // Long.MAX_VALUE + 1 overflow
            "١٢٣:٤٥٦", // non-ASCII Arabic-Indic digits
        )
        for (raw in invalid) {
            assertNull("Expected null for malformed cursor '$raw'", PhotoCursor.parse(raw))
        }
    }

    @Test
    fun buildMediaStoreSelectionUsesStrictKeysetTieBreakerForEqualTimestamps() {
        val (baseSelection, baseArgs) = buildMediaStoreSelection(null)
        assertTrue(baseSelection.contains("is_pending"))
        assertTrue(baseSelection.contains("is_trashed"))
        assertEquals(0, baseArgs.size)

        val cursor = ParsedCursor(dateAddedSec = 1733068000L, id = 50L)
        val (pagedSelection, pagedArgs) = buildMediaStoreSelection(cursor)
        assertTrue(pagedSelection.contains("< ?"))
        assertTrue(pagedSelection.contains("= ?"))
        assertArrayEquals(arrayOf("1733068000", "1733068000", "50"), pagedArgs)
    }

    @Test
    fun paginatePhotoRowsPreservesEqualTimestampOrderingAndComputesNextCursor() {
        val rows = listOf(
            sampleRow(id = 103L, dateAddedSec = 2000L),
            sampleRow(id = 102L, dateAddedSec = 2000L),
            sampleRow(id = 101L, dateAddedSec = 2000L),
        )

        val firstPage = paginatePhotoRows(rows, limit = 2, partialAccess = true)
        assertTrue(firstPage.permissionGranted)
        assertTrue(firstPage.partialAccess)
        assertTrue(firstPage.hasMore)
        assertEquals(listOf("103", "102"), firstPage.photos.map { it.photoId })
        assertEquals("2000:102", firstPage.nextCursor)

        val parsed = PhotoCursor.parse(firstPage.nextCursor)
        assertNotNull(parsed)
        assertEquals(ParsedCursor(2000L, 102L), parsed)

        val lastPage = paginatePhotoRows(rows.drop(2), limit = 2, partialAccess = false)
        assertTrue(lastPage.permissionGranted)
        assertFalse(lastPage.partialAccess)
        assertFalse(lastPage.hasMore)
        assertEquals(listOf("101"), lastPage.photos.map { it.photoId })
        assertEquals("", lastPage.nextCursor)
    }

    @Test
    fun compressToThumbnailBudgetStepsQualityThenScaleUntilWithinLimit() {
        val maxBytes = Phase2Plan3Limits.THUMB_MAX_BYTES
        val attempts = mutableListOf<Pair<Int, Int>>()

        val result = compressToThumbnailBudget(maxBytes = maxBytes) { quality, scalePercent ->
            attempts.add(quality to scalePercent)
            val simulatedSize = if (scalePercent <= 75 && quality <= 55) {
                maxBytes - 1024
            } else {
                maxBytes + 8192
            }
            ByteArray(simulatedSize) { 1 }
        }

        assertNotNull(result)
        assertTrue(result!!.size <= maxBytes)
        assertEquals(85 to 100, attempts.first())
        assertTrue(attempts.any { it.second == 100 && it.first == 30 })
        assertEquals(55 to 75, attempts.last())
    }

    @Test
    fun compressToThumbnailBudgetReturnsNullWhenAllAttemptsOversizedOrEmpty() {
        val oversized = compressToThumbnailBudget(maxBytes = 49_152) { _, _ ->
            ByteArray(50_000)
        }
        assertNull(oversized)

        val empty = compressToThumbnailBudget(maxBytes = 49_152) { _, _ ->
            ByteArray(0)
        }
        assertNull(empty)

        val nulls = compressToThumbnailBudget(maxBytes = 49_152) { _, _ ->
            null
        }
        assertNull(nulls)
    }

    @Test
    fun compressToThumbnailBudgetAcceptsExactBudgetBoundary() {
        val result = compressToThumbnailBudget(maxBytes = Phase2Plan3Limits.THUMB_MAX_BYTES) { _, _ ->
            ByteArray(Phase2Plan3Limits.THUMB_MAX_BYTES) { 7 }
        }
        assertNotNull(result)
        assertEquals(Phase2Plan3Limits.THUMB_MAX_BYTES, result!!.size)
    }

    @Test
    fun parsePhotoIdAcceptsOnlyNonNegativeAsciiDigits() {
        assertEquals(0L, parsePhotoId("0"))
        assertEquals(42L, parsePhotoId("42"))
        assertEquals(Long.MAX_VALUE, parsePhotoId(Long.MAX_VALUE.toString()))
        assertNull(parsePhotoId(""))
        assertNull(parsePhotoId("-1"))
        assertNull(parsePhotoId("+1"))
        assertNull(parsePhotoId(" 42"))
        assertNull(parsePhotoId("42 "))
        assertNull(parsePhotoId("42a"))
        assertNull(parsePhotoId("9223372036854775808"))
    }

    private fun sampleRow(id: Long, dateAddedSec: Long): PhotoRow = PhotoRow(
        id = id,
        dateAddedSec = dateAddedSec,
        item = PhotoItemPayload(
            photoId = id.toString(),
            filename = "IMG_$id.jpg",
            mimeType = "image/jpeg",
            sizeBytes = 1024L,
            width = 1920,
            height = 1080,
            dateTakenMs = dateAddedSec * 1000L,
        ),
    )
}
