package dev.phonelink.companion.sms

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Handler
import android.os.Looper
import android.telephony.SmsManager
import androidx.core.content.ContextCompat
import dev.phonelink.companion.protocol.SmsSendRequestPayload
import dev.phonelink.companion.protocol.SmsSendResultPayload
import dev.phonelink.companion.ui.PermissionChecker
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

object SmsErrorCodes {
    const val RESULT_OK = -1 // Activity.RESULT_OK
    const val RESULT_ERROR_GENERIC_FAILURE = 1 // SmsManager.RESULT_ERROR_GENERIC_FAILURE
    const val RESULT_ERROR_RADIO_OFF = 2 // SmsManager.RESULT_ERROR_RADIO_OFF
    const val RESULT_ERROR_NO_SERVICE = 4 // SmsManager.RESULT_ERROR_NO_SERVICE
}

fun mapSmsErrorCode(resultCode: Int): String = when (resultCode) {
    SmsErrorCodes.RESULT_ERROR_NO_SERVICE -> "no_service"
    SmsErrorCodes.RESULT_ERROR_RADIO_OFF -> "radio_off"
    else -> "send_error"
}

fun isValidSmsAddress(address: String): Boolean {
    val trimmed = address.trim()
    if (trimmed.isEmpty() || trimmed.length > 64) return false
    var hasDigit = false
    for (ch in trimmed) {
        when {
            ch in '0'..'9' -> hasDigit = true
            ch in "+-*#,;() " -> Unit
            else -> return false
        }
    }
    return hasDigit
}

data class MultipartEvent(
    val status: String,
    val error: String,
)

class MultipartSendTracker(
    private val partCount: Int,
) {
    init {
        require(partCount > 0) { "partCount must be > 0, got $partCount" }
    }

    private val lock = Any()
    private var sentCount = 0
    private var sentFailed = false
    private var firstError = ""
    private var emittedSentResult = false

    private var deliveredCount = 0
    private var allDeliveredOk = true
    private var emittedDelivered = false

    val isComplete: Boolean
        get() = synchronized(lock) {
            emittedDelivered || (emittedSentResult && sentFailed)
        }

    fun recordSentPart(resultCode: Int): MultipartEvent? = synchronized(lock) {
        if (emittedSentResult) return null
        sentCount++
        if (resultCode != SmsErrorCodes.RESULT_OK) {
            if (!sentFailed) {
                sentFailed = true
                firstError = mapSmsErrorCode(resultCode)
            }
        }
        if (sentCount < partCount) return null

        emittedSentResult = true
        return if (sentFailed) {
            MultipartEvent(status = "failed", error = firstError)
        } else {
            MultipartEvent(status = "sent", error = "")
        }
    }

    fun recordDeliveredPart(resultCode: Int): MultipartEvent? = synchronized(lock) {
        if (sentFailed || emittedDelivered) return null
        deliveredCount++
        if (resultCode != SmsErrorCodes.RESULT_OK) {
            allDeliveredOk = false
        }
        if (deliveredCount < partCount) return null
        if (!emittedSentResult) return null

        emittedDelivered = true
        return if (allDeliveredOk) {
            MultipartEvent(status = "delivered", error = "")
        } else {
            null
        }
    }
}

/**
 * Manages a cancellable one-shot cleanup timeout so a delivery receiver is
 * released even when a carrier never sends a DELIVERY report.
 */
internal class DeliveryCleanupScheduler(
    private val timeoutMs: Long,
    private val schedule: (delayMs: Long, action: () -> Unit) -> () -> Unit,
) {
    private val lock = Any()
    private var cancelHandle: (() -> Unit)? = null
    private var fired = false
    private var cancelled = false

    fun start(onTimeout: () -> Unit) {
        synchronized(lock) {
            if (cancelHandle != null || fired || cancelled) return
            cancelHandle = schedule(timeoutMs) {
                val shouldRun = synchronized(lock) {
                    if (cancelled || fired) {
                        false
                    } else {
                        fired = true
                        cancelHandle = null
                        true
                    }
                }
                if (shouldRun) onTimeout()
            }
        }
    }

    fun cancel() {
        val handle = synchronized(lock) {
            cancelled = true
            val h = cancelHandle
            cancelHandle = null
            h
        }
        handle?.invoke()
    }
}

class SmsSender(
    private val context: Context,
    private val permissionChecker: () -> Boolean = {
        PermissionChecker.checkSmsPermission(context)
    },
    private val deliveredTimeoutMs: Long = DEFAULT_DELIVERED_TIMEOUT_MS,
    private val scheduleDelayed: (delayMs: Long, action: () -> Unit) -> () -> Unit = defaultMainHandlerScheduler(),
) {
    private data class PendingSend(
        val key: String,
        val sentReceiver: BroadcastReceiver,
        val deliveredReceiver: BroadcastReceiver,
        val deliveryCleanup: DeliveryCleanupScheduler,
        val sentRegistered: AtomicBoolean = AtomicBoolean(false),
        val deliveredRegistered: AtomicBoolean = AtomicBoolean(false),
    )

    private val pendingSends = ConcurrentHashMap<String, PendingSend>()
    private val nextRequestCode = AtomicInteger(1)

    fun send(
        req: SmsSendRequestPayload,
        onResult: (SmsSendResultPayload) -> Unit,
    ) {
        if (!permissionChecker()) {
            onResult(
                SmsSendResultPayload(
                    requestId = req.requestId,
                    status = "failed",
                    error = "permission_denied",
                ),
            )
            return
        }

        val address = req.address.trim()
        if (!isValidSmsAddress(address)) {
            onResult(
                SmsSendResultPayload(
                    requestId = req.requestId,
                    status = "failed",
                    error = "invalid_address",
                ),
            )
            return
        }

        val smsManager = try {
            val base = context.getSystemService(SmsManager::class.java)
            if (base == null) {
                emitFailure(req.requestId, "send_error", onResult)
                return
            }
            if (req.subId >= 0) base.createForSubscriptionId(req.subId) else base
        } catch (_: SecurityException) {
            emitFailure(req.requestId, "permission_denied", onResult)
            return
        } catch (_: Exception) {
            emitFailure(req.requestId, "send_error", onResult)
            return
        }

        val parts = try {
            ArrayList(smsManager.divideMessage(req.body))
        } catch (_: Exception) {
            emitFailure(req.requestId, "send_error", onResult)
            return
        }
        if (parts.isEmpty()) {
            emitFailure(req.requestId, "send_error", onResult)
            return
        }

        val token = nextRequestCode.getAndIncrement()
        val sendKey = "${req.requestId}#$token"
        val sentAction = "${context.packageName}.SMS_SENT.${req.requestId}.$token"
        val deliveredAction = "${context.packageName}.SMS_DELIVERED.${req.requestId}.$token"
        val tracker = MultipartSendTracker(partCount = parts.size)

        lateinit var pending: PendingSend
        val deliveryCleanup = DeliveryCleanupScheduler(
            timeoutMs = deliveredTimeoutMs,
            schedule = scheduleDelayed,
        )
        val sentReceiver = object : BroadcastReceiver() {
            override fun onReceive(ctx: Context?, intent: Intent?) {
                val event = tracker.recordSentPart(resultCode) ?: return
                unregisterSent(pending)
                if (event.status == "failed") {
                    cleanupPending(pending)
                } else {
                    pending.deliveryCleanup.start {
                        cleanupPending(pending)
                    }
                }
                onResult(
                    SmsSendResultPayload(
                        requestId = req.requestId,
                        status = event.status,
                        error = event.error,
                    ),
                )
            }
        }
        val deliveredReceiver = object : BroadcastReceiver() {
            override fun onReceive(ctx: Context?, intent: Intent?) {
                val event = tracker.recordDeliveredPart(resultCode)
                if (tracker.isComplete) {
                    cleanupPending(pending)
                }
                if (event != null) {
                    onResult(
                        SmsSendResultPayload(
                            requestId = req.requestId,
                            status = event.status,
                            error = event.error,
                        ),
                    )
                }
            }
        }
        pending = PendingSend(
            key = sendKey,
            sentReceiver = sentReceiver,
            deliveredReceiver = deliveredReceiver,
            deliveryCleanup = deliveryCleanup,
        )
        pendingSends[sendKey] = pending

        try {
            ContextCompat.registerReceiver(
                context,
                sentReceiver,
                IntentFilter(sentAction),
                ContextCompat.RECEIVER_NOT_EXPORTED,
            )
            pending.sentRegistered.set(true)

            ContextCompat.registerReceiver(
                context,
                deliveredReceiver,
                IntentFilter(deliveredAction),
                ContextCompat.RECEIVER_NOT_EXPORTED,
            )
            pending.deliveredRegistered.set(true)

            val sentIntents = ArrayList<PendingIntent>(parts.size)
            val deliveredIntents = ArrayList<PendingIntent>(parts.size)
            val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT

            for (idx in parts.indices) {
                val partCode = (token * 100) + idx
                val sentIntent = Intent(sentAction).setPackage(context.packageName)
                val deliveredIntent = Intent(deliveredAction).setPackage(context.packageName)
                sentIntents.add(PendingIntent.getBroadcast(context, partCode, sentIntent, flags))
                deliveredIntents.add(
                    PendingIntent.getBroadcast(context, partCode + 50_000, deliveredIntent, flags),
                )
            }

            smsManager.sendMultipartTextMessage(
                address,
                null,
                parts,
                sentIntents,
                deliveredIntents,
            )
        } catch (_: SecurityException) {
            cleanupPending(pending)
            emitFailure(req.requestId, "permission_denied", onResult)
        } catch (_: IllegalArgumentException) {
            cleanupPending(pending)
            emitFailure(req.requestId, "invalid_address", onResult)
        } catch (_: Exception) {
            cleanupPending(pending)
            emitFailure(req.requestId, "send_error", onResult)
        }
    }

    fun unregisterAll() {
        val entries = ArrayList(pendingSends.values)
        pendingSends.clear()
        for (pending in entries) {
            pending.deliveryCleanup.cancel()
            unregisterSent(pending)
            unregisterDelivered(pending)
        }
    }

    private fun cleanupPending(pending: PendingSend) {
        pending.deliveryCleanup.cancel()
        pendingSends.remove(pending.key)
        unregisterSent(pending)
        unregisterDelivered(pending)
    }

    private fun unregisterSent(pending: PendingSend) {
        if (!pending.sentRegistered.compareAndSet(true, false)) return
        runCatching { context.unregisterReceiver(pending.sentReceiver) }
    }

    private fun unregisterDelivered(pending: PendingSend) {
        if (!pending.deliveredRegistered.compareAndSet(true, false)) return
        runCatching { context.unregisterReceiver(pending.deliveredReceiver) }
    }

    private fun emitFailure(
        requestId: String,
        error: String,
        onResult: (SmsSendResultPayload) -> Unit,
    ) {
        onResult(
            SmsSendResultPayload(
                requestId = requestId,
                status = "failed",
                error = error,
            ),
        )
    }

    companion object {
        const val DEFAULT_DELIVERED_TIMEOUT_MS = 5L * 60_000L

        private fun defaultMainHandlerScheduler(): (Long, () -> Unit) -> () -> Unit {
            val handler by lazy { Handler(Looper.getMainLooper()) }
            return { delayMs, action ->
                val runnable = Runnable { action() }
                handler.postDelayed(runnable, delayMs)
                val cancel: () -> Unit = { handler.removeCallbacks(runnable) }
                cancel
            }
        }
    }
}
