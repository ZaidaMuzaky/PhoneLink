package dev.phonelink.companion.protocol

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import java.util.UUID

object Plan3Limits {
    const val NORM_COORD_MAX = 10_000
    const val MAX_TEXT_INPUT_CHARS = 512

    const val SCREEN_MAX_SIZE_MIN = 360
    const val SCREEN_MAX_SIZE_MAX = 2_160
    const val SCREEN_FPS_MIN = 15
    const val SCREEN_FPS_MAX = 60
    const val SCREEN_BITRATE_MIN = 500_000
    const val SCREEN_BITRATE_MAX = 12_000_000
    const val SCREEN_DIM_MAX = 4_320

    const val TAP_DURATION_MIN_MS = 10
    const val SWIPE_DURATION_MIN_MS = 20
    const val SCROLL_DURATION_MIN_MS = 20
    const val GESTURE_DURATION_MAX_MS = 2_000

    val SCREEN_STOP_REASONS = setOf(
        "user_stopped",
        "projection_stopped",
        "permission_denied",
        "phone_locked",
        "encoder_error",
        "disconnected",
    )

    val SCREEN_STATES = setOf(
        "idle",
        "awaiting_permission",
        "streaming",
        "stopped",
        "error",
    )

    val SCREEN_ROTATIONS = setOf(0, 90, 180, 270)

    val INPUT_EVENT_KINDS = setOf("tap", "swipe", "scroll", "nav_action", "text_input")
    val NAV_ACTIONS = setOf("back", "home", "recents")
    val INPUT_KEYS = setOf("", "backspace", "enter", "tab")
}

data class ScreenStartPayload(
    val maxSize: Int = 1080,
    val fps: Int = 30,
    val bitrateBps: Int = 4_000_000,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("max_size", JsonPrimitive(maxSize))
        put("fps", JsonPrimitive(fps))
        put("bitrate_bps", JsonPrimitive(bitrateBps))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SCREEN_START,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): ScreenStartPayload = ScreenStartPayload(
            maxSize = requireIntInRange(
                obj,
                "max_size",
                Plan3Limits.SCREEN_MAX_SIZE_MIN,
                Plan3Limits.SCREEN_MAX_SIZE_MAX,
            ),
            fps = requireIntInRange(
                obj,
                "fps",
                Plan3Limits.SCREEN_FPS_MIN,
                Plan3Limits.SCREEN_FPS_MAX,
            ),
            bitrateBps = requireIntInRange(
                obj,
                "bitrate_bps",
                Plan3Limits.SCREEN_BITRATE_MIN,
                Plan3Limits.SCREEN_BITRATE_MAX,
            ),
        )
    }
}

data class ScreenStopPayload(
    val reason: String = "user_stopped",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("reason", JsonPrimitive(reason))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SCREEN_STOP,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): ScreenStopPayload = ScreenStopPayload(
            reason = requireEnum(
                requireString(obj, "reason"),
                Plan3Limits.SCREEN_STOP_REASONS,
                "screen_stop reason",
            ),
        )
    }
}

data class ScreenConfigPayload(
    val active: Boolean,
    val width: Int,
    val height: Int,
    val rotation: Int,
    val accessibilityEnabled: Boolean,
    val state: String,
    val reason: String = "",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("active", JsonPrimitive(active))
        put("width", JsonPrimitive(width))
        put("height", JsonPrimitive(height))
        put("rotation", JsonPrimitive(rotation))
        put("accessibility_enabled", JsonPrimitive(accessibilityEnabled))
        put("state", JsonPrimitive(state))
        put("reason", JsonPrimitive(reason))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.SCREEN_CONFIG,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        val IDLE = ScreenConfigPayload(
            active = false,
            width = 0,
            height = 0,
            rotation = 0,
            accessibilityEnabled = false,
            state = "idle",
            reason = "",
        )

        fun fromJsonObject(obj: JsonObject): ScreenConfigPayload {
            val rotation = requireInt(obj, "rotation")
            if (rotation !in Plan3Limits.SCREEN_ROTATIONS) {
                throw ProtocolException(
                    "Invalid rotation $rotation; expected one of ${Plan3Limits.SCREEN_ROTATIONS.sorted()}",
                )
            }
            return ScreenConfigPayload(
                active = requireBool(obj, "active"),
                width = requireIntInRange(obj, "width", 0, Plan3Limits.SCREEN_DIM_MAX),
                height = requireIntInRange(obj, "height", 0, Plan3Limits.SCREEN_DIM_MAX),
                rotation = rotation,
                accessibilityEnabled = requireBool(obj, "accessibility_enabled"),
                state = requireEnum(requireString(obj, "state"), Plan3Limits.SCREEN_STATES, "screen state"),
                reason = optionalString(obj, "reason", ""),
            )
        }
    }
}

object RequestKeyframePayload {
    fun toJsonObject(): JsonObject = JsonObject(emptyMap())

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.REQUEST_KEYFRAME,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    fun fromJsonObject(@Suppress("UNUSED_PARAMETER") obj: JsonObject): RequestKeyframePayload =
        RequestKeyframePayload
}

data class InputEventPayload(
    val kind: String,
    val x: Int = 0,
    val y: Int = 0,
    val endX: Int = 0,
    val endY: Int = 0,
    val dx: Int = 0,
    val dy: Int = 0,
    val durationMs: Int = 0,
    val action: String = "",
    val text: String = "",
    val key: String = "",
) {
    fun toJsonObject(): JsonObject = when (kind) {
        "tap" -> buildJsonObject {
            put("kind", JsonPrimitive("tap"))
            put("x", JsonPrimitive(x))
            put("y", JsonPrimitive(y))
            put("duration_ms", JsonPrimitive(durationMs))
        }
        "swipe" -> buildJsonObject {
            put("kind", JsonPrimitive("swipe"))
            put("x", JsonPrimitive(x))
            put("y", JsonPrimitive(y))
            put("end_x", JsonPrimitive(endX))
            put("end_y", JsonPrimitive(endY))
            put("duration_ms", JsonPrimitive(durationMs))
        }
        "scroll" -> buildJsonObject {
            put("kind", JsonPrimitive("scroll"))
            put("x", JsonPrimitive(x))
            put("y", JsonPrimitive(y))
            put("dx", JsonPrimitive(dx))
            put("dy", JsonPrimitive(dy))
            put("duration_ms", JsonPrimitive(durationMs))
        }
        "nav_action" -> buildJsonObject {
            put("kind", JsonPrimitive("nav_action"))
            put("action", JsonPrimitive(action))
        }
        "text_input" -> buildJsonObject {
            put("kind", JsonPrimitive("text_input"))
            put("text", JsonPrimitive(text))
            put("key", JsonPrimitive(key))
        }
        else -> throw ProtocolException("Invalid input_event kind '$kind'")
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.INPUT_EVENT,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): InputEventPayload {
            val kind = requireEnum(requireString(obj, "kind"), Plan3Limits.INPUT_EVENT_KINDS, "input_event kind")
            return when (kind) {
                "tap" -> InputEventPayload(
                    kind = "tap",
                    x = requireIntInRange(obj, "x", 0, Plan3Limits.NORM_COORD_MAX),
                    y = requireIntInRange(obj, "y", 0, Plan3Limits.NORM_COORD_MAX),
                    durationMs = requireIntInRange(
                        obj,
                        "duration_ms",
                        Plan3Limits.TAP_DURATION_MIN_MS,
                        Plan3Limits.GESTURE_DURATION_MAX_MS,
                    ),
                )
                "swipe" -> InputEventPayload(
                    kind = "swipe",
                    x = requireIntInRange(obj, "x", 0, Plan3Limits.NORM_COORD_MAX),
                    y = requireIntInRange(obj, "y", 0, Plan3Limits.NORM_COORD_MAX),
                    endX = requireIntInRange(obj, "end_x", 0, Plan3Limits.NORM_COORD_MAX),
                    endY = requireIntInRange(obj, "end_y", 0, Plan3Limits.NORM_COORD_MAX),
                    durationMs = requireIntInRange(
                        obj,
                        "duration_ms",
                        Plan3Limits.SWIPE_DURATION_MIN_MS,
                        Plan3Limits.GESTURE_DURATION_MAX_MS,
                    ),
                )
                "scroll" -> InputEventPayload(
                    kind = "scroll",
                    x = requireIntInRange(obj, "x", 0, Plan3Limits.NORM_COORD_MAX),
                    y = requireIntInRange(obj, "y", 0, Plan3Limits.NORM_COORD_MAX),
                    dx = requireIntInRange(obj, "dx", -Plan3Limits.NORM_COORD_MAX, Plan3Limits.NORM_COORD_MAX),
                    dy = requireIntInRange(obj, "dy", -Plan3Limits.NORM_COORD_MAX, Plan3Limits.NORM_COORD_MAX),
                    durationMs = requireIntInRange(
                        obj,
                        "duration_ms",
                        Plan3Limits.SCROLL_DURATION_MIN_MS,
                        Plan3Limits.GESTURE_DURATION_MAX_MS,
                    ),
                )
                "nav_action" -> InputEventPayload(
                    kind = "nav_action",
                    action = requireEnum(requireString(obj, "action"), Plan3Limits.NAV_ACTIONS, "nav_action"),
                )
                else -> {
                    val text = optionalString(obj, "text", "")
                    val key = optionalString(obj, "key", "")
                    if (text.length > Plan3Limits.MAX_TEXT_INPUT_CHARS) {
                        throw ProtocolException(
                            "Field 'text' exceeds ${Plan3Limits.MAX_TEXT_INPUT_CHARS} chars (got ${text.length})",
                        )
                    }
                    requireEnum(key, Plan3Limits.INPUT_KEYS, "key")
                    val hasText = text.isNotEmpty()
                    val hasKey = key.isNotEmpty()
                    if (hasText == hasKey) {
                        throw ProtocolException(
                            "text_input requires exactly one of 'text' or 'key' to be non-empty",
                        )
                    }
                    InputEventPayload(kind = "text_input", text = text, key = key)
                }
            }
        }
    }
}

private fun requireBool(obj: JsonObject, key: String): Boolean {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be a boolean")
    }
    return when (elem.content) {
        "true" -> true
        "false" -> false
        else -> throw ProtocolException("Field '$key' must be a boolean")
    }
}

private fun requireInt(obj: JsonObject, key: String): Int {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be an integer")
    }
    return elem.content.toIntOrNull()
        ?: throw ProtocolException("Field '$key' must be an integer")
}

private fun requireIntInRange(obj: JsonObject, key: String, min: Int, max: Int): Int {
    val value = requireInt(obj, key)
    if (value !in min..max) {
        throw ProtocolException("Field '$key' must be in $min..$max, got $value")
    }
    return value
}

private fun requireString(obj: JsonObject, key: String): String {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || !elem.isString) {
        throw ProtocolException("Field '$key' must be a string")
    }
    return elem.content
}

private fun optionalString(obj: JsonObject, key: String, default: String): String {
    if (!obj.containsKey(key)) return default
    return requireString(obj, key)
}

private fun requireEnum(value: String, allowed: Set<String>, label: String): String {
    if (value !in allowed) {
        throw ProtocolException("Invalid $label '$value'; expected one of ${allowed.sorted()}")
    }
    return value
}
