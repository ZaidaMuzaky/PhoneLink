package dev.phonelink.companion.notifications

import dev.phonelink.companion.protocol.NotificationItemPayload
import dev.phonelink.companion.protocol.Plan2Limits

data class RawNotificationData(
    val key: String,
    val packageName: String,
    val appName: String,
    val title: String,
    val body: String,
    val postTime: Long,
    val clearable: Boolean,
    val ongoing: Boolean,
    val isGroupSummary: Boolean,
    val canReply: Boolean,
    val replyLabel: String,
    val category: String = "",
)

object NotificationMapper {

    fun shouldInclude(raw: RawNotificationData, policy: NotificationFilterPolicy): Boolean {
        if (raw.key.isBlank()) return false
        if (!policy.isAllowed(raw.packageName)) return false
        if (raw.isGroupSummary) return false
        if (raw.ongoing && !raw.clearable) return false
        if (raw.title.isBlank() && raw.body.isBlank()) return false
        return true
    }

    fun toPayload(raw: RawNotificationData, iconPngB64: String = ""): NotificationItemPayload =
        NotificationItemPayload(
            key = raw.key,
            packageName = raw.packageName,
            appName = sanitize(raw.appName),
            title = sanitize(raw.title).take(Plan2Limits.MAX_TITLE_CHARS),
            body = sanitize(raw.body).take(Plan2Limits.MAX_BODY_CHARS),
            postTime = raw.postTime,
            clearable = raw.clearable,
            ongoing = raw.ongoing,
            canReply = raw.canReply,
            replyLabel = sanitize(raw.replyLabel),
            iconPngB64 = iconPngB64,
        )

    fun isDuplicate(previous: NotificationItemPayload?, next: NotificationItemPayload): Boolean {
        if (previous == null) return false
        return previous.key == next.key &&
            previous.title == next.title &&
            previous.body == next.body &&
            previous.postTime == next.postTime
    }

    fun buildSyncList(
        items: List<NotificationItemPayload>,
        limit: Int = Plan2Limits.MAX_SYNC_NOTIFICATIONS,
    ): List<NotificationItemPayload> {
        val safeLimit = limit.coerceAtLeast(0)
        return items
            .sortedWith(
                compareByDescending<NotificationItemPayload> { it.postTime }
                    .thenBy { it.key },
            )
            .take(safeLimit)
            .map { it.copy(iconPngB64 = "") }
    }

    private fun sanitize(value: String): String = value.replace("\u0000", "")
}
