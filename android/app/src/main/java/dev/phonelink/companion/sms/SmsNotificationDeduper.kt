package dev.phonelink.companion.sms

/**
 * Extracts ASCII digits and keeps up to the trailing 10 digits so international
 * prefixes and formatting differences normalize consistently.
 */
fun normalizeAddressDigits(raw: String): String {
    val digits = buildString(raw.length) {
        for (ch in raw) {
            if (ch in '0'..'9') append(ch)
        }
    }
    return if (digits.length > 10) digits.substring(digits.length - 10) else digits
}

/**
 * Selectively deduplicates notifications posted by Android's default SMS app
 * when PhoneLink already received the matching `SMS_RECEIVED` broadcast.
 *
 * Never blanket-suppresses the default SMS package: unmatched RCS or MMS
 * notifications always pass through. Each recorded SMS match is consumed once.
 */
class SmsNotificationDeduper(
    private val windowMs: Long = DEFAULT_WINDOW_MS,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private data class RecordedSms(
        val senderDigits: String,
        val normalizedBody: String,
        val recordedAtMs: Long,
    )

    private val lock = Any()
    private val pending = ArrayDeque<RecordedSms>()

    fun recordIncomingSms(sender: String, body: String) {
        val senderDigits = normalizeAddressDigits(sender)
        val normalizedBody = body.trim()
        if (senderDigits.isEmpty() && normalizedBody.isEmpty()) return

        val now = clock()
        synchronized(lock) {
            pruneExpiredLocked(now)
            pending.addLast(
                RecordedSms(
                    senderDigits = senderDigits,
                    normalizedBody = normalizedBody,
                    recordedAtMs = now,
                ),
            )
            while (pending.size > MAX_PENDING_ENTRIES) {
                pending.removeFirst()
            }
        }
    }

    fun shouldSuppressNotification(
        packageName: String,
        defaultSmsPackage: String?,
        title: String,
        body: String,
    ): Boolean {
        if (defaultSmsPackage.isNullOrBlank() || packageName != defaultSmsPackage) {
            return false
        }

        val normalizedBody = body.trim()
        if (normalizedBody.isEmpty()) {
            return false
        }
        val titleDigits = normalizeAddressDigits(title)
        val now = clock()

        synchronized(lock) {
            pruneExpiredLocked(now)
            val iterator = pending.iterator()
            while (iterator.hasNext()) {
                val entry = iterator.next()
                if (entry.normalizedBody.isEmpty() || entry.normalizedBody != normalizedBody) {
                    continue
                }
                val senderMatches = if (titleDigits.length >= MIN_NUMERIC_TITLE_DIGITS) {
                    entry.senderDigits.isNotEmpty() && titleDigits == entry.senderDigits
                } else {
                    true
                }
                if (senderMatches) {
                    iterator.remove()
                    return true
                }
            }
            return false
        }
    }

    fun clear() {
        synchronized(lock) {
            pending.clear()
        }
    }

    private fun pruneExpiredLocked(now: Long) {
        val iterator = pending.iterator()
        while (iterator.hasNext()) {
            val entry = iterator.next()
            val age = now - entry.recordedAtMs
            if (age < 0L || age >= windowMs) {
                iterator.remove()
            }
        }
    }

    companion object {
        const val DEFAULT_WINDOW_MS = 10_000L
        private const val MAX_PENDING_ENTRIES = 64
        private const val MIN_NUMERIC_TITLE_DIGITS = 4
    }
}
