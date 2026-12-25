package dev.phonelink.companion.calls

import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.CallLog
import android.telephony.SubscriptionManager
import dev.phonelink.companion.protocol.CallLogEntryPayload
import dev.phonelink.companion.protocol.CallLogResponsePayload
import dev.phonelink.companion.protocol.Phase3Plan2Limits
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.ui.PermissionChecker

private const val CALL_TYPE_INCOMING = 1
private const val CALL_TYPE_OUTGOING = 2
private const val CALL_TYPE_MISSED = 3
private const val CALL_TYPE_VOICEMAIL = 4
private const val CALL_TYPE_REJECTED = 5
private const val CALL_TYPE_BLOCKED = 6

fun mapAndroidCallType(type: Int): String = when (type) {
    CALL_TYPE_INCOMING -> "incoming"
    CALL_TYPE_OUTGOING -> "outgoing"
    CALL_TYPE_MISSED -> "missed"
    CALL_TYPE_VOICEMAIL -> "voicemail"
    CALL_TYPE_REJECTED -> "rejected"
    CALL_TYPE_BLOCKED -> "blocked"
    else -> "unknown"
}

data class CallLogRow(
    val id: Long,
    val timestampMs: Long,
    val entry: CallLogEntryPayload,
)

fun matchesCallCursor(
    timestampMs: Long,
    id: Long,
    cursor: ParsedCallCursor?,
): Boolean {
    if (cursor == null) return true
    return timestampMs < cursor.timestampMs ||
        (timestampMs == cursor.timestampMs && id < cursor.id)
}

fun paginateCallLogRows(
    rows: List<CallLogRow>,
    limit: Int,
    cursor: ParsedCallCursor?,
): Triple<List<CallLogEntryPayload>, String, Boolean> {
    val clampedLimit = limit.coerceIn(
        Phase3Plan2Limits.CALL_LOG_LIMIT_MIN,
        Phase3Plan2Limits.CALL_LOG_LIMIT_MAX,
    )
    val sorted = rows
        .asSequence()
        .filter { matchesCallCursor(it.timestampMs, it.id, cursor) }
        .sortedWith(
            compareByDescending<CallLogRow> { it.timestampMs }
                .thenByDescending { it.id },
        )
        .take(clampedLimit + 1)
        .toList()

    val hasMore = sorted.size > clampedLimit
    val page = if (hasMore) sorted.subList(0, clampedLimit) else sorted
    val nextCursor = if (hasMore && page.isNotEmpty()) {
        val oldest = page.last()
        CallCursor.format(oldest.timestampMs, oldest.id)
    } else {
        ""
    }
    return Triple(page.map { it.entry }, nextCursor, hasMore)
}

class CallLogRepository(
    private val context: Context,
    private val displayNameLookup: (String) -> String = { "" },
    private val permissionChecker: () -> Boolean = {
        PermissionChecker.checkCallLogPermission(context)
    },
) {
    private val observerLock = Any()
    private val mainHandler by lazy { Handler(Looper.getMainLooper()) }
    private var contentObserver: ContentObserver? = null
    private var debounceRunnable: Runnable? = null

    fun listCallLog(limit: Int, cursor: String): CallLogResponsePayload {
        if (!permissionChecker()) {
            return CallLogResponsePayload(
                permissionGranted = false,
                entries = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        val parsedCursor = if (cursor.isEmpty()) {
            null
        } else {
            CallCursor.parse(cursor) ?: throw ProtocolException("Invalid cursor '$cursor'")
        }
        val clampedLimit = limit.coerceIn(
            Phase3Plan2Limits.CALL_LOG_LIMIT_MIN,
            Phase3Plan2Limits.CALL_LOG_LIMIT_MAX,
        )

        val projection = arrayOf(
            CallLog.Calls._ID,
            CallLog.Calls.NUMBER,
            CallLog.Calls.CACHED_NAME,
            CallLog.Calls.TYPE,
            CallLog.Calls.DATE,
            CallLog.Calls.DURATION,
            CallLog.Calls.PHONE_ACCOUNT_ID,
        )
        val selection = if (parsedCursor == null) {
            null
        } else {
            "(${CallLog.Calls.DATE} < ?) OR (${CallLog.Calls.DATE} = ? AND ${CallLog.Calls._ID} < ?)"
        }
        val selectionArgs = if (parsedCursor == null) {
            null
        } else {
            arrayOf(
                parsedCursor.timestampMs.toString(),
                parsedCursor.timestampMs.toString(),
                parsedCursor.id.toString(),
            )
        }

        val rows = ArrayList<CallLogRow>(clampedLimit + 1)
        val lookupCache = HashMap<String, String>()
        val subIdMap = loadSubscriptionAccountMap()

        try {
            context.contentResolver.query(
                CallLog.Calls.CONTENT_URI,
                projection,
                selection,
                selectionArgs,
                "${CallLog.Calls.DATE} DESC, ${CallLog.Calls._ID} DESC",
            )?.use { c ->
                val idIdx = c.getColumnIndexOrThrow(CallLog.Calls._ID)
                val numberIdx = c.getColumnIndex(CallLog.Calls.NUMBER)
                val cachedNameIdx = c.getColumnIndex(CallLog.Calls.CACHED_NAME)
                val typeIdx = c.getColumnIndex(CallLog.Calls.TYPE)
                val dateIdx = c.getColumnIndex(CallLog.Calls.DATE)
                val durationIdx = c.getColumnIndex(CallLog.Calls.DURATION)
                val phoneAccountIdIdx = c.getColumnIndex(CallLog.Calls.PHONE_ACCOUNT_ID)

                while (c.moveToNext() && rows.size < clampedLimit + 1) {
                    val id = c.getLong(idIdx)
                    if (id < 0L) continue
                    val timestampMs = if (dateIdx >= 0 && !c.isNull(dateIdx)) {
                        c.getLong(dateIdx).coerceAtLeast(0L)
                    } else {
                        0L
                    }
                    if (!matchesCallCursor(timestampMs, id, parsedCursor)) continue

                    val number = if (numberIdx >= 0 && !c.isNull(numberIdx)) {
                        c.getString(numberIdx).orEmpty()
                    } else {
                        ""
                    }
                    val cachedName = if (cachedNameIdx >= 0 && !c.isNull(cachedNameIdx)) {
                        c.getString(cachedNameIdx).orEmpty().trim()
                    } else {
                        ""
                    }
                    val displayName = cachedName.ifEmpty {
                        if (number.isBlank()) {
                            ""
                        } else {
                            lookupCache.getOrPut(number) {
                                runCatching { displayNameLookup(number).trim() }.getOrDefault("")
                            }
                        }
                    }
                    val rawType = if (typeIdx >= 0 && !c.isNull(typeIdx)) {
                        c.getInt(typeIdx)
                    } else {
                        0
                    }
                    val durationSec = if (durationIdx >= 0 && !c.isNull(durationIdx)) {
                        c.getLong(durationIdx).coerceAtLeast(0L)
                    } else {
                        0L
                    }
                    val accountId = if (phoneAccountIdIdx >= 0 && !c.isNull(phoneAccountIdIdx)) {
                        c.getString(phoneAccountIdIdx).orEmpty()
                    } else {
                        ""
                    }
                    val subId = resolveSubId(accountId, subIdMap)

                    rows.add(
                        CallLogRow(
                            id = id,
                            timestampMs = timestampMs,
                            entry = CallLogEntryPayload(
                                entryId = id.toString(),
                                number = number,
                                displayName = displayName,
                                callType = mapAndroidCallType(rawType),
                                timestampMs = timestampMs,
                                durationSec = durationSec,
                                subId = subId,
                            ),
                        ),
                    )
                }
            }
        } catch (_: SecurityException) {
            return CallLogResponsePayload(
                permissionGranted = false,
                entries = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        val (entries, nextCursor, hasMore) = paginateCallLogRows(rows, clampedLimit, parsedCursor)
        return CallLogResponsePayload(
            permissionGranted = true,
            entries = entries,
            nextCursor = nextCursor,
            hasMore = hasMore,
        )
    }

    fun startObserving(onChanged: (reason: String) -> Unit) {
        synchronized(observerLock) {
            if (contentObserver != null) return
            val runnable = object : Runnable {
                override fun run() {
                    synchronized(observerLock) {
                        if (debounceRunnable !== this) return
                    }
                    onChanged(REASON_CALL_LOG_CHANGED)
                }
            }
            val observer = object : ContentObserver(mainHandler) {
                override fun onChange(selfChange: Boolean) {
                    onChange(selfChange, null)
                }

                override fun onChange(selfChange: Boolean, uri: Uri?) {
                    synchronized(observerLock) {
                        if (contentObserver !== this) return
                        mainHandler.removeCallbacks(runnable)
                        mainHandler.postDelayed(runnable, OBSERVER_DEBOUNCE_MS)
                    }
                }
            }
            debounceRunnable = runnable
            contentObserver = observer
            try {
                context.contentResolver.registerContentObserver(
                    CallLog.Calls.CONTENT_URI,
                    true,
                    observer,
                )
            } catch (_: SecurityException) {
                contentObserver = null
                debounceRunnable = null
            } catch (_: Exception) {
                contentObserver = null
                debounceRunnable = null
            }
        }
    }

    fun stopObserving() {
        synchronized(observerLock) {
            debounceRunnable?.let { mainHandler.removeCallbacks(it) }
            debounceRunnable = null
            val observer = contentObserver ?: return
            contentObserver = null
            runCatching {
                context.contentResolver.unregisterContentObserver(observer)
            }
        }
    }

    private fun loadSubscriptionAccountMap(): Map<String, Int> {
        return try {
            val manager = context.getSystemService(SubscriptionManager::class.java)
                ?: return emptyMap()
            val list = manager.activeSubscriptionInfoList ?: return emptyMap()
            val map = HashMap<String, Int>()
            for (info in list) {
                val subId = info.subscriptionId.coerceAtLeast(-1)
                if (subId < 0) continue
                map[subId.toString()] = subId
                val iccId = info.iccId?.trim().orEmpty()
                if (iccId.isNotEmpty()) {
                    map[iccId.lowercase()] = subId
                }
            }
            map
        } catch (_: SecurityException) {
            emptyMap()
        } catch (_: Exception) {
            emptyMap()
        }
    }

    private fun resolveSubId(accountId: String, subIdMap: Map<String, Int>): Int {
        val trimmed = accountId.trim()
        if (trimmed.isEmpty()) return -1
        subIdMap[trimmed.lowercase()]?.let { return it }
        if (trimmed.length >= 10) {
            subIdMap.entries.firstOrNull { (key, _) ->
                key.length >= 10 && (trimmed.contains(key, ignoreCase = true) || key.contains(trimmed, ignoreCase = true))
            }?.value?.let { return it }
        }
        return trimmed.toIntOrNull()?.takeIf { it >= 0 } ?: -1
    }

    companion object {
        const val OBSERVER_DEBOUNCE_MS = 750L
        const val REASON_CALL_LOG_CHANGED = "call_log_changed"
    }
}
