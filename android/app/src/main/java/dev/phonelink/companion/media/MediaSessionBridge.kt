package dev.phonelink.companion.media

import android.content.ComponentName
import android.content.Context
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Handler
import android.os.Looper
import dev.phonelink.companion.protocol.MediaActionPayload
import dev.phonelink.companion.protocol.MediaMetadataPayload
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

data class MediaSessionCandidate(
    val packageName: String,
    val appName: String,
    val title: String,
    val artist: String,
    val album: String,
    val playbackStateCode: Int,
    val actionsBitmask: Long,
)

object MediaStateMapper {

    fun mapPlaybackState(stateCode: Int): String = when (stateCode) {
        PlaybackState.STATE_PLAYING -> "playing"
        PlaybackState.STATE_PAUSED -> "paused"
        PlaybackState.STATE_STOPPED -> "stopped"
        PlaybackState.STATE_BUFFERING,
        PlaybackState.STATE_CONNECTING,
        PlaybackState.STATE_FAST_FORWARDING,
        PlaybackState.STATE_REWINDING,
        PlaybackState.STATE_SKIPPING_TO_NEXT,
        PlaybackState.STATE_SKIPPING_TO_PREVIOUS,
        -> "buffering"

        else -> "none"
    }

    fun extractCapabilities(actionsBitmask: Long): Triple<Boolean, Boolean, Boolean> {
        val canPlayPause = (actionsBitmask and (
            PlaybackState.ACTION_PLAY or
                PlaybackState.ACTION_PAUSE or
                PlaybackState.ACTION_PLAY_PAUSE
            )) != 0L
        val canNext = (actionsBitmask and PlaybackState.ACTION_SKIP_TO_NEXT) != 0L
        val canPrevious = (actionsBitmask and PlaybackState.ACTION_SKIP_TO_PREVIOUS) != 0L
        return Triple(canPlayPause, canNext, canPrevious)
    }

    fun selectBestSession(candidates: List<MediaSessionCandidate>): MediaMetadataPayload {
        val eligible = candidates.filter { it.title.isNotBlank() || it.packageName.isNotBlank() }
        if (eligible.isEmpty()) return MediaMetadataPayload.INACTIVE

        val best = eligible.firstOrNull { it.playbackStateCode == PlaybackState.STATE_PLAYING }
            ?: eligible.firstOrNull {
                it.playbackStateCode == PlaybackState.STATE_BUFFERING ||
                    it.playbackStateCode == PlaybackState.STATE_CONNECTING
            }
            ?: eligible.firstOrNull { it.playbackStateCode == PlaybackState.STATE_PAUSED }
            ?: eligible.first()

        val (canPlayPause, canNext, canPrevious) = extractCapabilities(best.actionsBitmask)
        return MediaMetadataPayload(
            active = true,
            packageName = best.packageName,
            appName = best.appName,
            title = best.title,
            artist = best.artist,
            album = best.album,
            playbackState = mapPlaybackState(best.playbackStateCode),
            canPlayPause = canPlayPause,
            canNext = canNext,
            canPrevious = canPrevious,
        )
    }

    fun resolveToggleAction(action: String, currentPlaybackState: String): String =
        if (action == "play_pause") {
            if (currentPlaybackState in setOf("playing", "buffering")) "pause" else "play"
        } else {
            action
        }
}

class MediaSessionBridge(
    private val context: Context,
    private val listenerComponent: ComponentName,
) {
    private val appContext = context.applicationContext
    private val mediaSessionManager =
        appContext.getSystemService(Context.MEDIA_SESSION_SERVICE) as? MediaSessionManager
    private val mainHandler = Handler(Looper.getMainLooper())

    private val lock = Any()
    private var started = false
    private var listenerRegistered = false
    private var currentControllers: List<MediaController> = emptyList()
    private val registeredCallbacks = mutableListOf<Pair<MediaController, MediaController.Callback>>()

    private val _mediaMetadata = MutableStateFlow(MediaMetadataPayload.INACTIVE)
    val mediaMetadata: StateFlow<MediaMetadataPayload> = _mediaMetadata.asStateFlow()

    private val activeSessionsListener =
        MediaSessionManager.OnActiveSessionsChangedListener { controllers ->
            updateControllers(controllers.orEmpty())
        }

    fun start() {
        synchronized(lock) {
            if (started) return
            started = true
            ensureListenerRegisteredLocked()
        }
        refresh()
    }

    fun stop() {
        synchronized(lock) {
            if (!started) return
            started = false
            if (listenerRegistered) {
                runCatching {
                    mediaSessionManager?.removeOnActiveSessionsChangedListener(activeSessionsListener)
                }
                listenerRegistered = false
            }
            unregisterCallbacksLocked()
            currentControllers = emptyList()
        }
        _mediaMetadata.value = MediaMetadataPayload.INACTIVE
    }

    fun refresh() {
        val controllers = try {
            synchronized(lock) {
                if (started) {
                    ensureListenerRegisteredLocked()
                }
            }
            mediaSessionManager?.getActiveSessions(listenerComponent).orEmpty()
        } catch (_: SecurityException) {
            synchronized(lock) {
                unregisterCallbacksLocked()
                currentControllers = emptyList()
            }
            _mediaMetadata.value = MediaMetadataPayload.INACTIVE
            return
        } catch (_: Exception) {
            synchronized(lock) {
                unregisterCallbacksLocked()
                currentControllers = emptyList()
            }
            _mediaMetadata.value = MediaMetadataPayload.INACTIVE
            return
        }

        updateControllers(controllers)
    }

    fun handleAction(action: MediaActionPayload): Boolean {
        val controllers = synchronized(lock) {
            currentControllers
        }.ifEmpty {
            runCatching {
                mediaSessionManager?.getActiveSessions(listenerComponent).orEmpty()
            }.getOrDefault(emptyList())
        }

        if (controllers.isEmpty()) return false

        val target = selectController(controllers, action.packageName) ?: return false
        val currentState = MediaStateMapper.mapPlaybackState(
            target.playbackState?.state ?: PlaybackState.STATE_NONE,
        )
        val resolvedAction = MediaStateMapper.resolveToggleAction(action.action, currentState)

        return runCatching {
            val controls = target.transportControls
            when (resolvedAction) {
                "play" -> controls.play()
                "pause" -> controls.pause()
                "next" -> controls.skipToNext()
                "previous" -> controls.skipToPrevious()
                else -> return false
            }
            true
        }.getOrDefault(false)
    }

    private fun ensureListenerRegisteredLocked() {
        if (listenerRegistered) return
        val manager = mediaSessionManager ?: return
        runCatching {
            manager.addOnActiveSessionsChangedListener(
                activeSessionsListener,
                listenerComponent,
                mainHandler,
            )
            listenerRegistered = true
        }
    }

    private fun unregisterCallbacksLocked() {
        for ((controller, callback) in registeredCallbacks) {
            runCatching { controller.unregisterCallback(callback) }
        }
        registeredCallbacks.clear()
    }

    private fun updateControllers(controllers: List<MediaController>) {
        synchronized(lock) {
            unregisterCallbacksLocked()
            currentControllers = controllers
            if (started) {
                for (controller in controllers) {
                    val callback = object : MediaController.Callback() {
                        override fun onPlaybackStateChanged(state: PlaybackState?) {
                            synchronized(lock) {
                                recomputeMetadataLocked()
                            }
                        }

                        override fun onMetadataChanged(metadata: MediaMetadata?) {
                            synchronized(lock) {
                                recomputeMetadataLocked()
                            }
                        }

                        override fun onSessionDestroyed() {
                            refresh()
                        }
                    }
                    val registered = runCatching {
                        controller.registerCallback(callback, mainHandler)
                        true
                    }.getOrDefault(false)
                    if (registered) {
                        registeredCallbacks.add(controller to callback)
                    }
                }
            }
            recomputeMetadataLocked()
        }
    }

    private fun recomputeMetadataLocked() {
        val candidates = currentControllers.mapNotNull { controller ->
            runCatching { toCandidate(controller) }.getOrNull()
        }
        _mediaMetadata.value = MediaStateMapper.selectBestSession(candidates)
    }

    private fun selectController(
        controllers: List<MediaController>,
        requestedPackage: String,
    ): MediaController? {
        if (requestedPackage.isNotBlank()) {
            return controllers.firstOrNull { it.packageName == requestedPackage }
        }
        val activePkg = _mediaMetadata.value.packageName
        if (activePkg.isNotBlank()) {
            controllers.firstOrNull { it.packageName == activePkg }?.let { return it }
        }
        val candidates = controllers.mapNotNull { controller ->
            runCatching { toCandidate(controller) }.getOrNull()
        }
        val bestPkg = MediaStateMapper.selectBestSession(candidates).packageName
        if (bestPkg.isNotBlank()) {
            controllers.firstOrNull { it.packageName == bestPkg }?.let { return it }
        }
        return controllers.firstOrNull()
    }

    private fun toCandidate(controller: MediaController): MediaSessionCandidate {
        val pkg = controller.packageName.orEmpty()
        val appName = resolveAppName(pkg)
        val metadata = controller.metadata
        val title = metadata?.getString(MediaMetadata.METADATA_KEY_TITLE)
            ?: metadata?.getString(MediaMetadata.METADATA_KEY_DISPLAY_TITLE)
            ?: ""
        val artist = metadata?.getString(MediaMetadata.METADATA_KEY_ARTIST)
            ?: metadata?.getString(MediaMetadata.METADATA_KEY_ALBUM_ARTIST)
            ?: ""
        val album = metadata?.getString(MediaMetadata.METADATA_KEY_ALBUM).orEmpty()
        val playbackState = controller.playbackState
        val stateCode = playbackState?.state ?: PlaybackState.STATE_NONE
        val actions = playbackState?.actions ?: 0L
        return MediaSessionCandidate(
            packageName = pkg,
            appName = appName,
            title = title,
            artist = artist,
            album = album,
            playbackStateCode = stateCode,
            actionsBitmask = actions,
        )
    }

    private fun resolveAppName(packageName: String): String {
        if (packageName.isBlank()) return ""
        return runCatching {
            val pm = appContext.packageManager
            val appInfo = pm.getApplicationInfo(packageName, 0)
            pm.getApplicationLabel(appInfo).toString().ifBlank { packageName }
        }.getOrDefault(packageName)
    }
}
