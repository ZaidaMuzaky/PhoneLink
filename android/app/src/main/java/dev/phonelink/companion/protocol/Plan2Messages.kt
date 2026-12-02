package dev.phonelink.companion.protocol

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import java.util.UUID

object Plan2Limits {
    const val MAX_TITLE_CHARS = 512
    const val MAX_BODY_CHARS = 2048
    const val MAX_ICON_RAW_BYTES = 8_192
    const val MAX_ICON_DECODED_BYTES = 32_768
    const val MAX_APPS_FRAME_BYTES = 768_000
    const val MAX_SYNC_NOTIFICATIONS = 100

    val RINGER_MODES = setOf("normal", "vibrate", "silent")
    val PLAYBACK_STATES = setOf("playing", "paused", "stopped", "buffering", "none")
    val MEDIA_ACTIONS = setOf("play", "pause", "play_pause", "next", "previous")
    val TOGGLE_TARGETS = setOf("dnd", "ringer")
    val TOGGLE_REASONS = setOf("ok", "missing_dnd_access", "unsupported", "error")
    val DISMISS_SOURCES = setOf("desktop", "android")
    val DND_TOGGLE_VALUES = setOf("on", "off")
}

data class DeviceStatusPayload(
    val batteryPct: Int,
    val charging: Boolean,
    val wifiConnected: Boolean,
    val wifiSsid: String = "",
    val wifiSignal: Int,
    val dndEnabled: Boolean,
    val ringerMode: String,
    val dndAccess: Boolean = false,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("battery_pct", JsonPrimitive(batteryPct))
        put("charging", JsonPrimitive(charging))
        put("wifi_connected", JsonPrimitive(wifiConnected))
        put("wifi_ssid", JsonPrimitive(wifiSsid))
        put("wifi_signal", JsonPrimitive(wifiSignal))
        put("dnd_enabled", JsonPrimitive(dndEnabled))
        put("ringer_mode", JsonPrimitive(ringerMode))
        put("dnd_access", JsonPrimitive(dndAccess))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.DEVICE_STATUS,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): DeviceStatusPayload {
            val batteryPct = requireInt(obj, "battery_pct")
            if (batteryPct !in -1..100) {
                throw ProtocolException("Field 'battery_pct' must be in -1..100, got $batteryPct")
            }
            val wifiSignal = requireInt(obj, "wifi_signal")
            if (wifiSignal !in 0..4) {
                throw ProtocolException("Field 'wifi_signal' must be in 0..4, got $wifiSignal")
            }
            val ringerMode = requireEnum(requireString(obj, "ringer_mode"), Plan2Limits.RINGER_MODES, "ringer_mode")
            return DeviceStatusPayload(
                batteryPct = batteryPct,
                charging = requireBool(obj, "charging"),
                wifiConnected = requireBool(obj, "wifi_connected"),
                wifiSsid = optionalString(obj, "wifi_ssid", ""),
                wifiSignal = wifiSignal,
                dndEnabled = requireBool(obj, "dnd_enabled"),
                ringerMode = ringerMode,
                dndAccess = optionalBool(obj, "dnd_access", false),
            )
        }
    }
}

data class LockStatePayload(
    val locked: Boolean,
    val screenOn: Boolean,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("locked", JsonPrimitive(locked))
        put("screen_on", JsonPrimitive(screenOn))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.LOCK_STATE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): LockStatePayload = LockStatePayload(
            locked = requireBool(obj, "locked"),
            screenOn = requireBool(obj, "screen_on"),
        )
    }
}

data class QuickTogglePayload(
    val target: String,
    val value: String,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("target", JsonPrimitive(target))
        put("value", JsonPrimitive(value))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.QUICK_TOGGLE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): QuickTogglePayload {
            val target = requireEnum(requireString(obj, "target"), Plan2Limits.TOGGLE_TARGETS, "target")
            val rawValue = requireString(obj, "value")
            val value = if (target == "dnd") {
                requireEnum(rawValue, Plan2Limits.DND_TOGGLE_VALUES, "dnd value")
            } else {
                requireEnum(rawValue, Plan2Limits.RINGER_MODES, "ringer value")
            }
            return QuickTogglePayload(target = target, value = value)
        }
    }
}

data class QuickToggleStatePayload(
    val target: String,
    val applied: Boolean,
    val reason: String,
    val dndEnabled: Boolean,
    val ringerMode: String,
    val dndAccess: Boolean = false,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("target", JsonPrimitive(target))
        put("applied", JsonPrimitive(applied))
        put("reason", JsonPrimitive(reason))
        put("dnd_enabled", JsonPrimitive(dndEnabled))
        put("ringer_mode", JsonPrimitive(ringerMode))
        put("dnd_access", JsonPrimitive(dndAccess))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.QUICK_TOGGLE_STATE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): QuickToggleStatePayload = QuickToggleStatePayload(
            target = requireEnum(requireString(obj, "target"), Plan2Limits.TOGGLE_TARGETS, "target"),
            applied = requireBool(obj, "applied"),
            reason = requireEnum(requireString(obj, "reason"), Plan2Limits.TOGGLE_REASONS, "reason"),
            dndEnabled = requireBool(obj, "dnd_enabled"),
            ringerMode = requireEnum(requireString(obj, "ringer_mode"), Plan2Limits.RINGER_MODES, "ringer_mode"),
            dndAccess = optionalBool(obj, "dnd_access", false),
        )
    }
}

data class MediaMetadataPayload(
    val active: Boolean,
    val packageName: String = "",
    val appName: String = "",
    val title: String = "",
    val artist: String = "",
    val album: String = "",
    val playbackState: String = "none",
    val canPlayPause: Boolean = false,
    val canNext: Boolean = false,
    val canPrevious: Boolean = false,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("active", JsonPrimitive(active))
        put("package_name", JsonPrimitive(packageName))
        put("app_name", JsonPrimitive(appName))
        put("title", JsonPrimitive(title))
        put("artist", JsonPrimitive(artist))
        put("album", JsonPrimitive(album))
        put("playback_state", JsonPrimitive(playbackState))
        put("can_play_pause", JsonPrimitive(canPlayPause))
        put("can_next", JsonPrimitive(canNext))
        put("can_previous", JsonPrimitive(canPrevious))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.MEDIA_METADATA,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        val INACTIVE = MediaMetadataPayload(active = false)

        fun fromJsonObject(obj: JsonObject): MediaMetadataPayload {
            val active = requireBool(obj, "active")
            val playbackState = requireEnum(
                optionalString(obj, "playback_state", "none"),
                Plan2Limits.PLAYBACK_STATES,
                "playback_state",
            )
            if (!active && obj.size == 1) {
                return INACTIVE
            }
            return MediaMetadataPayload(
                active = active,
                packageName = optionalString(obj, "package_name", ""),
                appName = optionalString(obj, "app_name", ""),
                title = optionalString(obj, "title", ""),
                artist = optionalString(obj, "artist", ""),
                album = optionalString(obj, "album", ""),
                playbackState = playbackState,
                canPlayPause = optionalBool(obj, "can_play_pause", false),
                canNext = optionalBool(obj, "can_next", false),
                canPrevious = optionalBool(obj, "can_previous", false),
            )
        }
    }
}

data class MediaActionPayload(
    val action: String,
    val packageName: String = "",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("action", JsonPrimitive(action))
        put("package_name", JsonPrimitive(packageName))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.MEDIA_ACTION,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): MediaActionPayload = MediaActionPayload(
            action = requireEnum(requireString(obj, "action"), Plan2Limits.MEDIA_ACTIONS, "action"),
            packageName = optionalString(obj, "package_name", ""),
        )
    }
}

data class NotificationItemPayload(
    val key: String,
    val packageName: String,
    val appName: String = "",
    val title: String = "",
    val body: String = "",
    val postTime: Long,
    val clearable: Boolean = true,
    val ongoing: Boolean = false,
    val canReply: Boolean = false,
    val replyLabel: String = "",
    val iconPngB64: String = "",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("key", JsonPrimitive(key))
        put("package_name", JsonPrimitive(packageName))
        put("app_name", JsonPrimitive(appName))
        put("title", JsonPrimitive(title.take(Plan2Limits.MAX_TITLE_CHARS)))
        put("body", JsonPrimitive(body.take(Plan2Limits.MAX_BODY_CHARS)))
        put("post_time", JsonPrimitive(postTime))
        put("clearable", JsonPrimitive(clearable))
        put("ongoing", JsonPrimitive(ongoing))
        put("can_reply", JsonPrimitive(canReply))
        put("reply_label", JsonPrimitive(replyLabel))
        put("icon_png_b64", JsonPrimitive(iconPngB64))
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): NotificationItemPayload = NotificationItemPayload(
            key = requireString(obj, "key", allowBlank = false),
            packageName = requireString(obj, "package_name", allowBlank = false),
            appName = optionalString(obj, "app_name", ""),
            title = optionalString(obj, "title", "").take(Plan2Limits.MAX_TITLE_CHARS),
            body = optionalString(obj, "body", "").take(Plan2Limits.MAX_BODY_CHARS),
            postTime = requireLong(obj, "post_time"),
            clearable = optionalBool(obj, "clearable", true),
            ongoing = optionalBool(obj, "ongoing", false),
            canReply = optionalBool(obj, "can_reply", false),
            replyLabel = optionalString(obj, "reply_label", ""),
            iconPngB64 = optionalString(obj, "icon_png_b64", ""),
        )
    }
}

data class NotificationSyncPayload(
    val notifications: List<NotificationItemPayload>,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put(
            "notifications",
            buildJsonArray {
                notifications.take(Plan2Limits.MAX_SYNC_NOTIFICATIONS).forEach { item ->
                    add(item.copy(iconPngB64 = "").toJsonObject())
                }
            },
        )
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.NOTIFICATION_SYNC,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): NotificationSyncPayload {
            val arr = obj["notifications"] as? JsonArray
                ?: throw ProtocolException("Field 'notifications' must be a JSON array")
            val items = arr.take(Plan2Limits.MAX_SYNC_NOTIFICATIONS).map { element ->
                val itemObj = element as? JsonObject
                    ?: throw ProtocolException("Notification entry must be a JSON object")
                NotificationItemPayload.fromJsonObject(itemObj)
            }
            return NotificationSyncPayload(notifications = items)
        }
    }
}

data class NotificationPostPayload(
    val notification: NotificationItemPayload,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("notification", notification.toJsonObject())
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.NOTIFICATION_POST,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): NotificationPostPayload {
            val notifObj = obj["notification"] as? JsonObject
                ?: throw ProtocolException("Field 'notification' must be a JSON object")
            return NotificationPostPayload(
                notification = NotificationItemPayload.fromJsonObject(notifObj),
            )
        }
    }
}

data class NotificationDismissPayload(
    val key: String,
    val source: String = "android",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("key", JsonPrimitive(key))
        put("source", JsonPrimitive(source))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.NOTIFICATION_DISMISS,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): NotificationDismissPayload = NotificationDismissPayload(
            key = requireString(obj, "key", allowBlank = false),
            source = requireEnum(
                optionalString(obj, "source", "android"),
                Plan2Limits.DISMISS_SOURCES,
                "source",
            ),
        )
    }
}

data class NotificationReplyPayload(
    val key: String,
    val text: String,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("key", JsonPrimitive(key))
        put("text", JsonPrimitive(text))
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.NOTIFICATION_REPLY,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): NotificationReplyPayload = NotificationReplyPayload(
            key = requireString(obj, "key", allowBlank = false),
            text = requireString(obj, "text", allowBlank = false),
        )
    }
}

data class AppFilterEntryPayload(
    val packageName: String,
    val appName: String = "",
    val allowed: Boolean,
    val iconPngB64: String = "",
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("package_name", JsonPrimitive(packageName))
        put("app_name", JsonPrimitive(appName))
        put("allowed", JsonPrimitive(allowed))
        put("icon_png_b64", JsonPrimitive(iconPngB64))
    }

    companion object {
        fun fromJsonObject(obj: JsonObject): AppFilterEntryPayload {
            val pkg = requireString(obj, "package_name", allowBlank = false)
            return AppFilterEntryPayload(
                packageName = pkg,
                appName = optionalString(obj, "app_name", pkg),
                allowed = requireBool(obj, "allowed"),
                iconPngB64 = optionalString(obj, "icon_png_b64", ""),
            )
        }
    }
}

data class NotificationAppsPayload(
    val defaultAllow: Boolean,
    val apps: List<AppFilterEntryPayload>,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("default_allow", JsonPrimitive(defaultAllow))
        put(
            "apps",
            buildJsonArray {
                apps.forEach { add(it.toJsonObject()) }
            },
        )
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.NOTIFICATION_APPS,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): NotificationAppsPayload {
            val defaultAllow = requireBool(obj, "default_allow")
            val arr = obj["apps"] as? JsonArray
                ?: throw ProtocolException("Field 'apps' must be a JSON array")
            val entries = arr.map { element ->
                val appObj = element as? JsonObject
                    ?: throw ProtocolException("App filter entry must be a JSON object")
                AppFilterEntryPayload.fromJsonObject(appObj)
            }
            return NotificationAppsPayload(defaultAllow = defaultAllow, apps = entries)
        }
    }
}

data class NotificationFilterUpdatePayload(
    val defaultAllow: Boolean,
    val overrides: Map<String, Boolean>,
) {
    fun toJsonObject(): JsonObject = buildJsonObject {
        put("default_allow", JsonPrimitive(defaultAllow))
        put(
            "overrides",
            buildJsonObject {
                overrides.keys.sorted().forEach { pkg ->
                    put(pkg, JsonPrimitive(overrides.getValue(pkg)))
                }
            },
        )
    }

    fun toEnvelope(
        id: String = UUID.randomUUID().toString(),
        ts: Long = System.currentTimeMillis(),
    ): Envelope = makeEnvelope(
        type = MessageTypes.NOTIFICATION_FILTER_UPDATE,
        payload = toJsonObject(),
        id = id,
        ts = ts,
    )

    companion object {
        fun fromJsonObject(obj: JsonObject): NotificationFilterUpdatePayload {
            val defaultAllow = requireBool(obj, "default_allow")
            val overridesElem = obj["overrides"]
            val parsedOverrides = if (overridesElem == null) {
                emptyMap()
            } else {
                val overridesObj = overridesElem as? JsonObject
                    ?: throw ProtocolException("Field 'overrides' must be a JSON object")
                val sorted = linkedMapOf<String, Boolean>()
                for (pkg in overridesObj.keys.sorted()) {
                    if (pkg.isBlank()) {
                        throw ProtocolException("Override package_name keys must be non-blank")
                    }
                    sorted[pkg] = requireBool(overridesObj, pkg)
                }
                sorted
            }
            return NotificationFilterUpdatePayload(
                defaultAllow = defaultAllow,
                overrides = parsedOverrides,
            )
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

private fun optionalBool(obj: JsonObject, key: String, default: Boolean): Boolean {
    if (!obj.containsKey(key)) return default
    return requireBool(obj, key)
}

private fun requireInt(obj: JsonObject, key: String): Int {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be an integer")
    }
    return elem.content.toIntOrNull()
        ?: throw ProtocolException("Field '$key' must be an integer")
}

private fun requireLong(obj: JsonObject, key: String): Long {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || elem.isString) {
        throw ProtocolException("Field '$key' must be an integer")
    }
    return elem.content.toLongOrNull()
        ?: throw ProtocolException("Field '$key' must be an integer")
}

private fun requireString(obj: JsonObject, key: String, allowBlank: Boolean = true): String {
    val elem = obj[key] as? JsonPrimitive
    if (elem == null || !elem.isString) {
        throw ProtocolException("Field '$key' must be a string")
    }
    if (!allowBlank && elem.content.isBlank()) {
        throw ProtocolException("Field '$key' must be a non-blank string")
    }
    return elem.content
}

private fun optionalString(obj: JsonObject, key: String, default: String): String {
    if (!obj.containsKey(key)) return default
    return requireString(obj, key, allowBlank = true)
}

private fun requireEnum(value: String, allowed: Set<String>, label: String): String {
    if (value !in allowed) {
        throw ProtocolException("Invalid $label '$value'; expected one of ${allowed.sorted()}")
    }
    return value
}
