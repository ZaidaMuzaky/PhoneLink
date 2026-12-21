package dev.phonelink.companion.screen

import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.view.Surface

object ScreenEncoderConfig {
    const val MIME_AVC = "video/avc"
    const val ALIGNMENT = 16
    const val MIN_DIMENSION = 160
    const val DEFAULT_I_FRAME_INTERVAL_SEC = 2
    const val DEFAULT_REPEAT_PREVIOUS_FRAME_AFTER_US = 100_000L

    fun computeVideoSize(
        displayWidth: Int,
        displayHeight: Int,
        maxSize: Int,
    ): Pair<Int, Int> {
        require(displayWidth > 0) { "displayWidth must be > 0, got $displayWidth" }
        require(displayHeight > 0) { "displayHeight must be > 0, got $displayHeight" }
        require(maxSize > 0) { "maxSize must be > 0, got $maxSize" }

        val longestEdge = maxOf(displayWidth, displayHeight)
        val scale = minOf(1.0, maxSize.toDouble() / longestEdge.toDouble())
        val maxAllowed = maxOf(MIN_DIMENSION, (maxSize / ALIGNMENT) * ALIGNMENT)
        val maxW = maxOf(MIN_DIMENSION, (displayWidth / ALIGNMENT) * ALIGNMENT)
        val maxH = maxOf(MIN_DIMENSION, (displayHeight / ALIGNMENT) * ALIGNMENT)

        val alignedW = alignAndClamp(displayWidth * scale, minOf(maxAllowed, maxW))
        val alignedH = alignAndClamp(displayHeight * scale, minOf(maxAllowed, maxH))
        return alignedW to alignedH
    }

    fun rotationToDegrees(surfaceRotation: Int): Int = when (surfaceRotation) {
        Surface.ROTATION_0 -> 0
        Surface.ROTATION_90 -> 90
        Surface.ROTATION_180 -> 180
        Surface.ROTATION_270 -> 270
        else -> 0
    }

    fun selectAvcLevel(width: Int, height: Int, fps: Int): Int {
        val macroblocks = ((width + 15) / 16) * ((height + 15) / 16)
        val mbps = macroblocks.toLong() * fps.toLong()
        return when {
            macroblocks <= 3_600 && mbps <= 108_000L -> MediaCodecInfo.CodecProfileLevel.AVCLevel31
            macroblocks <= 5_120 && mbps <= 216_000L -> MediaCodecInfo.CodecProfileLevel.AVCLevel32
            macroblocks <= 8_192 && mbps <= 245_760L -> MediaCodecInfo.CodecProfileLevel.AVCLevel4
            macroblocks <= 8_704 && mbps <= 491_520L -> MediaCodecInfo.CodecProfileLevel.AVCLevel42
            else -> MediaCodecInfo.CodecProfileLevel.AVCLevel51
        }
    }

    fun buildVideoFormat(
        width: Int,
        height: Int,
        fps: Int,
        bitrateBps: Int,
        profile: Int = MediaCodecInfo.CodecProfileLevel.AVCProfileConstrainedBaseline,
    ): MediaFormat = MediaFormat.createVideoFormat(MIME_AVC, width, height).apply {
        setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
        setInteger(MediaFormat.KEY_BIT_RATE, bitrateBps)
        setInteger(MediaFormat.KEY_FRAME_RATE, fps)
        setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, DEFAULT_I_FRAME_INTERVAL_SEC)
        setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)
        setInteger(MediaFormat.KEY_PROFILE, profile)
        setInteger(MediaFormat.KEY_LEVEL, selectAvcLevel(width, height, fps))
        setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, DEFAULT_REPEAT_PREVIOUS_FRAME_AFTER_US)
    }

    private fun alignAndClamp(raw: Double, upperBound: Int): Int {
        val rounded = ((raw + (ALIGNMENT / 2.0)) / ALIGNMENT.toDouble()).toInt() * ALIGNMENT
        return rounded.coerceIn(MIN_DIMENSION, upperBound)
    }
}
