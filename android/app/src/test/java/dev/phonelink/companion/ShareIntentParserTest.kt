package dev.phonelink.companion

import dev.phonelink.companion.transfer.ShareIntentParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareIntentParserTest {

    @Test
    fun actionSendExtractsSingleStreamUri() {
        val result = ShareIntentParser.extractStreamUris(
            action = "android.intent.action.SEND",
            singleStream = "content://media/external/images/media/42",
            multipleStreams = null,
            clipDataUris = null,
        )
        assertEquals(listOf("content://media/external/images/media/42"), result)
    }

    @Test
    fun actionSendFallsBackToClipData() {
        val result = ShareIntentParser.extractStreamUris(
            action = "android.intent.action.SEND",
            singleStream = null,
            multipleStreams = null,
            clipDataUris = listOf("content://com.android.providers.downloads/document/7"),
        )
        assertEquals(listOf("content://com.android.providers.downloads/document/7"), result)
    }

    @Test
    fun actionSendDeduplicatesAcrossStreamAndClipData() {
        val result = ShareIntentParser.extractStreamUris(
            action = "android.intent.action.SEND",
            singleStream = "content://media/1",
            multipleStreams = null,
            clipDataUris = listOf(
                "content://media/1",
                "file:///storage/emulated/0/Download/note.txt",
                "file:///storage/emulated/0/Download/note.txt",
            ),
        )
        assertEquals(
            listOf(
                "content://media/1",
                "file:///storage/emulated/0/Download/note.txt",
            ),
            result,
        )
    }

    @Test
    fun actionSendMultipleExtractsAndDeduplicates() {
        val result = ShareIntentParser.extractStreamUris(
            action = "android.intent.action.SEND_MULTIPLE",
            singleStream = null,
            multipleStreams = listOf(
                "content://media/1",
                "content://media/2",
                "content://media/1",
            ),
            clipDataUris = listOf(
                "content://media/2",
                "content://media/3",
            ),
        )
        assertEquals(
            listOf(
                "content://media/1",
                "content://media/2",
                "content://media/3",
            ),
            result,
        )
    }

    @Test
    fun actionSendMultipleFallsBackToClipData() {
        val result = ShareIntentParser.extractStreamUris(
            action = "android.intent.action.SEND_MULTIPLE",
            singleStream = null,
            multipleStreams = emptyList(),
            clipDataUris = listOf(
                "content://provider/a",
                "file:///tmp/b.bin",
            ),
        )
        assertEquals(
            listOf(
                "content://provider/a",
                "file:///tmp/b.bin",
            ),
            result,
        )
    }

    @Test
    fun filtersBlankAndUnsupportedSchemesAndTrims() {
        val result = ShareIntentParser.extractStreamUris(
            action = "android.intent.action.SEND_MULTIPLE",
            singleStream = null,
            multipleStreams = listOf(
                "",
                "   ",
                "http://example.com/file.png",
                "https://example.com/file.png",
                "ftp://example.com/file.png",
                "javascript:alert(1)",
                "not a uri",
                "content://",
                "file://",
                "  CONTENT://media/upper/1  ",
                "  File:///sdcard/report.pdf ",
                "content://media/lower/2",
            ),
            clipDataUris = listOf("https://evil.example/a"),
        )
        assertEquals(
            listOf(
                "CONTENT://media/upper/1",
                "File:///sdcard/report.pdf",
                "content://media/lower/2",
            ),
            result,
        )
    }

    @Test
    fun unsupportedOrNullActionReturnsEmptyList() {
        assertTrue(
            ShareIntentParser.extractStreamUris(
                action = null,
                singleStream = "content://media/1",
                multipleStreams = listOf("content://media/2"),
                clipDataUris = listOf("content://media/3"),
            ).isEmpty(),
        )
        assertTrue(
            ShareIntentParser.extractStreamUris(
                action = "android.intent.action.VIEW",
                singleStream = "content://media/1",
                multipleStreams = listOf("content://media/2"),
                clipDataUris = listOf("content://media/3"),
            ).isEmpty(),
        )
        assertTrue(
            ShareIntentParser.extractStreamUris(
                action = "",
                singleStream = "content://media/1",
                multipleStreams = null,
                clipDataUris = null,
            ).isEmpty(),
        )
    }

    @Test
    fun emptySupportedIntentReturnsEmptyList() {
        assertTrue(
            ShareIntentParser.extractStreamUris(
                action = "android.intent.action.SEND",
                singleStream = null,
                multipleStreams = null,
                clipDataUris = null,
            ).isEmpty(),
        )
        assertTrue(
            ShareIntentParser.extractStreamUris(
                action = "android.intent.action.SEND_MULTIPLE",
                singleStream = "   ",
                multipleStreams = emptyList(),
                clipDataUris = listOf("", "https://example.com/nope"),
            ).isEmpty(),
        )
    }
}
