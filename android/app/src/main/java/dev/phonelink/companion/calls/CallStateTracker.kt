package dev.phonelink.companion.calls

import dev.phonelink.companion.protocol.CallStatePayload
import java.util.UUID

/**
 * Pure JVM state tracker for Android telephony call state transitions.
 *
 * Handles Android 9+ dual `ACTION_PHONE_STATE_CHANGED` broadcasts (null number followed by
 * caller number) without overwriting an already-captured ringing number, and correlates
 * Desktop-initiated `dial` actions with subsequent `OFFHOOK` events within a 15s window.
 * For phone-initiated calls on Android 12+ where `OFFHOOK` carries no number, leaves
 * `number` and `displayName` empty so Desktop displays an honest `"Ongoing Call"` label.
 */
class CallStateTracker(
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val lock = Any()
    private var current: CallStatePayload = CallStatePayload.IDLE
    private var pendingDesktopDialNumber: String = ""
    private var pendingDesktopDialDisplayName: String = ""
    private var pendingDesktopDialAtMs: Long = -1L
    private var muted: Boolean = false
    private var btHfpActive: Boolean = false

    fun onTelephonyStateChanged(
        telephonyState: Int,
        incomingNumber: String? = null,
        displayNameLookup: (String) -> String = { "" },
    ): CallStatePayload {
        val cleanNumber = incomingNumber?.trim().orEmpty()
        val now = clock().coerceAtLeast(0L)

        // Perform display-name resolution outside the state lock to avoid holding it over IPC.
        val needsLookup = cleanNumber.isNotEmpty() && synchronized(lock) {
            when (telephonyState) {
                STATE_RINGING -> current.state != "ringing" || current.number != cleanNumber
                STATE_OFFHOOK -> current.number.isEmpty()
                else -> false
            }
        }
        val lookedUpName = if (needsLookup) {
            runCatching { displayNameLookup(cleanNumber).trim() }.getOrDefault("")
        } else {
            ""
        }

        return synchronized(lock) {
            when (telephonyState) {
                STATE_RINGING -> handleRinging(now, cleanNumber, lookedUpName)
                STATE_OFFHOOK -> handleOffhook(now, cleanNumber, lookedUpName)
                STATE_IDLE -> handleIdle()
                else -> current
            }
        }
    }

    fun recordDesktopDial(
        number: String,
        displayName: String = "",
    ): CallStatePayload {
        val cleanNumber = number.trim()
        val cleanDisplayName = displayName.trim()
        val now = clock().coerceAtLeast(0L)
        return synchronized(lock) {
            pendingDesktopDialNumber = cleanNumber
            pendingDesktopDialDisplayName = cleanDisplayName
            pendingDesktopDialAtMs = now
            val next = CallStatePayload(
                state = "dialing",
                callId = newCallId(),
                number = cleanNumber,
                displayName = cleanDisplayName,
                direction = "outgoing",
                startedAtMs = now,
                muted = muted,
                btHfpActive = btHfpActive,
            )
            current = next
            next
        }
    }

    internal fun rollbackDesktopDial(
        expectedCallId: String,
        previousState: CallStatePayload = CallStatePayload.IDLE,
    ): CallStatePayload = synchronized(lock) {
        if (current.callId == expectedCallId) {
            clearPendingDesktopDial()
            current = previousState.copy(muted = muted, btHfpActive = btHfpActive)
        }
        current
    }

    fun updateMuteAndBt(
        muted: Boolean,
        btHfpActive: Boolean,
    ): CallStatePayload = synchronized(lock) {
        this.muted = muted
        this.btHfpActive = btHfpActive
        val next = current.copy(muted = muted, btHfpActive = btHfpActive)
        current = next
        next
    }

    fun currentState(): CallStatePayload = synchronized(lock) { current }

    fun isRingingOrActive(): Boolean = synchronized(lock) {
        current.state == "ringing" || current.state == "dialing" || current.state == "active"
    }

    fun reset(): CallStatePayload = synchronized(lock) {
        clearPendingDesktopDial()
        muted = false
        btHfpActive = false
        current = CallStatePayload.IDLE
        current
    }

    private fun handleRinging(
        now: Long,
        cleanNumber: String,
        lookedUpName: String,
    ): CallStatePayload {
        clearPendingDesktopDial()
        val next = if (current.state == "ringing") {
            if (cleanNumber.isNotEmpty() && cleanNumber != current.number) {
                current.copy(
                    number = cleanNumber,
                    displayName = lookedUpName,
                    muted = muted,
                    btHfpActive = btHfpActive,
                )
            } else {
                // Preserve previously captured caller number when a null/blank broadcast arrives.
                current.copy(muted = muted, btHfpActive = btHfpActive)
            }
        } else {
            CallStatePayload(
                state = "ringing",
                callId = newCallId(),
                number = cleanNumber,
                displayName = if (cleanNumber.isNotEmpty()) lookedUpName else "",
                direction = "incoming",
                startedAtMs = now,
                muted = muted,
                btHfpActive = btHfpActive,
            )
        }
        current = next
        return next
    }

    private fun handleOffhook(
        now: Long,
        cleanNumber: String,
        lookedUpName: String,
    ): CallStatePayload {
        val next = when (current.state) {
            "active" -> {
                if (current.number.isEmpty() && cleanNumber.isNotEmpty()) {
                    current.copy(
                        number = cleanNumber,
                        displayName = lookedUpName,
                        muted = muted,
                        btHfpActive = btHfpActive,
                    )
                } else {
                    current.copy(muted = muted, btHfpActive = btHfpActive)
                }
            }

            "ringing" -> {
                clearPendingDesktopDial()
                val number = current.number.ifEmpty { cleanNumber }
                val displayName = when {
                    current.number.isNotEmpty() -> current.displayName
                    cleanNumber.isNotEmpty() -> lookedUpName
                    else -> ""
                }
                CallStatePayload(
                    state = "active",
                    callId = current.callId.ifEmpty { newCallId() },
                    number = number,
                    displayName = displayName,
                    direction = "incoming",
                    startedAtMs = now,
                    muted = muted,
                    btHfpActive = btHfpActive,
                )
            }

            "dialing" -> {
                val withinWindow = isPendingDesktopDialValid(now)
                val number = if (withinWindow) {
                    current.number.ifEmpty { pendingDesktopDialNumber }
                } else {
                    cleanNumber
                }
                val displayName = if (withinWindow) {
                    current.displayName.ifEmpty { pendingDesktopDialDisplayName }
                } else {
                    if (cleanNumber.isNotEmpty()) lookedUpName else ""
                }
                val callId = if (withinWindow) current.callId.ifEmpty { newCallId() } else newCallId()
                clearPendingDesktopDial()
                CallStatePayload(
                    state = "active",
                    callId = callId,
                    number = number,
                    displayName = displayName,
                    direction = "outgoing",
                    startedAtMs = now,
                    muted = muted,
                    btHfpActive = btHfpActive,
                )
            }

            else -> {
                val matched = isPendingDesktopDialValid(now)
                val number = if (matched) pendingDesktopDialNumber else cleanNumber
                val displayName = if (matched) {
                    pendingDesktopDialDisplayName
                } else {
                    if (cleanNumber.isNotEmpty()) lookedUpName else ""
                }
                clearPendingDesktopDial()
                CallStatePayload(
                    state = "active",
                    callId = newCallId(),
                    number = number,
                    displayName = displayName,
                    direction = "outgoing",
                    startedAtMs = now,
                    muted = muted,
                    btHfpActive = btHfpActive,
                )
            }
        }
        current = next
        return next
    }

    private fun handleIdle(): CallStatePayload {
        clearPendingDesktopDial()
        muted = false
        val next = CallStatePayload.IDLE.copy(btHfpActive = btHfpActive)
        current = next
        return next
    }

    private fun isPendingDesktopDialValid(now: Long): Boolean {
        if (pendingDesktopDialNumber.isEmpty() || pendingDesktopDialAtMs < 0L) return false
        val elapsed = now - pendingDesktopDialAtMs
        return elapsed in 0L..DESKTOP_DIAL_CORRELATION_WINDOW_MS
    }

    private fun clearPendingDesktopDial() {
        pendingDesktopDialNumber = ""
        pendingDesktopDialDisplayName = ""
        pendingDesktopDialAtMs = -1L
    }

    private fun newCallId(): String = "call-${UUID.randomUUID()}"

    companion object {
        const val STATE_IDLE = 0
        const val STATE_RINGING = 1
        const val STATE_OFFHOOK = 2
        const val DESKTOP_DIAL_CORRELATION_WINDOW_MS = 15_000L
    }
}
