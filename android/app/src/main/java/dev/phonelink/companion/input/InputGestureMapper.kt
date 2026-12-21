package dev.phonelink.companion.input

import dev.phonelink.companion.protocol.InputEventPayload
import dev.phonelink.companion.protocol.Plan3Limits
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

sealed interface MappedInputAction {
    data class Tap(val x: Float, val y: Float, val durationMs: Long) : MappedInputAction
    data class Swipe(
        val x1: Float,
        val y1: Float,
        val x2: Float,
        val y2: Float,
        val durationMs: Long,
    ) : MappedInputAction
    data class GlobalNav(val action: String) : MappedInputAction
    data class TextInput(val text: String, val key: String) : MappedInputAction
}

object InputGestureMapper {

    fun normToPixel(norm: Int, dimensionPx: Int): Float {
        if (dimensionPx <= 0) return 0f
        val clamped = norm.coerceIn(0, Plan3Limits.NORM_COORD_MAX)
        return (clamped.toFloat() / Plan3Limits.NORM_COORD_MAX.toFloat()) * (dimensionPx - 1).toFloat()
    }

    fun mapGesture(
        event: InputEventPayload,
        displayWidth: Int,
        displayHeight: Int,
    ): MappedInputAction? {
        return when (event.kind) {
            "tap" -> {
                if (displayWidth <= 0 || displayHeight <= 0) return null
                MappedInputAction.Tap(
                    x = normToPixel(event.x, displayWidth),
                    y = normToPixel(event.y, displayHeight),
                    durationMs = event.durationMs.coerceIn(
                        Plan3Limits.TAP_DURATION_MIN_MS,
                        Plan3Limits.GESTURE_DURATION_MAX_MS,
                    ).toLong(),
                )
            }
            "swipe" -> {
                if (displayWidth <= 0 || displayHeight <= 0) return null
                MappedInputAction.Swipe(
                    x1 = normToPixel(event.x, displayWidth),
                    y1 = normToPixel(event.y, displayHeight),
                    x2 = normToPixel(event.endX, displayWidth),
                    y2 = normToPixel(event.endY, displayHeight),
                    durationMs = event.durationMs.coerceIn(
                        Plan3Limits.SWIPE_DURATION_MIN_MS,
                        Plan3Limits.GESTURE_DURATION_MAX_MS,
                    ).toLong(),
                )
            }
            "scroll" -> {
                if (displayWidth <= 0 || displayHeight <= 0) return null
                val endNormX = (event.x + event.dx).coerceIn(0, Plan3Limits.NORM_COORD_MAX)
                val endNormY = (event.y + event.dy).coerceIn(0, Plan3Limits.NORM_COORD_MAX)
                MappedInputAction.Swipe(
                    x1 = normToPixel(event.x, displayWidth),
                    y1 = normToPixel(event.y, displayHeight),
                    x2 = normToPixel(endNormX, displayWidth),
                    y2 = normToPixel(endNormY, displayHeight),
                    durationMs = event.durationMs.coerceIn(
                        Plan3Limits.SCROLL_DURATION_MIN_MS,
                        Plan3Limits.GESTURE_DURATION_MAX_MS,
                    ).toLong(),
                )
            }
            "nav_action" -> {
                if (event.action !in Plan3Limits.NAV_ACTIONS) return null
                MappedInputAction.GlobalNav(action = event.action)
            }
            "text_input" -> {
                val hasText = event.text.isNotEmpty()
                val hasKey = event.key.isNotEmpty()
                if (event.key !in Plan3Limits.INPUT_KEYS || hasText == hasKey) {
                    return null
                }
                MappedInputAction.TextInput(text = event.text, key = event.key)
            }
            else -> null
        }
    }

    fun applyTextEdit(currentText: String, text: String, key: String): String? {
        if (text.isNotEmpty()) {
            return currentText + text
        }
        return when (key) {
            "backspace" -> {
                if (currentText.isEmpty()) {
                    ""
                } else {
                    val codePoint = Character.codePointBefore(currentText, currentText.length)
                    val charCount = Character.charCount(codePoint)
                    currentText.substring(0, currentText.length - charCount)
                }
            }
            "tab" -> currentText + "\t"
            "enter" -> null
            else -> null
        }
    }
}

object AccessibilityInputBridge {
    private val _isEnabled = MutableStateFlow(false)
    val isEnabled: StateFlow<Boolean> = _isEnabled.asStateFlow()

    @Volatile
    private var activeHandler: ((InputEventPayload) -> Boolean)? = null

    fun attach(handler: (InputEventPayload) -> Boolean) {
        activeHandler = handler
        _isEnabled.value = true
    }

    fun detach(handler: (InputEventPayload) -> Boolean) {
        if (activeHandler === handler) {
            activeHandler = null
            _isEnabled.value = false
        }
    }

    fun dispatch(event: InputEventPayload): Boolean = activeHandler?.invoke(event) == true
}
