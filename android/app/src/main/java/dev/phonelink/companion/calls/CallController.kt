package dev.phonelink.companion.calls

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.net.Uri
import android.os.Bundle
import android.telecom.PhoneAccountHandle
import android.telecom.TelecomManager
import android.telephony.SubscriptionManager
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import androidx.core.content.ContextCompat
import dev.phonelink.companion.notifications.NotificationBridge
import dev.phonelink.companion.protocol.CallActionPayload
import dev.phonelink.companion.protocol.CallActionResultPayload
import dev.phonelink.companion.protocol.CallStatePayload
import dev.phonelink.companion.ui.PermissionChecker
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

internal fun checkCallActionPrecondition(
    action: String,
    hasAnswerCallsPermission: Boolean,
    currentCallState: String,
): CallActionResultPayload? = when (action) {
    "answer" -> when {
        !hasAnswerCallsPermission -> CallActionResultPayload("answer", false, "permission_denied")
        currentCallState != "ringing" -> CallActionResultPayload("answer", false, "no_active_call")
        else -> null
    }
    "decline", "hangup" -> when {
        !hasAnswerCallsPermission -> CallActionResultPayload(action, false, "permission_denied")
        currentCallState == "idle" -> CallActionResultPayload(action, false, "no_active_call")
        else -> null
    }
    else -> null
}

/**
 * Coordinates Android call state observation and non-default-dialer call actions
 * (`answer`, `decline`, `hangup`, `mute`, `unmute`, `dial`).
 *
 * Uses separate registration flags for `TelephonyCallback.CallStateListener` and
 * `ACTION_PHONE_STATE_CHANGED` so a missing `READ_PHONE_STATE` permission at startup
 * is caught safely and retried whenever [ensureRegistered] is called after late grant.
 */
class CallController(
    context: Context,
    private val displayNameLookup: (String) -> String = { "" },
    clock: () -> Long = System::currentTimeMillis,
) {
    private val appContext = context.applicationContext ?: context
    private val tracker = CallStateTracker(clock = clock)

    private val _callState = MutableStateFlow(CallStatePayload.IDLE)
    val callState: StateFlow<CallStatePayload> = _callState.asStateFlow()

    private val registrationLock = Any()
    private val emitLock = Any()
    private var telephonyCallbackRegistered = false
    private var phoneStateReceiverRegistered = false
    private var telephonyCallback: TelephonyCallback? = null
    private var phoneStateReceiver: BroadcastReceiver? = null

    fun start() {
        ensureRegistered()
        refreshAudioFlags()
    }

    fun ensureRegistered() {
        synchronized(registrationLock) {
            if (!phoneStateReceiverRegistered) {
                registerPhoneStateReceiverLocked()
            }
            if (!telephonyCallbackRegistered) {
                registerTelephonyCallbackLocked()
            }
        }
    }

    fun stop() {
        synchronized(registrationLock) {
            val callback = telephonyCallback
            if (telephonyCallbackRegistered && callback != null) {
                runCatching {
                    val tm = appContext.getSystemService(TelephonyManager::class.java)
                    tm?.unregisterTelephonyCallback(callback)
                }
            }
            telephonyCallback = null
            telephonyCallbackRegistered = false

            val receiver = phoneStateReceiver
            if (phoneStateReceiverRegistered && receiver != null) {
                runCatching {
                    appContext.unregisterReceiver(receiver)
                }
            }
            phoneStateReceiver = null
            phoneStateReceiverRegistered = false
        }
        tracker.reset()
        emitLatest()
    }

    fun refreshAudioFlags() {
        val audioManager = appContext.getSystemService(AudioManager::class.java)
        val muted = audioManager?.let {
            runCatching { it.isMicrophoneMute }.getOrDefault(false)
        } ?: false
        val btHfpActive = audioManager?.let(::detectBtHfpActive) ?: false
        tracker.updateMuteAndBt(muted = muted, btHfpActive = btHfpActive)
        emitLatest()
    }

    fun handleAction(req: CallActionPayload): CallActionResultPayload {
        req.validate()
        return when (req.action) {
            "answer" -> handleAnswer()
            "decline", "hangup" -> handleEndCall(req.action)
            "mute", "unmute" -> handleMute(req.action)
            "dial" -> handleDial(req)
            "dtmf" -> CallActionResultPayload(
                action = "dtmf",
                accepted = false,
                reason = "unsupported",
            )
            else -> CallActionResultPayload(
                action = req.action,
                accepted = false,
                reason = "unsupported",
            )
        }
    }

    private fun handleAnswer(): CallActionResultPayload {
        checkCallActionPrecondition(
            action = "answer",
            hasAnswerCallsPermission = hasAnswerPhoneCallsPermission(),
            currentCallState = tracker.currentState().state,
        )?.let { return it }
        val telecom = appContext.getSystemService(TelecomManager::class.java)
            ?: return CallActionResultPayload("answer", false, "error")
        return try {
            @Suppress("DEPRECATION")
            telecom.acceptRingingCall()
            CallActionResultPayload("answer", true, "ok")
        } catch (_: SecurityException) {
            CallActionResultPayload("answer", false, "permission_denied")
        } catch (_: Exception) {
            CallActionResultPayload("answer", false, "error")
        }
    }

    private fun handleEndCall(action: String): CallActionResultPayload {
        checkCallActionPrecondition(
            action = action,
            hasAnswerCallsPermission = hasAnswerPhoneCallsPermission(),
            currentCallState = tracker.currentState().state,
        )?.let { return it }
        val telecom = appContext.getSystemService(TelecomManager::class.java)
            ?: return CallActionResultPayload(action, false, "error")
        return try {
            @Suppress("DEPRECATION")
            val ended = telecom.endCall()
            if (ended) {
                CallActionResultPayload(action, true, "ok")
            } else {
                CallActionResultPayload(action, false, "no_active_call")
            }
        } catch (_: SecurityException) {
            CallActionResultPayload(action, false, "permission_denied")
        } catch (_: Exception) {
            CallActionResultPayload(action, false, "error")
        }
    }

    private fun hasAnswerPhoneCallsPermission(): Boolean =
        ContextCompat.checkSelfPermission(
            appContext,
            Manifest.permission.ANSWER_PHONE_CALLS,
        ) == PackageManager.PERMISSION_GRANTED

    private fun handleMute(action: String): CallActionResultPayload {
        val audioManager = appContext.getSystemService(AudioManager::class.java)
            ?: return CallActionResultPayload(action, false, "error")
        return try {
            audioManager.isMicrophoneMute = (action == "mute")
            refreshAudioFlags()
            CallActionResultPayload(action, true, "ok")
        } catch (_: SecurityException) {
            CallActionResultPayload(action, false, "permission_denied")
        } catch (_: Exception) {
            CallActionResultPayload(action, false, "error")
        }
    }

    private fun handleDial(req: CallActionPayload): CallActionResultPayload {
        val hasCallPhone = ContextCompat.checkSelfPermission(
            appContext,
            Manifest.permission.CALL_PHONE,
        ) == PackageManager.PERMISSION_GRANTED
        if (!hasCallPhone) {
            return CallActionResultPayload("dial", false, "permission_denied")
        }

        val telecom = appContext.getSystemService(TelecomManager::class.java)
            ?: return CallActionResultPayload("dial", false, "error")
        val uri = Uri.fromParts("tel", req.number, null)
        val extras = Bundle().apply {
            if (req.subId >= 0) {
                resolvePhoneAccountHandle(telecom, req.subId)?.let { handle ->
                    putParcelable(TelecomManager.EXTRA_PHONE_ACCOUNT_HANDLE, handle)
                }
            }
        }

        val displayName = runCatching { displayNameLookup(req.number).trim() }.getOrDefault("")
        val previous = tracker.currentState()
        val dialing = tracker.recordDesktopDial(req.number, displayName)
        emitLatest()

        return try {
            telecom.placeCall(uri, extras)
            CallActionResultPayload("dial", true, "ok")
        } catch (_: SecurityException) {
            tracker.rollbackDesktopDial(dialing.callId, previous)
            emitLatest()
            CallActionResultPayload("dial", false, "permission_denied")
        } catch (_: Exception) {
            tracker.rollbackDesktopDial(dialing.callId, previous)
            emitLatest()
            CallActionResultPayload("dial", false, "error")
        }
    }

    private fun registerPhoneStateReceiverLocked() {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                if (intent?.action != TelephonyManager.ACTION_PHONE_STATE_CHANGED) return
                val stateStr = intent.getStringExtra(TelephonyManager.EXTRA_STATE) ?: return
                val mappedState = when (stateStr) {
                    TelephonyManager.EXTRA_STATE_IDLE -> CallStateTracker.STATE_IDLE
                    TelephonyManager.EXTRA_STATE_RINGING -> CallStateTracker.STATE_RINGING
                    TelephonyManager.EXTRA_STATE_OFFHOOK -> CallStateTracker.STATE_OFFHOOK
                    else -> return
                }
                @Suppress("DEPRECATION")
                val incomingNumber = intent.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)
                tracker.onTelephonyStateChanged(
                    telephonyState = mappedState,
                    incomingNumber = incomingNumber,
                    displayNameLookup = displayNameLookup,
                )
                emitLatest()
                refreshAudioFlags()
            }
        }
        val filter = IntentFilter(TelephonyManager.ACTION_PHONE_STATE_CHANGED)
        try {
            ContextCompat.registerReceiver(
                appContext,
                receiver,
                filter,
                ContextCompat.RECEIVER_EXPORTED,
            )
            phoneStateReceiver = receiver
            phoneStateReceiverRegistered = true
        } catch (_: SecurityException) {
            phoneStateReceiver = null
            phoneStateReceiverRegistered = false
        } catch (_: Exception) {
            phoneStateReceiver = null
            phoneStateReceiverRegistered = false
        }
    }

    private fun registerTelephonyCallbackLocked() {
        if (!PermissionChecker.checkPhoneStatePermission(appContext)) return
        val tm = appContext.getSystemService(TelephonyManager::class.java) ?: return
        val callback = object : TelephonyCallback(), TelephonyCallback.CallStateListener {
            override fun onCallStateChanged(state: Int) {
                val mappedState = when (state) {
                    TelephonyManager.CALL_STATE_IDLE -> CallStateTracker.STATE_IDLE
                    TelephonyManager.CALL_STATE_RINGING -> CallStateTracker.STATE_RINGING
                    TelephonyManager.CALL_STATE_OFFHOOK -> CallStateTracker.STATE_OFFHOOK
                    else -> return
                }
                tracker.onTelephonyStateChanged(
                    telephonyState = mappedState,
                    incomingNumber = null,
                    displayNameLookup = displayNameLookup,
                )
                emitLatest()
                refreshAudioFlags()
            }
        }
        try {
            tm.registerTelephonyCallback(ContextCompat.getMainExecutor(appContext), callback)
            telephonyCallback = callback
            telephonyCallbackRegistered = true
        } catch (_: SecurityException) {
            telephonyCallback = null
            telephonyCallbackRegistered = false
        } catch (_: Exception) {
            telephonyCallback = null
            telephonyCallbackRegistered = false
        }
    }

    private fun resolvePhoneAccountHandle(
        telecom: TelecomManager,
        subId: Int,
    ): PhoneAccountHandle? {
        return try {
            val handles = telecom.callCapablePhoneAccounts ?: return null
            val subIdStr = subId.toString()
            handles.firstOrNull { it.id == subIdStr }?.let { return it }

            val subManager = appContext.getSystemService(SubscriptionManager::class.java)
            val info = runCatching { subManager?.getActiveSubscriptionInfo(subId) }.getOrNull()
            val iccId = info?.iccId?.trim().orEmpty()
            if (iccId.isNotEmpty()) {
                handles.firstOrNull { it.id.equals(iccId, ignoreCase = true) }?.let { return it }
                if (iccId.length >= 10) {
                    handles.firstOrNull {
                        it.id.contains(iccId, ignoreCase = true) ||
                            (it.id.length >= 10 && iccId.contains(it.id, ignoreCase = true))
                    }?.let { return it }
                }
            }
            null
        } catch (_: SecurityException) {
            null
        } catch (_: Exception) {
            null
        }
    }

    private fun detectBtHfpActive(audioManager: AudioManager): Boolean = runCatching {
        val commDevice = audioManager.communicationDevice
        if (commDevice != null &&
            (commDevice.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
                commDevice.type == AudioDeviceInfo.TYPE_BLE_HEADSET)
        ) {
            true
        } else {
            @Suppress("DEPRECATION")
            audioManager.isBluetoothScoOn
        }
    }.getOrDefault(false)

    private fun emitLatest() {
        synchronized(emitLock) {
            val latest = tracker.currentState()
            _callState.value = latest
            NotificationBridge.setCallRingingOrActive(latest.state != "idle")
        }
    }
}
