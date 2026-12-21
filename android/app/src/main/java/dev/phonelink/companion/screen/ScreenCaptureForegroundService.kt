package dev.phonelink.companion.screen

import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.util.DisplayMetrics
import android.view.Display
import android.view.Surface
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.core.content.IntentCompat
import dev.phonelink.companion.MainActivity
import dev.phonelink.companion.R
import dev.phonelink.companion.net.MediaClient
import dev.phonelink.companion.protocol.MediaFrame
import dev.phonelink.companion.protocol.MediaFrameCodec
import dev.phonelink.companion.protocol.ScreenConfigPayload
import dev.phonelink.companion.security.IdentityStore
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong

class ScreenCaptureForegroundService : Service() {

    private lateinit var identityStore: IdentityStore
    private lateinit var notificationManager: NotificationManager
    private lateinit var displayManager: DisplayManager
    private lateinit var projectionManager: MediaProjectionManager

    private val sessionGeneration = AtomicLong(0L)
    private val pipelineLock = Any()

    private var encoderThread: HandlerThread? = null
    private var encoderHandler: Handler? = null
    private var activeDrainRunning: AtomicBoolean? = null
    private var drainThread: Thread? = null

    private var mediaClient: MediaClient? = null
    private var mediaProjection: MediaProjection? = null
    private var projectionCallback: MediaProjection.Callback? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var mediaCodec: MediaCodec? = null
    private var inputSurface: Surface? = null
    private var displayListener: DisplayManager.DisplayListener? = null

    private var activeMaxSize: Int = ScreenCaptureActivity.DEFAULT_MAX_SIZE
    private var activeFps: Int = ScreenCaptureActivity.DEFAULT_FPS
    private var activeBitrateBps: Int = ScreenCaptureActivity.DEFAULT_BITRATE_BPS
    private var currentWidth: Int = 0
    private var currentHeight: Int = 0
    private var currentRotation: Int = 0
    private var currentDpi: Int = 320

    override fun onCreate() {
        super.onCreate()
        identityStore = IdentityStore(applicationContext)
        notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        displayManager = getSystemService(Context.DISPLAY_SERVICE) as DisplayManager
        projectionManager = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                val reason = intent.getStringExtra(EXTRA_STOP_REASON) ?: "user_stopped"
                val hadActiveSession = synchronized(pipelineLock) {
                    mediaProjection != null || mediaClient != null || mediaCodec != null || encoderThread != null
                }
                teardownAndStop(reason = reason, emitStopped = hadActiveSession, stopService = true)
                return START_NOT_STICKY
            }

            ACTION_START -> {
                // Android 14/15 requires FGS promotion with MEDIA_PROJECTION type before getMediaProjection().
                promoteToForeground("Mirroring screen to desktop")

                val resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED)
                val resultData = IntentCompat.getParcelableExtra(
                    intent,
                    EXTRA_RESULT_DATA,
                    Intent::class.java,
                )
                if (resultCode != Activity.RESULT_OK || resultData == null) {
                    teardownAndStop(reason = "permission_denied", emitStopped = true, stopService = true)
                    return START_NOT_STICKY
                }

                val maxSize = intent.getIntExtra(
                    ScreenCaptureActivity.EXTRA_MAX_SIZE,
                    ScreenCaptureActivity.DEFAULT_MAX_SIZE,
                )
                val fps = intent.getIntExtra(
                    ScreenCaptureActivity.EXTRA_FPS,
                    ScreenCaptureActivity.DEFAULT_FPS,
                )
                val bitrateBps = intent.getIntExtra(
                    ScreenCaptureActivity.EXTRA_BITRATE_BPS,
                    ScreenCaptureActivity.DEFAULT_BITRATE_BPS,
                )

                val generation = sessionGeneration.incrementAndGet()
                teardownResourcesOnly()

                val thread = HandlerThread("phonelink-screen-encoder").apply { start() }
                val handler = Handler(thread.looper)
                synchronized(pipelineLock) {
                    encoderThread = thread
                    encoderHandler = handler
                    activeMaxSize = maxSize
                    activeFps = fps
                    activeBitrateBps = bitrateBps
                }

                handler.post {
                    startCapturePipeline(
                        generation = generation,
                        resultCode = resultCode,
                        resultData = resultData,
                        handler = handler,
                    )
                }
                return START_NOT_STICKY
            }

            else -> {
                stopSelf()
                return START_NOT_STICKY
            }
        }
    }

    override fun onDestroy() {
        val hadActiveSession = synchronized(pipelineLock) {
            mediaProjection != null || mediaClient != null || mediaCodec != null || encoderThread != null
        }
        teardownAndStop(
            reason = "projection_stopped",
            emitStopped = hadActiveSession,
            stopService = false,
        )
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun startCapturePipeline(
        generation: Long,
        resultCode: Int,
        resultData: Intent,
        handler: Handler,
    ) {
        if (generation != sessionGeneration.get()) return

        val client = MediaClient(
            identityStore = identityStore,
            onKeyframeNeeded = { requestSyncFrame() },
            onError = {
                teardownAndStop(
                    reason = "disconnected",
                    emitStopped = true,
                    stopService = true,
                    expectedGeneration = generation,
                )
            },
        )
        val connectResult = client.connect()
        if (connectResult.isFailure) {
            client.close()
            teardownAndStop(
                reason = "disconnected",
                emitStopped = true,
                stopService = true,
                expectedGeneration = generation,
            )
            return
        }
        if (generation != sessionGeneration.get()) {
            client.close()
            return
        }

        val projection = runCatching {
            projectionManager.getMediaProjection(resultCode, resultData)
        }.getOrNull()
        if (projection == null) {
            client.close()
            teardownAndStop(
                reason = "projection_stopped",
                emitStopped = true,
                stopService = true,
                expectedGeneration = generation,
            )
            return
        }

        val callback = object : MediaProjection.Callback() {
            override fun onStop() {
                teardownAndStop(
                    reason = "projection_stopped",
                    emitStopped = true,
                    stopService = true,
                    expectedGeneration = generation,
                )
            }
        }
        projection.registerCallback(callback, handler)

        val metrics = queryDisplayMetrics()
        val (encW, encH) = ScreenEncoderConfig.computeVideoSize(
            metrics.width,
            metrics.height,
            activeMaxSize,
        )
        val codecPair = createAndStartEncoder(encW, encH, activeFps, activeBitrateBps)
        if (codecPair == null) {
            runCatching { projection.unregisterCallback(callback) }
            runCatching { projection.stop() }
            client.close()
            teardownAndStop(
                reason = "encoder_error",
                emitStopped = true,
                stopService = true,
                expectedGeneration = generation,
            )
            return
        }
        val (codec, surface) = codecPair

        val display = runCatching {
            projection.createVirtualDisplay(
                VIRTUAL_DISPLAY_NAME,
                encW,
                encH,
                metrics.densityDpi,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                surface,
                null,
                handler,
            )
        }.getOrNull()
        if (display == null) {
            releaseCodecAndSurface(codec, surface)
            runCatching { projection.unregisterCallback(callback) }
            runCatching { projection.stop() }
            client.close()
            teardownAndStop(
                reason = "encoder_error",
                emitStopped = true,
                stopService = true,
                expectedGeneration = generation,
            )
            return
        }

        val listener = object : DisplayManager.DisplayListener {
            override fun onDisplayAdded(displayId: Int) = Unit
            override fun onDisplayRemoved(displayId: Int) = Unit
            override fun onDisplayChanged(displayId: Int) {
                if (displayId == Display.DEFAULT_DISPLAY && generation == sessionGeneration.get()) {
                    reconfigureIfNeeded(generation)
                }
            }
        }
        displayManager.registerDisplayListener(listener, handler)

        synchronized(pipelineLock) {
            if (generation != sessionGeneration.get()) {
                runCatching { displayManager.unregisterDisplayListener(listener) }
                runCatching { display.release() }
                releaseCodecAndSurface(codec, surface)
                runCatching { projection.unregisterCallback(callback) }
                runCatching { projection.stop() }
                client.close()
                return
            }
            mediaClient = client
            mediaProjection = projection
            projectionCallback = callback
            virtualDisplay = display
            mediaCodec = codec
            inputSurface = surface
            displayListener = listener
            currentWidth = encW
            currentHeight = encH
            currentRotation = metrics.rotationDegrees
            currentDpi = metrics.densityDpi
        }

        ScreenSessionBridge.registerActiveCallbacks(
            onKeyframeRequest = { requestSyncFrame() },
            onStopRequest = { reason ->
                teardownAndStop(
                    reason = reason,
                    emitStopped = true,
                    stopService = true,
                    expectedGeneration = generation,
                )
            },
        )
        startDrainLoop(generation, codec, client)
        if (generation == sessionGeneration.get()) {
            ScreenSessionBridge.emitConfig(
                ScreenConfigPayload(
                    active = true,
                    width = encW,
                    height = encH,
                    rotation = metrics.rotationDegrees,
                    accessibilityEnabled = false,
                    state = "streaming",
                    reason = "",
                ),
            )
        }
    }

    private fun reconfigureIfNeeded(generation: Long) {
        val metrics = queryDisplayMetrics()
        val (newW, newH) = ScreenEncoderConfig.computeVideoSize(
            metrics.width,
            metrics.height,
            activeMaxSize,
        )
        val newRotation = metrics.rotationDegrees
        val newDpi = metrics.densityDpi

        val display: VirtualDisplay
        val oldCodec: MediaCodec?
        val oldSurface: Surface?
        val client: MediaClient

        synchronized(pipelineLock) {
            if (generation != sessionGeneration.get()) return
            if (newW == currentWidth && newH == currentHeight && newRotation == currentRotation) {
                return
            }
            display = virtualDisplay ?: return
            client = mediaClient ?: return
            oldCodec = mediaCodec
            oldSurface = inputSurface
            mediaCodec = null
            inputSurface = null
        }

        stopDrainLoop()
        runCatching { display.setSurface(null) }
        releaseCodecAndSurface(oldCodec, oldSurface)

        val codecPair = createAndStartEncoder(newW, newH, activeFps, activeBitrateBps)
        if (codecPair == null) {
            teardownAndStop(
                reason = "encoder_error",
                emitStopped = true,
                stopService = true,
                expectedGeneration = generation,
            )
            return
        }
        val (newCodec, newSurface) = codecPair

        runCatching {
            display.resize(newW, newH, newDpi)
            display.setSurface(newSurface)
        }.onFailure {
            releaseCodecAndSurface(newCodec, newSurface)
            teardownAndStop(
                reason = "encoder_error",
                emitStopped = true,
                stopService = true,
                expectedGeneration = generation,
            )
            return
        }

        synchronized(pipelineLock) {
            if (generation != sessionGeneration.get()) {
                releaseCodecAndSurface(newCodec, newSurface)
                return
            }
            mediaCodec = newCodec
            inputSurface = newSurface
            currentWidth = newW
            currentHeight = newH
            currentRotation = newRotation
            currentDpi = newDpi
        }

        startDrainLoop(generation, newCodec, client)
        if (generation == sessionGeneration.get()) {
            ScreenSessionBridge.emitConfig(
                ScreenConfigPayload(
                    active = true,
                    width = newW,
                    height = newH,
                    rotation = newRotation,
                    accessibilityEnabled = false,
                    state = "streaming",
                    reason = "",
                ),
            )
        }
    }

    private fun createAndStartEncoder(
        width: Int,
        height: Int,
        fps: Int,
        bitrateBps: Int,
    ): Pair<MediaCodec, Surface>? {
        val profiles = intArrayOf(
            MediaCodecInfo.CodecProfileLevel.AVCProfileConstrainedBaseline,
            MediaCodecInfo.CodecProfileLevel.AVCProfileBaseline,
        )
        for (profile in profiles) {
            var codec: MediaCodec? = null
            var surface: Surface? = null
            try {
                val created = MediaCodec.createEncoderByType(ScreenEncoderConfig.MIME_AVC)
                codec = created
                val format = ScreenEncoderConfig.buildVideoFormat(
                    width = width,
                    height = height,
                    fps = fps,
                    bitrateBps = bitrateBps,
                    profile = profile,
                )
                created.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                val createdSurface = created.createInputSurface()
                surface = createdSurface
                created.start()
                return created to createdSurface
            } catch (_: Exception) {
                releaseCodecAndSurface(codec, surface)
            }
        }
        return null
    }

    private fun startDrainLoop(generation: Long, codec: MediaCodec, client: MediaClient) {
        val loopRunning = AtomicBoolean(true)
        val thread = Thread(
            {
                val bufferInfo = MediaCodec.BufferInfo()
                try {
                    while (loopRunning.get() && generation == sessionGeneration.get()) {
                        val outputIndex = codec.dequeueOutputBuffer(bufferInfo, DEQUEUE_TIMEOUT_US)
                        when {
                            outputIndex == MediaCodec.INFO_TRY_AGAIN_LATER -> Unit
                            outputIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> Unit
                            outputIndex >= 0 -> {
                                var endOfStream = false
                                try {
                                    if ((bufferInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                                        endOfStream = true
                                    } else if (bufferInfo.size > 0) {
                                        val outputBuffer = codec.getOutputBuffer(outputIndex)
                                        if (outputBuffer != null) {
                                            outputBuffer.position(bufferInfo.offset)
                                            outputBuffer.limit(bufferInfo.offset + bufferInfo.size)
                                            val bytes = ByteArray(bufferInfo.size)
                                            outputBuffer.get(bytes)

                                            var frameFlags = 0
                                            if ((bufferInfo.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                                                frameFlags = frameFlags or MediaFrameCodec.FLAG_CONFIG
                                            }
                                            if ((bufferInfo.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0) {
                                                frameFlags = frameFlags or MediaFrameCodec.FLAG_KEYFRAME
                                            }

                                            client.enqueue(
                                                MediaFrame(
                                                    flags = frameFlags,
                                                    ptsUs = bufferInfo.presentationTimeUs.coerceAtLeast(0L),
                                                    data = bytes,
                                                ),
                                            )
                                        }
                                    }
                                } finally {
                                    runCatching { codec.releaseOutputBuffer(outputIndex, false) }
                                }
                                if (endOfStream) break
                            }
                        }
                    }
                } catch (_: IllegalStateException) {
                    // Codec stopped or released during teardown/reconfigure.
                }
            },
            "phonelink-screen-drain",
        ).apply {
            isDaemon = true
        }

        val previousFlag: AtomicBoolean?
        val previousThread: Thread?
        synchronized(pipelineLock) {
            if (generation != sessionGeneration.get()) return
            previousFlag = activeDrainRunning
            previousThread = drainThread
            activeDrainRunning = loopRunning
            drainThread = thread
        }

        previousFlag?.set(false)
        if (previousThread != null && Thread.currentThread() !== previousThread) {
            runCatching { previousThread.join(DRAIN_JOIN_TIMEOUT_MS) }
        }
        if (loopRunning.get() && generation == sessionGeneration.get()) {
            thread.start()
        } else {
            synchronized(pipelineLock) {
                if (activeDrainRunning === loopRunning) {
                    activeDrainRunning = null
                }
                if (drainThread === thread) {
                    drainThread = null
                }
            }
        }
    }

    private fun stopDrainLoop() {
        val flag: AtomicBoolean?
        val thread: Thread?
        synchronized(pipelineLock) {
            flag = activeDrainRunning
            thread = drainThread
            activeDrainRunning = null
            drainThread = null
        }
        flag?.set(false)
        if (thread != null && Thread.currentThread() !== thread) {
            runCatching { thread.join(DRAIN_JOIN_TIMEOUT_MS) }
        }
    }

    private fun requestSyncFrame() {
        val codec = synchronized(pipelineLock) { mediaCodec } ?: return
        runCatching {
            val params = Bundle().apply {
                putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0)
            }
            codec.setParameters(params)
        }
    }

    private fun teardownAndStop(
        reason: String,
        emitStopped: Boolean,
        stopService: Boolean,
        expectedGeneration: Long? = null,
    ) {
        if (expectedGeneration != null) {
            if (!sessionGeneration.compareAndSet(expectedGeneration, expectedGeneration + 1L)) {
                return
            }
        } else {
            sessionGeneration.incrementAndGet()
        }
        teardownResourcesOnly()
        if (emitStopped) {
            ScreenSessionBridge.emitStopped(reason)
        }
        if (stopService) {
            runCatching { stopForeground(STOP_FOREGROUND_REMOVE) }
            runCatching { stopSelf() }
        }
    }

    private fun teardownResourcesOnly() {
        ScreenSessionBridge.clearActiveCallbacks()
        stopDrainLoop()

        val listener: DisplayManager.DisplayListener?
        val display: VirtualDisplay?
        val codec: MediaCodec?
        val surface: Surface?
        val projection: MediaProjection?
        val callback: MediaProjection.Callback?
        val client: MediaClient?
        val thread: HandlerThread?

        synchronized(pipelineLock) {
            listener = displayListener
            display = virtualDisplay
            codec = mediaCodec
            surface = inputSurface
            projection = mediaProjection
            callback = projectionCallback
            client = mediaClient
            thread = encoderThread

            displayListener = null
            virtualDisplay = null
            mediaCodec = null
            inputSurface = null
            mediaProjection = null
            projectionCallback = null
            mediaClient = null
            encoderHandler = null
            encoderThread = null
            currentWidth = 0
            currentHeight = 0
            currentRotation = 0
        }

        if (listener != null) {
            runCatching { displayManager.unregisterDisplayListener(listener) }
        }
        if (display != null) {
            runCatching { display.setSurface(null) }
            runCatching { display.release() }
        }
        releaseCodecAndSurface(codec, surface)
        if (projection != null) {
            if (callback != null) {
                runCatching { projection.unregisterCallback(callback) }
            }
            runCatching { projection.stop() }
        }
        client?.close()
        thread?.quitSafely()
    }

    private fun releaseCodecAndSurface(codec: MediaCodec?, surface: Surface?) {
        if (codec != null) {
            runCatching { codec.stop() }
            runCatching { codec.release() }
        }
        if (surface != null) {
            runCatching { surface.release() }
        }
    }

    @Suppress("DEPRECATION")
    private fun queryDisplayMetrics(): DisplaySnapshot {
        val display = displayManager.getDisplay(Display.DEFAULT_DISPLAY)
            ?: return DisplaySnapshot(width = 1080, height = 1920, rotationDegrees = 0, densityDpi = 320)
        val metrics = DisplayMetrics()
        display.getRealMetrics(metrics)
        return DisplaySnapshot(
            width = metrics.widthPixels.coerceAtLeast(160),
            height = metrics.heightPixels.coerceAtLeast(160),
            rotationDegrees = ScreenEncoderConfig.rotationToDegrees(display.rotation),
            densityDpi = metrics.densityDpi.coerceAtLeast(160),
        )
    }

    private fun createNotificationChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "PhoneLink Screen Mirroring",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Active while mirroring your phone screen to your paired desktop"
            setShowBadge(false)
        }
        notificationManager.createNotificationChannel(channel)
    }

    private fun promoteToForeground(statusText: String) {
        ServiceCompat.startForeground(
            this,
            NOTIF_ID,
            buildNotification(statusText),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION,
        )
    }

    private fun buildNotification(statusText: String): Notification {
        val launchIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val contentIntent = PendingIntent.getActivity(
            this,
            0,
            launchIntent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val stopIntent = Intent(this, ScreenCaptureForegroundService::class.java).apply {
            action = ACTION_STOP
            putExtra(EXTRA_STOP_REASON, "user_stopped")
        }
        val stopPendingIntent = PendingIntent.getService(
            this,
            1,
            stopIntent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.presence_video_online)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(statusText)
            .setContentIntent(contentIntent)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Stop", stopPendingIntent)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .build()
    }

    private data class DisplaySnapshot(
        val width: Int,
        val height: Int,
        val rotationDegrees: Int,
        val densityDpi: Int,
    )

    companion object {
        const val ACTION_START = "dev.phonelink.companion.action.SCREEN_START"
        const val ACTION_STOP = "dev.phonelink.companion.action.SCREEN_STOP"

        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"
        const val EXTRA_STOP_REASON = "stop_reason"

        const val CHANNEL_ID = "phonelink_screen_capture"
        const val NOTIF_ID = 1002

        private const val VIRTUAL_DISPLAY_NAME = "PhoneLinkScreen"
        private const val DEQUEUE_TIMEOUT_US = 25_000L
        private const val DRAIN_JOIN_TIMEOUT_MS = 1_000L

        fun startCapture(
            context: Context,
            resultCode: Int,
            resultData: Intent,
            maxSize: Int = ScreenCaptureActivity.DEFAULT_MAX_SIZE,
            fps: Int = ScreenCaptureActivity.DEFAULT_FPS,
            bitrateBps: Int = ScreenCaptureActivity.DEFAULT_BITRATE_BPS,
        ) {
            val intent = Intent(context, ScreenCaptureForegroundService::class.java).apply {
                action = ACTION_START
                putExtra(EXTRA_RESULT_CODE, resultCode)
                putExtra(EXTRA_RESULT_DATA, resultData)
                putExtra(ScreenCaptureActivity.EXTRA_MAX_SIZE, maxSize)
                putExtra(ScreenCaptureActivity.EXTRA_FPS, fps)
                putExtra(ScreenCaptureActivity.EXTRA_BITRATE_BPS, bitrateBps)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun stopCapture(context: Context, reason: String = "user_stopped") {
            val intent = Intent(context, ScreenCaptureForegroundService::class.java).apply {
                action = ACTION_STOP
                putExtra(EXTRA_STOP_REASON, reason)
            }
            runCatching { context.startService(intent) }
        }
    }
}
