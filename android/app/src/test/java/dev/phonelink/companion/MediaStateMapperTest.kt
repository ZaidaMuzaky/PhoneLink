package dev.phonelink.companion

import android.media.session.PlaybackState
import dev.phonelink.companion.media.MediaSessionCandidate
import dev.phonelink.companion.media.MediaStateMapper
import dev.phonelink.companion.protocol.MediaMetadataPayload
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaStateMapperTest {

    private fun candidate(
        packageName: String = "com.spotify.music",
        appName: String = "Spotify",
        title: String = "Track",
        artist: String = "Artist",
        album: String = "Album",
        playbackStateCode: Int = PlaybackState.STATE_NONE,
        actionsBitmask: Long = 0L,
    ) = MediaSessionCandidate(
        packageName = packageName,
        appName = appName,
        title = title,
        artist = artist,
        album = album,
        playbackStateCode = playbackStateCode,
        actionsBitmask = actionsBitmask,
    )

    @Test
    fun mapPlaybackStateHandlesAllAndroidStates() {
        assertEquals("playing", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_PLAYING))
        assertEquals("paused", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_PAUSED))
        assertEquals("stopped", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_STOPPED))
        assertEquals("buffering", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_BUFFERING))
        assertEquals("buffering", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_CONNECTING))
        assertEquals("buffering", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_FAST_FORWARDING))
        assertEquals("buffering", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_REWINDING))
        assertEquals("buffering", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_SKIPPING_TO_NEXT))
        assertEquals("buffering", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_SKIPPING_TO_PREVIOUS))
        assertEquals("none", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_NONE))
        assertEquals("none", MediaStateMapper.mapPlaybackState(PlaybackState.STATE_ERROR))
    }

    @Test
    fun extractCapabilitiesDecodesTransportBitmask() {
        assertEquals(Triple(false, false, false), MediaStateMapper.extractCapabilities(0L))
        assertEquals(Triple(true, false, false), MediaStateMapper.extractCapabilities(PlaybackState.ACTION_PLAY))
        assertEquals(Triple(true, false, false), MediaStateMapper.extractCapabilities(PlaybackState.ACTION_PAUSE))
        assertEquals(Triple(true, false, false), MediaStateMapper.extractCapabilities(PlaybackState.ACTION_PLAY_PAUSE))
        assertEquals(Triple(false, true, false), MediaStateMapper.extractCapabilities(PlaybackState.ACTION_SKIP_TO_NEXT))
        assertEquals(Triple(false, false, true), MediaStateMapper.extractCapabilities(PlaybackState.ACTION_SKIP_TO_PREVIOUS))

        val all = PlaybackState.ACTION_PLAY_PAUSE or
            PlaybackState.ACTION_SKIP_TO_NEXT or
            PlaybackState.ACTION_SKIP_TO_PREVIOUS
        assertEquals(Triple(true, true, true), MediaStateMapper.extractCapabilities(all))
    }

    @Test
    fun selectBestSessionReturnsInactiveWhenEmptyOrAllBlank() {
        assertEquals(MediaMetadataPayload.INACTIVE, MediaStateMapper.selectBestSession(emptyList()))
        assertEquals(
            MediaMetadataPayload.INACTIVE,
            MediaStateMapper.selectBestSession(
                listOf(candidate(packageName = "", title = "   ", playbackStateCode = PlaybackState.STATE_PLAYING)),
            ),
        )
    }

    @Test
    fun selectBestSessionFollowsPriorityPlayingOverBufferingOverPausedOverFallback() {
        val stopped = candidate(
            packageName = "com.stopped",
            title = "Stopped Song",
            playbackStateCode = PlaybackState.STATE_STOPPED,
        )
        val paused = candidate(
            packageName = "com.paused",
            title = "Paused Song",
            playbackStateCode = PlaybackState.STATE_PAUSED,
        )
        val buffering = candidate(
            packageName = "com.buffering",
            title = "Buffering Song",
            playbackStateCode = PlaybackState.STATE_BUFFERING,
        )
        val connecting = candidate(
            packageName = "com.connecting",
            title = "Connecting Song",
            playbackStateCode = PlaybackState.STATE_CONNECTING,
        )
        val playing = candidate(
            packageName = "com.spotify.music",
            appName = "Spotify",
            title = "夜に駆ける",
            artist = "YOASOBI",
            album = "THE BOOK",
            playbackStateCode = PlaybackState.STATE_PLAYING,
            actionsBitmask = PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_SKIP_TO_NEXT,
        )

        val pickedPlaying = MediaStateMapper.selectBestSession(listOf(stopped, paused, buffering, playing))
        assertTrue(pickedPlaying.active)
        assertEquals("com.spotify.music", pickedPlaying.packageName)
        assertEquals("Spotify", pickedPlaying.appName)
        assertEquals("夜に駆ける", pickedPlaying.title)
        assertEquals("YOASOBI", pickedPlaying.artist)
        assertEquals("THE BOOK", pickedPlaying.album)
        assertEquals("playing", pickedPlaying.playbackState)
        assertTrue(pickedPlaying.canPlayPause)
        assertTrue(pickedPlaying.canNext)
        assertFalse(pickedPlaying.canPrevious)

        val pickedBuffering = MediaStateMapper.selectBestSession(listOf(stopped, paused, buffering))
        assertEquals("com.buffering", pickedBuffering.packageName)
        assertEquals("buffering", pickedBuffering.playbackState)

        val pickedConnecting = MediaStateMapper.selectBestSession(listOf(stopped, paused, connecting))
        assertEquals("com.connecting", pickedConnecting.packageName)
        assertEquals("buffering", pickedConnecting.playbackState)

        val pickedPaused = MediaStateMapper.selectBestSession(listOf(stopped, paused))
        assertEquals("com.paused", pickedPaused.packageName)
        assertEquals("paused", pickedPaused.playbackState)

        val pickedFallback = MediaStateMapper.selectBestSession(listOf(stopped))
        assertTrue(pickedFallback.active)
        assertEquals("com.stopped", pickedFallback.packageName)
        assertEquals("stopped", pickedFallback.playbackState)
    }

    @Test
    fun resolveToggleActionMapsPlayPauseBasedOnCurrentPlaybackState() {
        assertEquals("pause", MediaStateMapper.resolveToggleAction("play_pause", "playing"))
        assertEquals("pause", MediaStateMapper.resolveToggleAction("play_pause", "buffering"))
        assertEquals("play", MediaStateMapper.resolveToggleAction("play_pause", "paused"))
        assertEquals("play", MediaStateMapper.resolveToggleAction("play_pause", "stopped"))
        assertEquals("play", MediaStateMapper.resolveToggleAction("play_pause", "none"))

        assertEquals("play", MediaStateMapper.resolveToggleAction("play", "playing"))
        assertEquals("pause", MediaStateMapper.resolveToggleAction("pause", "paused"))
        assertEquals("next", MediaStateMapper.resolveToggleAction("next", "playing"))
        assertEquals("previous", MediaStateMapper.resolveToggleAction("previous", "paused"))
    }
}
