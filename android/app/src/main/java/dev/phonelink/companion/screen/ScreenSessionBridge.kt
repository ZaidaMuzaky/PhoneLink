package dev.phonelink.companion.screen

import dev.phonelink.companion.protocol.ScreenConfigPayload
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow

sealed interface ScreenSessionEvent {
    data class ConfigChanged(val config: ScreenConfigPayload) : ScreenSessionEvent
    data class Stopped(val reason: String) : ScreenSessionEvent
}

object ScreenSessionBridge {
    const val CAPTURE_PROMPT_NOTIF_ID = 1003

    private val _events = MutableSharedFlow<ScreenSessionEvent>(
        extraBufferCapacity = 32,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val events: SharedFlow<ScreenSessionEvent> = _events.asSharedFlow()

    private val _isStreaming = MutableStateFlow(false)
    val isStreaming: StateFlow<Boolean> = _isStreaming.asStateFlow()

    private val callbacksLock = Any()
    private var keyframeCallback: (() -> Unit)? = null
    private var stopCallback: ((String) -> Unit)? = null

    fun registerActiveCallbacks(
        onKeyframeRequest: () -> Unit,
        onStopRequest: (String) -> Unit,
    ) {
        synchronized(callbacksLock) {
            keyframeCallback = onKeyframeRequest
            stopCallback = onStopRequest
        }
    }

    fun clearActiveCallbacks() {
        synchronized(callbacksLock) {
            keyframeCallback = null
            stopCallback = null
        }
    }

    fun requestKeyframe() {
        val callback = synchronized(callbacksLock) { keyframeCallback }
        callback?.invoke()
    }

    fun requestStop(reason: String) {
        val callback = synchronized(callbacksLock) { stopCallback }
        callback?.invoke(reason)
    }

    fun emitConfig(config: ScreenConfigPayload) {
        _isStreaming.value = config.active
        _events.tryEmit(ScreenSessionEvent.ConfigChanged(config))
    }

    fun emitStopped(reason: String) {
        _isStreaming.value = false
        _events.tryEmit(ScreenSessionEvent.Stopped(reason))
    }
}
