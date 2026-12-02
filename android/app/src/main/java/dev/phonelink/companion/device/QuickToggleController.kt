package dev.phonelink.companion.device

import android.app.NotificationManager
import android.content.Context
import android.media.AudioManager
import dev.phonelink.companion.protocol.Plan2Limits
import dev.phonelink.companion.protocol.QuickTogglePayload
import dev.phonelink.companion.protocol.QuickToggleStatePayload

interface SystemToggleAdapter {
    fun hasDndAccess(): Boolean
    fun isDndEnabled(): Boolean
    fun getRingerMode(): String
    fun setDndEnabled(enabled: Boolean)
    fun setRingerMode(mode: String)
}

class AndroidSystemToggleAdapter(private val context: Context) : SystemToggleAdapter {

    private val appContext = context.applicationContext
    private val notificationManager =
        appContext.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
    private val audioManager =
        appContext.getSystemService(Context.AUDIO_SERVICE) as? AudioManager

    override fun hasDndAccess(): Boolean =
        notificationManager?.isNotificationPolicyAccessGranted == true

    override fun isDndEnabled(): Boolean {
        val filter = notificationManager?.currentInterruptionFilter
            ?: NotificationManager.INTERRUPTION_FILTER_ALL
        return DeviceStatusMapper.isDndEnabled(filter)
    }

    override fun getRingerMode(): String {
        val mode = audioManager?.ringerMode ?: AudioManager.RINGER_MODE_NORMAL
        return DeviceStatusMapper.ringerModeToWire(mode)
    }

    override fun setDndEnabled(enabled: Boolean) {
        val nm = notificationManager
            ?: throw IllegalStateException("NotificationManager unavailable")
        val filter = if (enabled) {
            NotificationManager.INTERRUPTION_FILTER_PRIORITY
        } else {
            NotificationManager.INTERRUPTION_FILTER_ALL
        }
        nm.setInterruptionFilter(filter)
    }

    override fun setRingerMode(mode: String) {
        val am = audioManager
            ?: throw IllegalStateException("AudioManager unavailable")
        val ringerInt = when (mode) {
            "normal" -> AudioManager.RINGER_MODE_NORMAL
            "vibrate" -> AudioManager.RINGER_MODE_VIBRATE
            "silent" -> AudioManager.RINGER_MODE_SILENT
            else -> throw IllegalArgumentException("Unsupported ringer mode: $mode")
        }
        am.ringerMode = ringerInt
    }
}

class QuickToggleController(private val adapter: SystemToggleAdapter) {

    fun handle(request: QuickTogglePayload): QuickToggleStatePayload {
        return when (request.target) {
            "dnd" -> handleDnd(request.value)
            "ringer" -> handleRinger(request.value)
            else -> buildState(target = request.target, applied = false, reason = "unsupported")
        }
    }

    private fun handleDnd(value: String): QuickToggleStatePayload {
        if (value !in Plan2Limits.DND_TOGGLE_VALUES) {
            return buildState(target = "dnd", applied = false, reason = "unsupported")
        }
        if (!safeHasDndAccess()) {
            return buildState(target = "dnd", applied = false, reason = "missing_dnd_access")
        }
        return try {
            adapter.setDndEnabled(value == "on")
            buildState(target = "dnd", applied = true, reason = "ok")
        } catch (_: SecurityException) {
            buildState(target = "dnd", applied = false, reason = "missing_dnd_access")
        } catch (_: Exception) {
            buildState(target = "dnd", applied = false, reason = "error")
        }
    }

    private fun handleRinger(value: String): QuickToggleStatePayload {
        if (value !in Plan2Limits.RINGER_MODES) {
            return buildState(target = "ringer", applied = false, reason = "unsupported")
        }
        val currentRinger = safeGetRingerMode()
        if ((value == "silent" || currentRinger == "silent") && !safeHasDndAccess()) {
            return buildState(target = "ringer", applied = false, reason = "missing_dnd_access")
        }
        return try {
            adapter.setRingerMode(value)
            buildState(target = "ringer", applied = true, reason = "ok")
        } catch (_: SecurityException) {
            buildState(target = "ringer", applied = false, reason = "missing_dnd_access")
        } catch (_: Exception) {
            buildState(target = "ringer", applied = false, reason = "error")
        }
    }

    private fun safeHasDndAccess(): Boolean =
        runCatching { adapter.hasDndAccess() }.getOrDefault(false)

    private fun safeGetRingerMode(): String =
        runCatching { adapter.getRingerMode() }
            .getOrDefault("normal")
            .let { if (it in Plan2Limits.RINGER_MODES) it else "normal" }

    private fun buildState(
        target: String,
        applied: Boolean,
        reason: String,
    ): QuickToggleStatePayload {
        val dndAccess = safeHasDndAccess()
        val dndEnabled = runCatching { adapter.isDndEnabled() }.getOrDefault(false)
        val ringerMode = safeGetRingerMode()
        return QuickToggleStatePayload(
            target = target,
            applied = applied,
            reason = reason,
            dndEnabled = dndEnabled,
            ringerMode = ringerMode,
            dndAccess = dndAccess,
        )
    }
}
