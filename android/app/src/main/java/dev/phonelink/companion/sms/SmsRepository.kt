package dev.phonelink.companion.sms

import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.ContactsContract
import android.provider.Telephony
import android.telephony.SubscriptionManager
import dev.phonelink.companion.protocol.ContactEntryPayload
import dev.phonelink.companion.protocol.ContactsSearchResponsePayload
import dev.phonelink.companion.protocol.Phase3Plan1Limits
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.SmsMessagePayload
import dev.phonelink.companion.protocol.SmsMessagesResponsePayload
import dev.phonelink.companion.protocol.SmsSimInfoPayload
import dev.phonelink.companion.protocol.SmsThreadPayload
import dev.phonelink.companion.protocol.SmsThreadsResponsePayload
import dev.phonelink.companion.ui.PermissionChecker
import java.util.concurrent.atomic.AtomicReference

/**
 * Bijective tie-breaker encoding separating SMS (`rowId * 2`) and MMS (`rowId * 2 + 1`)
 * into a single non-negative Long space for `<timestamp_ms>:<tiebreaker>` cursors.
 */
fun encodeMessageTieBreaker(isMms: Boolean, rowId: Long): Long {
    require(rowId >= 0L) { "rowId must be >= 0, got $rowId" }
    val offset = if (isMms) 1L else 0L
    val maxRowId = (Long.MAX_VALUE - offset) / 2L
    require(rowId <= maxRowId) { "rowId overflows tie-breaker encoding: $rowId" }
    return rowId * 2L + offset
}

fun decodeMessageTieBreaker(encoded: Long): Pair<Boolean, Long> {
    require(encoded >= 0L) { "encoded tie-breaker must be >= 0, got $encoded" }
    return ((encoded and 1L) == 1L) to (encoded ushr 1)
}

fun formatMessageId(isMms: Boolean, rowId: Long): String {
    require(rowId >= 0L) { "rowId must be >= 0, got $rowId" }
    return if (isMms) "mms:$rowId" else "sms:$rowId"
}

data class KeyedRow<T>(
    val timestampMs: Long,
    val tieBreaker: Long,
    val item: T,
)

fun matchesKeysetCursor(
    timestampMs: Long,
    tieBreaker: Long,
    cursor: ParsedSmsCursor?,
): Boolean {
    if (cursor == null) return true
    return timestampMs < cursor.timestampMs ||
        (timestampMs == cursor.timestampMs && tieBreaker < cursor.id)
}

fun <T> paginateKeyedDescending(
    rows: List<KeyedRow<T>>,
    limit: Int,
    cursor: ParsedSmsCursor?,
    reverseResult: Boolean = false,
): Triple<List<T>, String, Boolean> {
    val clampedLimit = limit.coerceIn(
        Phase3Plan1Limits.SMS_LIST_LIMIT_MIN,
        Phase3Plan1Limits.SMS_LIST_LIMIT_MAX,
    )
    val sorted = rows
        .asSequence()
        .filter { matchesKeysetCursor(it.timestampMs, it.tieBreaker, cursor) }
        .sortedWith(
            compareByDescending<KeyedRow<T>> { it.timestampMs }
                .thenByDescending { it.tieBreaker },
        )
        .take(clampedLimit + 1)
        .toList()

    val hasMore = sorted.size > clampedLimit
    val page = if (hasMore) sorted.subList(0, clampedLimit) else sorted
    val nextCursor = if (hasMore && page.isNotEmpty()) {
        val oldest = page.last()
        SmsCursor.format(oldest.timestampMs, oldest.tieBreaker)
    } else {
        ""
    }
    val items = if (reverseResult) page.asReversed().map { it.item } else page.map { it.item }
    return Triple(items, nextCursor, hasMore)
}

data class GroupMmsInfo(
    val isGroup: Boolean,
    val addressJoined: String,
    val displayNameJoined: String,
)

fun resolveGroupMmsRecipients(
    rawAddresses: List<String>,
    ownNumbers: Set<String> = emptySet(),
    displayNameLookup: (String) -> String,
): GroupMmsInfo {
    val ownDigits = ownNumbers
        .map { normalizeAddressDigits(it) }
        .filter { it.isNotEmpty() }
        .toSet()

    val seen = LinkedHashMap<String, String>()
    for (raw in rawAddresses) {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) continue
        if (trimmed.equals(MMS_INSERT_ADDRESS_TOKEN, ignoreCase = true)) continue
        val digits = normalizeAddressDigits(trimmed)
        val key = if (digits.isNotEmpty()) digits else trimmed.lowercase()
        if (!seen.containsKey(key)) {
            seen[key] = trimmed
        }
    }

    val filtered = if (ownDigits.isNotEmpty()) {
        val withoutOwn = seen.filterKeys { it !in ownDigits }
        if (withoutOwn.isNotEmpty()) withoutOwn.values.toList() else seen.values.toList()
    } else {
        seen.values.toList()
    }

    val isGroup = filtered.size > 1
    val displayNames = filtered.mapNotNull { addr ->
        val resolved = displayNameLookup(addr).trim()
        when {
            resolved.isNotEmpty() -> resolved
            isGroup -> addr
            else -> null
        }
    }
    return GroupMmsInfo(
        isGroup = isGroup,
        addressJoined = filtered.joinToString(","),
        displayNameJoined = displayNames.joinToString(", "),
    )
}

fun extractObservedThreadId(pathSegments: List<String>?): String {
    if (pathSegments == null || pathSegments.size < 2) return ""
    val parent = pathSegments[pathSegments.size - 2]
    val leaf = pathSegments.last()
    if (parent != "conversations") return ""
    return if (leaf.isNotEmpty() && leaf.all { it in '0'..'9' }) leaf else ""
}

data class RawContactRow(
    val contactId: String,
    val displayName: String,
    val phoneNumber: String,
    val phoneLabel: String,
)

fun filterAndDeduplicateContacts(
    rows: List<RawContactRow>,
    query: String,
    limit: Int,
): List<ContactEntryPayload> {
    val clampedLimit = limit.coerceIn(
        Phase3Plan1Limits.CONTACTS_LIMIT_MIN,
        Phase3Plan1Limits.CONTACTS_LIMIT_MAX,
    )
    val trimmedQuery = query.trim()
    val queryLower = trimmedQuery.lowercase()
    val queryDigits = normalizeAddressDigits(trimmedQuery)

    val seen = HashSet<Pair<String, String>>()
    val results = ArrayList<ContactEntryPayload>(clampedLimit)

    for (row in rows) {
        if (results.size >= clampedLimit) break
        if (row.contactId.isBlank()) continue

        if (trimmedQuery.isNotEmpty()) {
            val nameMatch = row.displayName.lowercase().contains(queryLower)
            val numberMatch = row.phoneNumber.lowercase().contains(queryLower)
            val digitMatch = queryDigits.isNotEmpty() &&
                normalizeAddressDigits(row.phoneNumber).contains(queryDigits)
            if (!nameMatch && !numberMatch && !digitMatch) continue
        }

        val normalizedNumber = normalizeAddressDigits(row.phoneNumber)
            .ifEmpty { row.phoneNumber.trim().lowercase() }
        val dedupeKey = row.contactId to normalizedNumber
        if (!seen.add(dedupeKey)) continue

        results.add(
            ContactEntryPayload(
                contactId = row.contactId,
                displayName = row.displayName,
                phoneNumber = row.phoneNumber,
                phoneLabel = row.phoneLabel,
            ),
        )
    }

    return results
}

private const val MMS_INSERT_ADDRESS_TOKEN = "insert-address-token"
private const val MMS_ADDR_TYPE_FROM = 137
private const val MMS_ADDR_TYPE_TO = 151
private const val MMS_ADDR_TYPE_CC = 130

private data class ThreadCandidate(
    val threadId: Long,
    val messageRowId: Long,
    val address: String,
    val snippet: String,
    val timestampMs: Long,
    val isMms: Boolean,
    val unreadHint: Boolean,
    val subId: Int,
    val msgBox: Int,
)

class SmsRepository(
    private val context: Context,
    private val permissionChecker: () -> Boolean = {
        PermissionChecker.checkSmsPermission(context)
    },
    private val contactsPermissionChecker: () -> Boolean = {
        PermissionChecker.checkContactsPermission(context)
    },
) {
    private val observerLock = Any()
    private val mainHandler by lazy { Handler(Looper.getMainLooper()) }
    private var contentObserver: ContentObserver? = null
    private var debounceRunnable: Runnable? = null
    private val lastObservedThreadId = AtomicReference("")

    fun listActiveSims(): List<SmsSimInfoPayload> {
        return try {
            val manager = context.getSystemService(SubscriptionManager::class.java)
                ?: return emptyList()
            val defaultSubId = SubscriptionManager.getDefaultSmsSubscriptionId()
            val activeList = manager.activeSubscriptionInfoList ?: return emptyList()
            activeList
                .take(Phase3Plan1Limits.MAX_SIMS)
                .map { info ->
                    val display = info.displayName?.toString()?.takeIf { it.isNotBlank() }
                        ?: info.carrierName?.toString()?.takeIf { it.isNotBlank() }
                        ?: "SIM ${info.simSlotIndex + 1}"
                    SmsSimInfoPayload(
                        subId = info.subscriptionId.coerceAtLeast(-1),
                        displayName = display,
                        slotIndex = info.simSlotIndex.coerceAtLeast(-1),
                        isDefault = info.subscriptionId == defaultSubId,
                    )
                }
        } catch (_: SecurityException) {
            emptyList()
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun listThreads(limit: Int, cursor: String): SmsThreadsResponsePayload {
        if (!permissionChecker()) {
            return SmsThreadsResponsePayload(
                permissionGranted = false,
                sims = emptyList(),
                threads = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        val parsedCursor = if (cursor.isEmpty()) {
            null
        } else {
            SmsCursor.parse(cursor) ?: throw ProtocolException("Invalid cursor '$cursor'")
        }
        val clampedLimit = limit.coerceIn(
            Phase3Plan1Limits.SMS_LIST_LIMIT_MIN,
            Phase3Plan1Limits.SMS_LIST_LIMIT_MAX,
        )

        val latestByThread = HashMap<Long, ThreadCandidate>()
        try {
            queryLatestSmsThreads(latestByThread)
            queryLatestMmsThreads(latestByThread)
        } catch (_: SecurityException) {
            return SmsThreadsResponsePayload(
                permissionGranted = false,
                sims = emptyList(),
                threads = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        val keyedThreads = latestByThread.values.map { candidate ->
            KeyedRow(
                timestampMs = candidate.timestampMs,
                tieBreaker = candidate.threadId,
                item = candidate,
            )
        }
        val (pageCandidates, nextCursor, hasMore) = paginateKeyedDescending(
            rows = keyedThreads,
            limit = clampedLimit,
            cursor = parsedCursor,
            reverseResult = false,
        )

        val lookupCache = HashMap<String, String>()
        val memoLookup: (String) -> String = { address ->
            lookupCache.getOrPut(address) { lookupDisplayName(address) }
        }
        val ownNumbers = collectOwnPhoneNumbers()

        val threads = pageCandidates.map { candidate ->
            if (candidate.isMms) {
                val mmsRecipients = queryMmsAddresses(candidate.messageRowId, candidate.msgBox)
                val groupInfo = resolveGroupMmsRecipients(
                    rawAddresses = mmsRecipients,
                    ownNumbers = ownNumbers,
                    displayNameLookup = memoLookup,
                )
                SmsThreadPayload(
                    threadId = candidate.threadId.toString(),
                    address = groupInfo.addressJoined,
                    displayName = groupInfo.displayNameJoined,
                    snippet = Phase3Plan1Limits.MMS_PLACEHOLDER_TEXT,
                    timestampMs = candidate.timestampMs,
                    isMms = true,
                    isGroup = groupInfo.isGroup,
                    unreadHint = candidate.unreadHint,
                    subId = candidate.subId,
                )
            } else {
                SmsThreadPayload(
                    threadId = candidate.threadId.toString(),
                    address = candidate.address,
                    displayName = memoLookup(candidate.address),
                    snippet = candidate.snippet,
                    timestampMs = candidate.timestampMs,
                    isMms = false,
                    isGroup = false,
                    unreadHint = candidate.unreadHint,
                    subId = candidate.subId,
                )
            }
        }

        return SmsThreadsResponsePayload(
            permissionGranted = true,
            sims = listActiveSims(),
            threads = threads,
            nextCursor = nextCursor,
            hasMore = hasMore,
        )
    }

    fun listMessages(threadId: String, limit: Int, cursor: String): SmsMessagesResponsePayload {
        if (threadId.isBlank()) {
            throw ProtocolException("Field 'thread_id' must be a non-blank string")
        }
        if (!permissionChecker()) {
            return SmsMessagesResponsePayload(
                permissionGranted = false,
                threadId = threadId,
                messages = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        val parsedCursor = if (cursor.isEmpty()) {
            null
        } else {
            SmsCursor.parse(cursor) ?: throw ProtocolException("Invalid cursor '$cursor'")
        }
        val numericThreadId = threadId.toLongOrNull()?.takeIf { it >= 0L }
            ?: return SmsMessagesResponsePayload(
                permissionGranted = true,
                threadId = threadId,
                messages = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        val clampedLimit = limit.coerceIn(
            Phase3Plan1Limits.SMS_LIST_LIMIT_MIN,
            Phase3Plan1Limits.SMS_LIST_LIMIT_MAX,
        )

        val rows = ArrayList<KeyedRow<SmsMessagePayload>>(clampedLimit * 2 + 2)
        try {
            querySmsMessages(numericThreadId, clampedLimit, parsedCursor, rows)
            queryMmsMessages(numericThreadId, clampedLimit, parsedCursor, rows)
        } catch (_: SecurityException) {
            return SmsMessagesResponsePayload(
                permissionGranted = false,
                threadId = threadId,
                messages = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        val (messages, nextCursor, hasMore) = paginateKeyedDescending(
            rows = rows,
            limit = clampedLimit,
            cursor = parsedCursor,
            reverseResult = true,
        )

        return SmsMessagesResponsePayload(
            permissionGranted = true,
            threadId = threadId,
            messages = messages,
            nextCursor = nextCursor,
            hasMore = hasMore,
        )
    }

    fun searchContacts(query: String, limit: Int): ContactsSearchResponsePayload {
        if (!contactsPermissionChecker()) {
            return ContactsSearchResponsePayload(
                permissionGranted = false,
                contacts = emptyList(),
            )
        }

        val clampedLimit = limit.coerceIn(
            Phase3Plan1Limits.CONTACTS_LIMIT_MIN,
            Phase3Plan1Limits.CONTACTS_LIMIT_MAX,
        )
        val rawRows = ArrayList<RawContactRow>()
        val projection = arrayOf(
            ContactsContract.CommonDataKinds.Phone.CONTACT_ID,
            ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME_PRIMARY,
            ContactsContract.CommonDataKinds.Phone.NUMBER,
            ContactsContract.CommonDataKinds.Phone.TYPE,
            ContactsContract.CommonDataKinds.Phone.LABEL,
        )

        try {
            context.contentResolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                projection,
                null,
                null,
                "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME_PRIMARY} ASC",
            )?.use { c ->
                val contactIdIdx = c.getColumnIndexOrThrow(ContactsContract.CommonDataKinds.Phone.CONTACT_ID)
                val nameIdx = c.getColumnIndex(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME_PRIMARY)
                val numberIdx = c.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER)
                val typeIdx = c.getColumnIndex(ContactsContract.CommonDataKinds.Phone.TYPE)
                val labelIdx = c.getColumnIndex(ContactsContract.CommonDataKinds.Phone.LABEL)

                while (c.moveToNext()) {
                    val contactId = c.getString(contactIdIdx) ?: continue
                    val displayName = if (nameIdx >= 0 && !c.isNull(nameIdx)) c.getString(nameIdx) else ""
                    val number = if (numberIdx >= 0 && !c.isNull(numberIdx)) c.getString(numberIdx) else ""
                    val type = if (typeIdx >= 0 && !c.isNull(typeIdx)) {
                        c.getInt(typeIdx)
                    } else {
                        ContactsContract.CommonDataKinds.Phone.TYPE_OTHER
                    }
                    val customLabel = if (labelIdx >= 0 && !c.isNull(labelIdx)) c.getString(labelIdx) else null
                    val phoneLabel = ContactsContract.CommonDataKinds.Phone.getTypeLabel(
                        context.resources,
                        type,
                        customLabel,
                    )?.toString().orEmpty()

                    rawRows.add(
                        RawContactRow(
                            contactId = contactId,
                            displayName = displayName,
                            phoneNumber = number,
                            phoneLabel = phoneLabel,
                        ),
                    )
                }
            }
        } catch (_: SecurityException) {
            return ContactsSearchResponsePayload(
                permissionGranted = false,
                contacts = emptyList(),
            )
        }

        return ContactsSearchResponsePayload(
            permissionGranted = true,
            contacts = filterAndDeduplicateContacts(rawRows, query, clampedLimit),
        )
    }

    fun lookupDisplayName(address: String): String {
        if (address.isBlank() || !contactsPermissionChecker()) return ""
        return try {
            val lookupUri = Uri.withAppendedPath(
                ContactsContract.PhoneLookup.CONTENT_FILTER_URI,
                Uri.encode(address),
            )
            context.contentResolver.query(
                lookupUri,
                arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME),
                null,
                null,
                null,
            )?.use { c ->
                if (c.moveToFirst()) c.getString(0).orEmpty() else ""
            }.orEmpty()
        } catch (_: SecurityException) {
            ""
        } catch (_: Exception) {
            ""
        }
    }

    fun startObserving(onChanged: (reason: String, threadId: String) -> Unit) {
        synchronized(observerLock) {
            if (contentObserver != null) return
            val runnable = object : Runnable {
                override fun run() {
                    synchronized(observerLock) {
                        if (debounceRunnable !== this) return
                    }
                    val threadId = lastObservedThreadId.getAndSet("")
                    onChanged(REASON_SMS_STORE_CHANGED, threadId)
                }
            }
            val observer = object : ContentObserver(mainHandler) {
                override fun onChange(selfChange: Boolean) {
                    onChange(selfChange, null)
                }

                override fun onChange(selfChange: Boolean, uri: Uri?) {
                    synchronized(observerLock) {
                        if (contentObserver !== this) return
                        val threadId = extractObservedThreadId(uri?.pathSegments)
                        if (threadId.isNotEmpty()) {
                            lastObservedThreadId.set(threadId)
                        }
                        mainHandler.removeCallbacks(runnable)
                        mainHandler.postDelayed(runnable, OBSERVER_DEBOUNCE_MS)
                    }
                }
            }
            debounceRunnable = runnable
            contentObserver = observer
            try {
                context.contentResolver.registerContentObserver(
                    Telephony.MmsSms.CONTENT_URI,
                    true,
                    observer,
                )
            } catch (e: Exception) {
                contentObserver = null
                debounceRunnable = null
                throw e
            }
        }
    }

    fun stopObserving() {
        synchronized(observerLock) {
            debounceRunnable?.let { mainHandler.removeCallbacks(it) }
            debounceRunnable = null
            lastObservedThreadId.set("")
            val observer = contentObserver ?: return
            contentObserver = null
            runCatching {
                context.contentResolver.unregisterContentObserver(observer)
            }
        }
    }

    private fun queryLatestSmsThreads(latestByThread: MutableMap<Long, ThreadCandidate>) {
        val projection = arrayOf(
            Telephony.Sms._ID,
            Telephony.Sms.THREAD_ID,
            Telephony.Sms.ADDRESS,
            Telephony.Sms.BODY,
            Telephony.Sms.DATE,
            Telephony.Sms.READ,
            Telephony.Sms.SUBSCRIPTION_ID,
        )
        context.contentResolver.query(
            Telephony.Sms.CONTENT_URI,
            projection,
            "${Telephony.Sms.TYPE} != ${Telephony.Sms.MESSAGE_TYPE_DRAFT}",
            null,
            "${Telephony.Sms.DATE} DESC, ${Telephony.Sms._ID} DESC",
        )?.use { c ->
            val idIdx = c.getColumnIndexOrThrow(Telephony.Sms._ID)
            val threadIdx = c.getColumnIndexOrThrow(Telephony.Sms.THREAD_ID)
            val addrIdx = c.getColumnIndex(Telephony.Sms.ADDRESS)
            val bodyIdx = c.getColumnIndex(Telephony.Sms.BODY)
            val dateIdx = c.getColumnIndex(Telephony.Sms.DATE)
            val readIdx = c.getColumnIndex(Telephony.Sms.READ)
            val subIdx = c.getColumnIndex(Telephony.Sms.SUBSCRIPTION_ID)

            while (c.moveToNext()) {
                val threadId = c.getLong(threadIdx)
                if (threadId < 0L || latestByThread.containsKey(threadId)) continue
                val id = c.getLong(idIdx)
                if (id < 0L) continue
                val dateMs = if (dateIdx >= 0 && !c.isNull(dateIdx)) {
                    c.getLong(dateIdx).coerceAtLeast(0L)
                } else {
                    0L
                }
                val address = if (addrIdx >= 0 && !c.isNull(addrIdx)) c.getString(addrIdx).orEmpty() else ""
                val body = if (bodyIdx >= 0 && !c.isNull(bodyIdx)) c.getString(bodyIdx).orEmpty() else ""
                val read = if (readIdx >= 0 && !c.isNull(readIdx)) c.getInt(readIdx) else 1
                val subId = if (subIdx >= 0 && !c.isNull(subIdx)) c.getInt(subIdx).coerceAtLeast(-1) else -1

                latestByThread[threadId] = ThreadCandidate(
                    threadId = threadId,
                    messageRowId = id,
                    address = address,
                    snippet = body,
                    timestampMs = dateMs,
                    isMms = false,
                    unreadHint = read == 0,
                    subId = subId,
                    msgBox = 0,
                )
            }
        }
    }

    private fun queryLatestMmsThreads(latestByThread: MutableMap<Long, ThreadCandidate>) {
        val projection = arrayOf(
            Telephony.Mms._ID,
            Telephony.Mms.THREAD_ID,
            Telephony.Mms.DATE,
            Telephony.Mms.READ,
            Telephony.Mms.MESSAGE_BOX,
            Telephony.Mms.SUBSCRIPTION_ID,
        )
        context.contentResolver.query(
            Telephony.Mms.CONTENT_URI,
            projection,
            "${Telephony.Mms.MESSAGE_BOX} != ${Telephony.Mms.MESSAGE_BOX_DRAFTS}",
            null,
            "${Telephony.Mms.DATE} DESC, ${Telephony.Mms._ID} DESC",
        )?.use { c ->
            val idIdx = c.getColumnIndexOrThrow(Telephony.Mms._ID)
            val threadIdx = c.getColumnIndexOrThrow(Telephony.Mms.THREAD_ID)
            val dateIdx = c.getColumnIndex(Telephony.Mms.DATE)
            val readIdx = c.getColumnIndex(Telephony.Mms.READ)
            val boxIdx = c.getColumnIndex(Telephony.Mms.MESSAGE_BOX)
            val subIdx = c.getColumnIndex(Telephony.Mms.SUBSCRIPTION_ID)

            val seenMmsThreads = HashSet<Long>()
            while (c.moveToNext()) {
                val threadId = c.getLong(threadIdx)
                if (threadId < 0L || !seenMmsThreads.add(threadId)) continue
                val id = c.getLong(idIdx)
                if (id < 0L) continue
                val dateSec = if (dateIdx >= 0 && !c.isNull(dateIdx)) {
                    c.getLong(dateIdx).coerceAtLeast(0L)
                } else {
                    0L
                }
                val dateMs = dateSec * 1_000L
                val existing = latestByThread[threadId]
                if (existing != null && existing.timestampMs > dateMs) continue

                val read = if (readIdx >= 0 && !c.isNull(readIdx)) c.getInt(readIdx) else 1
                val msgBox = if (boxIdx >= 0 && !c.isNull(boxIdx)) c.getInt(boxIdx) else Telephony.Mms.MESSAGE_BOX_INBOX
                val subId = if (subIdx >= 0 && !c.isNull(subIdx)) c.getInt(subIdx).coerceAtLeast(-1) else -1

                latestByThread[threadId] = ThreadCandidate(
                    threadId = threadId,
                    messageRowId = id,
                    address = "",
                    snippet = Phase3Plan1Limits.MMS_PLACEHOLDER_TEXT,
                    timestampMs = dateMs,
                    isMms = true,
                    unreadHint = read == 0,
                    subId = subId,
                    msgBox = msgBox,
                )
            }
        }
    }

    private fun queryMmsAddresses(mmsId: Long, msgBox: Int): List<String> {
        val addrUri = Telephony.Mms.CONTENT_URI.buildUpon()
            .appendPath(mmsId.toString())
            .appendPath("addr")
            .build()
        val fromList = ArrayList<String>()
        val recipientsList = ArrayList<String>()

        runCatching {
            context.contentResolver.query(
                addrUri,
                arrayOf(Telephony.Mms.Addr.ADDRESS, Telephony.Mms.Addr.TYPE),
                null,
                null,
                null,
            )?.use { c ->
                val addrIdx = c.getColumnIndex(Telephony.Mms.Addr.ADDRESS)
                val typeIdx = c.getColumnIndex(Telephony.Mms.Addr.TYPE)
                while (c.moveToNext()) {
                    val addr = if (addrIdx >= 0 && !c.isNull(addrIdx)) c.getString(addrIdx).orEmpty() else continue
                    val type = if (typeIdx >= 0 && !c.isNull(typeIdx)) c.getInt(typeIdx) else 0
                    if (addr.isBlank() || addr.equals(MMS_INSERT_ADDRESS_TOKEN, ignoreCase = true)) continue
                    when (type) {
                        MMS_ADDR_TYPE_FROM -> fromList.add(addr)
                        MMS_ADDR_TYPE_TO, MMS_ADDR_TYPE_CC -> recipientsList.add(addr)
                    }
                }
            }
        }

        return if (msgBox == Telephony.Mms.MESSAGE_BOX_INBOX) {
            if (recipientsList.size > 1) fromList + recipientsList else fromList.ifEmpty { recipientsList }
        } else {
            recipientsList.ifEmpty { fromList }
        }
    }

    private fun collectOwnPhoneNumbers(): Set<String> {
        return try {
            val manager = context.getSystemService(SubscriptionManager::class.java)
                ?: return emptySet()
            val activeList = manager.activeSubscriptionInfoList ?: return emptySet()
            val result = LinkedHashSet<String>()
            for (info in activeList) {
                val raw = runCatching {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                        manager.getPhoneNumber(info.subscriptionId)
                    } else {
                        @Suppress("DEPRECATION")
                        info.number
                    }
                }.getOrNull()?.trim()
                if (!raw.isNullOrEmpty()) {
                    result.add(raw)
                }
            }
            result
        } catch (_: SecurityException) {
            emptySet()
        } catch (_: Exception) {
            emptySet()
        }
    }

    private fun querySmsMessages(
        threadId: Long,
        limit: Int,
        cursor: ParsedSmsCursor?,
        out: MutableList<KeyedRow<SmsMessagePayload>>,
    ) {
        val selection = if (cursor == null) {
            "${Telephony.Sms.THREAD_ID} = ? AND ${Telephony.Sms.TYPE} != ${Telephony.Sms.MESSAGE_TYPE_DRAFT}"
        } else {
            "${Telephony.Sms.THREAD_ID} = ? AND ${Telephony.Sms.TYPE} != ${Telephony.Sms.MESSAGE_TYPE_DRAFT} " +
                "AND ${Telephony.Sms.DATE} <= ?"
        }
        val selectionArgs = if (cursor == null) {
            arrayOf(threadId.toString())
        } else {
            arrayOf(threadId.toString(), cursor.timestampMs.toString())
        }
        val projection = arrayOf(
            Telephony.Sms._ID,
            Telephony.Sms.TYPE,
            Telephony.Sms.BODY,
            Telephony.Sms.DATE,
            Telephony.Sms.STATUS,
            Telephony.Sms.SUBSCRIPTION_ID,
        )

        var collected = 0
        context.contentResolver.query(
            Telephony.Sms.CONTENT_URI,
            projection,
            selection,
            selectionArgs,
            "${Telephony.Sms.DATE} DESC, ${Telephony.Sms._ID} DESC",
        )?.use { c ->
            val idIdx = c.getColumnIndexOrThrow(Telephony.Sms._ID)
            val typeIdx = c.getColumnIndex(Telephony.Sms.TYPE)
            val bodyIdx = c.getColumnIndex(Telephony.Sms.BODY)
            val dateIdx = c.getColumnIndex(Telephony.Sms.DATE)
            val statusIdx = c.getColumnIndex(Telephony.Sms.STATUS)
            val subIdx = c.getColumnIndex(Telephony.Sms.SUBSCRIPTION_ID)

            while (c.moveToNext() && collected < limit + 1) {
                val id = c.getLong(idIdx)
                if (id < 0L) continue
                val dateMs = if (dateIdx >= 0 && !c.isNull(dateIdx)) {
                    c.getLong(dateIdx).coerceAtLeast(0L)
                } else {
                    0L
                }
                val tieBreaker = encodeMessageTieBreaker(isMms = false, rowId = id)
                if (!matchesKeysetCursor(dateMs, tieBreaker, cursor)) continue

                val type = if (typeIdx >= 0 && !c.isNull(typeIdx)) c.getInt(typeIdx) else Telephony.Sms.MESSAGE_TYPE_INBOX
                val body = if (bodyIdx >= 0 && !c.isNull(bodyIdx)) c.getString(bodyIdx).orEmpty() else ""
                val rawStatus = if (statusIdx >= 0 && !c.isNull(statusIdx)) c.getInt(statusIdx) else Telephony.Sms.STATUS_NONE
                val subId = if (subIdx >= 0 && !c.isNull(subIdx)) c.getInt(subIdx).coerceAtLeast(-1) else -1

                val direction = if (type == Telephony.Sms.MESSAGE_TYPE_INBOX) "incoming" else "outgoing"
                val status = when {
                    type == Telephony.Sms.MESSAGE_TYPE_INBOX -> "received"
                    type == Telephony.Sms.MESSAGE_TYPE_FAILED -> "failed"
                    type == Telephony.Sms.MESSAGE_TYPE_OUTBOX ||
                        type == Telephony.Sms.MESSAGE_TYPE_QUEUED -> "sending"
                    type == Telephony.Sms.MESSAGE_TYPE_SENT &&
                        rawStatus == Telephony.Sms.STATUS_COMPLETE -> "delivered"
                    else -> "sent"
                }

                out.add(
                    KeyedRow(
                        timestampMs = dateMs,
                        tieBreaker = tieBreaker,
                        item = SmsMessagePayload(
                            msgId = formatMessageId(isMms = false, rowId = id),
                            threadId = threadId.toString(),
                            direction = direction,
                            body = body,
                            timestampMs = dateMs,
                            isMms = false,
                            status = status,
                            subId = subId,
                        ),
                    ),
                )
                collected++
            }
        }
    }

    private fun queryMmsMessages(
        threadId: Long,
        limit: Int,
        cursor: ParsedSmsCursor?,
        out: MutableList<KeyedRow<SmsMessagePayload>>,
    ) {
        val selection = if (cursor == null) {
            "${Telephony.Mms.THREAD_ID} = ? AND ${Telephony.Mms.MESSAGE_BOX} != ${Telephony.Mms.MESSAGE_BOX_DRAFTS}"
        } else {
            "${Telephony.Mms.THREAD_ID} = ? AND ${Telephony.Mms.MESSAGE_BOX} != ${Telephony.Mms.MESSAGE_BOX_DRAFTS} " +
                "AND ${Telephony.Mms.DATE} <= ?"
        }
        val selectionArgs = if (cursor == null) {
            arrayOf(threadId.toString())
        } else {
            arrayOf(threadId.toString(), (cursor.timestampMs / 1_000L).toString())
        }
        val projection = arrayOf(
            Telephony.Mms._ID,
            Telephony.Mms.MESSAGE_BOX,
            Telephony.Mms.DATE,
            Telephony.Mms.SUBSCRIPTION_ID,
        )

        var collected = 0
        context.contentResolver.query(
            Telephony.Mms.CONTENT_URI,
            projection,
            selection,
            selectionArgs,
            "${Telephony.Mms.DATE} DESC, ${Telephony.Mms._ID} DESC",
        )?.use { c ->
            val idIdx = c.getColumnIndexOrThrow(Telephony.Mms._ID)
            val boxIdx = c.getColumnIndex(Telephony.Mms.MESSAGE_BOX)
            val dateIdx = c.getColumnIndex(Telephony.Mms.DATE)
            val subIdx = c.getColumnIndex(Telephony.Mms.SUBSCRIPTION_ID)

            while (c.moveToNext() && collected < limit + 1) {
                val id = c.getLong(idIdx)
                if (id < 0L) continue
                val dateSec = if (dateIdx >= 0 && !c.isNull(dateIdx)) {
                    c.getLong(dateIdx).coerceAtLeast(0L)
                } else {
                    0L
                }
                val dateMs = dateSec * 1_000L
                val tieBreaker = encodeMessageTieBreaker(isMms = true, rowId = id)
                if (!matchesKeysetCursor(dateMs, tieBreaker, cursor)) continue

                val msgBox = if (boxIdx >= 0 && !c.isNull(boxIdx)) {
                    c.getInt(boxIdx)
                } else {
                    Telephony.Mms.MESSAGE_BOX_INBOX
                }
                val subId = if (subIdx >= 0 && !c.isNull(subIdx)) c.getInt(subIdx).coerceAtLeast(-1) else -1
                val direction = if (msgBox == Telephony.Mms.MESSAGE_BOX_INBOX) "incoming" else "outgoing"
                val status = if (direction == "incoming") "received" else "sent"

                out.add(
                    KeyedRow(
                        timestampMs = dateMs,
                        tieBreaker = tieBreaker,
                        item = SmsMessagePayload(
                            msgId = formatMessageId(isMms = true, rowId = id),
                            threadId = threadId.toString(),
                            direction = direction,
                            body = Phase3Plan1Limits.MMS_PLACEHOLDER_TEXT,
                            timestampMs = dateMs,
                            isMms = true,
                            status = status,
                            subId = subId,
                        ),
                    ),
                )
                collected++
            }
        }
    }

    companion object {
        const val OBSERVER_DEBOUNCE_MS = 750L
        const val REASON_SMS_STORE_CHANGED = "sms_store_changed"
    }
}
