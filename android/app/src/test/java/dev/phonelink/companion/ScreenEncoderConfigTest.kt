package dev.phonelink.companion

import android.view.Surface
import dev.phonelink.companion.net.MediaFrameQueue
import dev.phonelink.companion.protocol.MediaFrame
import dev.phonelink.companion.protocol.MediaFrameCodec
import dev.phonelink.companion.screen.ScreenEncoderConfig
import dev.phonelink.companion.screen.ScreenSessionBridge
import dev.phonelink.companion.screen.ScreenSessionEvent
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class ScreenEncoderConfigTest {

    @Test
    fun computeVideoSizePortraitAlignsAndPreservesAspect() {
        val (w, h) = ScreenEncoderConfig.computeVideoSize(1080, 2400, maxSize = 1080)
        assertEquals("width must be 16px aligned", 0, w % 16)
        assertEquals("height must be 16px aligned", 0, h % 16)
        assertTrue("width must be >= 160", w >= 160)
        assertTrue("height must be >= 160", h >= 160)
        assertTrue("longest edge must be <= maxSize", maxOf(w, h) <= 1080)
        assertTrue("portrait orientation preserved", h > w)

        val expectedRatio = 1080.0 / 2400.0
        val actualRatio = w.toDouble() / h.toDouble()
        assertEquals(expectedRatio, actualRatio, 0.02)
    }

    @Test
    fun computeVideoSizeLandscapeSymmetry() {
        val (pw, ph) = ScreenEncoderConfig.computeVideoSize(1080, 2400, maxSize = 720)
        val (lw, lh) = ScreenEncoderConfig.computeVideoSize(2400, 1080, maxSize = 720)
        assertEquals(pw, lh)
        assertEquals(ph, lw)
        assertEquals(720, lw)
        assertEquals(320, lh)
    }

    @Test
    fun computeVideoSizeNeverUpscales() {
        val (w, h) = ScreenEncoderConfig.computeVideoSize(480, 800, maxSize = 1080)
        assertEquals(480, w)
        assertEquals(800, h)

        val (w2, h2) = ScreenEncoderConfig.computeVideoSize(500, 900, maxSize = 1080)
        assertEquals(0, w2 % 16)
        assertEquals(0, h2 % 16)
        assertTrue("must not upscale width", w2 <= 500)
        assertTrue("must not upscale height", h2 <= 900)
    }

    @Test
    fun computeVideoSizeExactMultipleOf16MaxSize() {
        val (w, h) = ScreenEncoderConfig.computeVideoSize(1080, 2400, maxSize = 1280)
        assertEquals(576, w)
        assertEquals(1280, h)
    }

    @Test
    fun computeVideoSizeClampsMinimumTo160() {
        val (w, h) = ScreenEncoderConfig.computeVideoSize(80, 120, maxSize = 1080)
        assertEquals(160, w)
        assertEquals(160, h)

        val (w2, h2) = ScreenEncoderConfig.computeVideoSize(100, 200, maxSize = 1080)
        assertEquals(160, w2)
        assertEquals(192, h2)
    }

    @Test
    fun computeVideoSizeRejectsNonPositiveInputs() {
        val invalidCases = listOf(
            Triple(0, 1080, 720),
            Triple(1080, 0, 720),
            Triple(1080, 1920, 0),
            Triple(-100, 1920, 720),
        )
        for ((dw, dh, maxSize) in invalidCases) {
            try {
                ScreenEncoderConfig.computeVideoSize(dw, dh, maxSize)
                fail("Expected IllegalArgumentException for ($dw, $dh, $maxSize)")
            } catch (_: IllegalArgumentException) {
                // Expected
            }
        }
    }

    @Test
    fun rotationToDegreesMapsAllConstants() {
        assertEquals(0, ScreenEncoderConfig.rotationToDegrees(Surface.ROTATION_0))
        assertEquals(90, ScreenEncoderConfig.rotationToDegrees(Surface.ROTATION_90))
        assertEquals(180, ScreenEncoderConfig.rotationToDegrees(Surface.ROTATION_180))
        assertEquals(270, ScreenEncoderConfig.rotationToDegrees(Surface.ROTATION_270))
        assertEquals(0, ScreenEncoderConfig.rotationToDegrees(99))
    }

    @OptIn(ExperimentalCoroutinesApi::class)
    @Test
    fun screenSessionBridgeEmitsEventsAndCallbacks() = runTest {
        var keyframeCount = 0
        var stoppedReason: String? = null

        ScreenSessionBridge.registerActiveCallbacks(
            onKeyframeRequest = { keyframeCount += 1 },
            onStopRequest = { reason -> stoppedReason = reason },
        )
        ScreenSessionBridge.requestKeyframe()
        ScreenSessionBridge.requestStop("user_stopped")
        assertEquals(1, keyframeCount)
        assertEquals("user_stopped", stoppedReason)

        ScreenSessionBridge.clearActiveCallbacks()
        ScreenSessionBridge.requestKeyframe()
        assertEquals(1, keyframeCount)

        val stoppedDeferred = launch(start = CoroutineStart.UNDISPATCHED) {
            val event = ScreenSessionBridge.events.first()
            assertTrue(event is ScreenSessionEvent.Stopped)
            assertEquals("permission_denied", (event as ScreenSessionEvent.Stopped).reason)
        }
        ScreenSessionBridge.emitStopped("permission_denied")
        stoppedDeferred.join()
        assertFalse(ScreenSessionBridge.isStreaming.value)
    }

    @Test
    fun mediaFrameQueueDropsNonConfigAndPreservesConfigWhenFull() {
        val queue = MediaFrameQueue(capacity = 8)
        val config = MediaFrame(flags = MediaFrameCodec.FLAG_CONFIG, ptsUs = 0L, data = byteArrayOf(0, 0, 0, 1, 0x67))
        assertTrue(queue.enqueue(config).enqueued)
        for (i in 1..7) {
            val delta = MediaFrame(flags = 0, ptsUs = i * 33_000L, data = byteArrayOf(i.toByte()))
            val res = queue.enqueue(delta)
            assertTrue(res.enqueued)
            assertFalse(res.droppedNonConfig)
        }
        assertEquals(8, queue.size())

        val overflowDelta = MediaFrame(flags = 0, ptsUs = 300_000L, data = byteArrayOf(99))
        val overflowRes = queue.enqueue(overflowDelta)
        assertFalse(overflowRes.enqueued)
        assertTrue(overflowRes.droppedNonConfig)
        assertEquals(1, queue.size())
        assertEquals(config, queue.take())

        // Fill again with 1 config + 7 deltas, then push keyframe -> preserves config and queues keyframe.
        assertTrue(queue.enqueue(config).enqueued)
        for (i in 1..7) {
            assertTrue(queue.enqueue(MediaFrame(flags = 0, ptsUs = i.toLong(), data = byteArrayOf(i.toByte()))).enqueued)
        }
        val keyframe = MediaFrame(flags = MediaFrameCodec.FLAG_KEYFRAME, ptsUs = 999L, data = byteArrayOf(0x65))
        val kfRes = queue.enqueue(keyframe)
        assertTrue(kfRes.enqueued)
        assertTrue(kfRes.droppedNonConfig)
        assertEquals(2, queue.size())
        assertEquals(config, queue.take())
        assertEquals(keyframe, queue.take())
    }
}
