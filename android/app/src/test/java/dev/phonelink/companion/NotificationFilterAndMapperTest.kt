package dev.phonelink.companion

import dev.phonelink.companion.notifications.NotificationFilterPolicy
import dev.phonelink.companion.notifications.NotificationMapper
import dev.phonelink.companion.notifications.RawNotificationData
import dev.phonelink.companion.notifications.SELF_PACKAGE
import dev.phonelink.companion.notifications.buildBoundedNotificationAppsPayload
import dev.phonelink.companion.notifications.shouldRequestNotificationRebind
import dev.phonelink.companion.notifications.shouldSuppressCallNotification
import dev.phonelink.companion.notifications.shouldSuppressPostedSmsNotification
import dev.phonelink.companion.sms.SmsNotificationDeduper
import dev.phonelink.companion.protocol.AppFilterEntryPayload
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.NotificationItemPayload
import dev.phonelink.companion.protocol.Plan2Limits
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Base64

class NotificationFilterAndMapperTest {

    private fun sampleRaw(
        key: String = "0|com.whatsapp|101|null|1001",
        packageName: String = "com.whatsapp",
        appName: String = "WhatsApp",
        title: String = "Alice",
        body: String = "Dinner at 7? 🍜",
        postTime: Long = 1_733_068_795_000L,
        clearable: Boolean = true,
        ongoing: Boolean = false,
        isGroupSummary: Boolean = false,
        canReply: Boolean = true,
        replyLabel: String = "Reply",
        category: String = "",
    ): RawNotificationData = RawNotificationData(
        key = key,
        packageName = packageName,
        appName = appName,
        title = title,
        body = body,
        postTime = postTime,
        clearable = clearable,
        ongoing = ongoing,
        isGroupSummary = isGroupSummary,
        canReply = canReply,
        replyLabel = replyLabel,
        category = category,
    )

    private fun syntheticPngBase64(rawSizeBytes: Int): String {
        val bytes = ByteArray(rawSizeBytes) { index -> (index % 251).toByte() }
        val pngHeader = byteArrayOf(
            0x89.toByte(),
            0x50,
            0x4E,
            0x47,
            0x0D,
            0x0A,
            0x1A,
            0x0A,
        )
        System.arraycopy(pngHeader, 0, bytes, 0, minOf(pngHeader.size, bytes.size))
        return Base64.getEncoder().encodeToString(bytes)
    }

    @Test
    fun selfPackageIsAlwaysBlockedRegardlessOfPolicyOrOverrides() {
        val defaultAllowPolicy = NotificationFilterPolicy(defaultAllow = true)
        assertFalse(defaultAllowPolicy.isAllowed(SELF_PACKAGE))
        assertFalse(defaultAllowPolicy.isAllowed(""))
        assertFalse(defaultAllowPolicy.isAllowed("   "))
        assertTrue(defaultAllowPolicy.isAllowed("com.whatsapp"))

        val explicitSelfOverride = NotificationFilterPolicy(
            defaultAllow = true,
            overrides = mapOf(SELF_PACKAGE to true, "com.whatsapp" to false),
        )
        assertFalse(explicitSelfOverride.isAllowed(SELF_PACKAGE))
        assertFalse(explicitSelfOverride.isAllowed("com.whatsapp"))

        val updated = defaultAllowPolicy.withUpdate(
            defaultAllow = true,
            overrides = mapOf(
                SELF_PACKAGE to true,
                "" to true,
                "com.whatsapp" to true,
                "com.instagram.android" to false,
            ),
        )
        assertFalse(updated.isAllowed(SELF_PACKAGE))
        assertFalse(updated.overrides.containsKey(SELF_PACKAGE))
        assertFalse(updated.overrides.containsKey(""))
        assertEquals(listOf("com.instagram.android", "com.whatsapp"), updated.overrides.keys.toList())

        val afterSetAppAllowed = updated.withAppAllowed(SELF_PACKAGE, true)
        assertFalse(afterSetAppAllowed.isAllowed(SELF_PACKAGE))
        assertEquals(updated.overrides, afterSetAppAllowed.overrides)

        val toggledSameAsDefault = updated.withAppAllowed("com.instagram.android", true)
        assertFalse(toggledSameAsDefault.overrides.containsKey("com.instagram.android"))
    }

    @Test
    fun mapperFiltersExclusionsTruncatesDeduplicatesAndCapsSyncList() {
        val policy = NotificationFilterPolicy(
            defaultAllow = true,
            overrides = mapOf("com.instagram.android" to false),
        )

        assertTrue(NotificationMapper.shouldInclude(sampleRaw(), policy))
        assertFalse(NotificationMapper.shouldInclude(sampleRaw(key = "  "), policy))
        assertFalse(NotificationMapper.shouldInclude(sampleRaw(packageName = SELF_PACKAGE), policy))
        assertFalse(NotificationMapper.shouldInclude(sampleRaw(packageName = "com.instagram.android"), policy))
        assertFalse(NotificationMapper.shouldInclude(sampleRaw(isGroupSummary = true), policy))
        assertFalse(NotificationMapper.shouldInclude(sampleRaw(ongoing = true, clearable = false), policy))
        assertTrue(NotificationMapper.shouldInclude(sampleRaw(ongoing = true, clearable = true), policy))
        assertFalse(NotificationMapper.shouldInclude(sampleRaw(title = " ", body = "\n"), policy))
        assertTrue(NotificationMapper.shouldInclude(sampleRaw(title = "Hello", body = ""), policy))

        val longTitle = "A\u0000" + "T".repeat(700)
        val longBody = "B\u0000" + "X".repeat(2500)
        val payload = NotificationMapper.toPayload(
            sampleRaw(title = longTitle, body = longBody, appName = "App\u0000Name", replyLabel = "Rep\u0000ly"),
            iconPngB64 = "ZmFrZQ==",
        )
        assertFalse(payload.title.contains('\u0000'))
        assertFalse(payload.body.contains('\u0000'))
        assertEquals("AppName", payload.appName)
        assertEquals("Reply", payload.replyLabel)
        assertEquals(Plan2Limits.MAX_TITLE_CHARS, payload.title.length)
        assertEquals(Plan2Limits.MAX_BODY_CHARS, payload.body.length)

        assertFalse(NotificationMapper.isDuplicate(null, payload))
        assertTrue(NotificationMapper.isDuplicate(payload, payload.copy(iconPngB64 = "", canReply = false)))
        assertFalse(NotificationMapper.isDuplicate(payload, payload.copy(postTime = payload.postTime + 1)))
        assertFalse(NotificationMapper.isDuplicate(payload, payload.copy(body = "Changed")))

        val items = (1..125).map { idx ->
            NotificationItemPayload(
                key = "k-%03d".format(idx),
                packageName = "com.example.app",
                appName = "App",
                title = "Title $idx",
                body = "Body $idx",
                postTime = 1_000_000L + idx,
                iconPngB64 = "ZmFrZQ==",
            )
        }
        val syncList = NotificationMapper.buildSyncList(items)
        assertEquals(Plan2Limits.MAX_SYNC_NOTIFICATIONS, syncList.size)
        assertEquals("k-125", syncList.first().key)
        assertEquals("k-026", syncList.last().key)
        assertTrue(syncList.all { it.iconPngB64.isEmpty() })

        val tied = listOf(
            NotificationItemPayload("k-b", "com.a", "A", "T", "B", postTime = 500L),
            NotificationItemPayload("k-a", "com.a", "A", "T", "B", postTime = 500L),
        )
        assertEquals(listOf("k-a", "k-b"), NotificationMapper.buildSyncList(tied).map { it.key })
    }

    @Test
    fun boundedNotificationAppsPayloadStaysWithin768KbWith250Apps() {
        val sixKibIcon = syntheticPngBase64(6 * 1024)
        val rawEntries = (1..250).map { idx ->
            AppFilterEntryPayload(
                packageName = "com.example.app%03d".format(idx),
                appName = "Example App %03d".format(idx),
                allowed = idx % 2 == 0,
                iconPngB64 = sixKibIcon,
            )
        }

        val bounded = buildBoundedNotificationAppsPayload(
            defaultAllow = true,
            rawEntries = rawEntries,
        )

        assertEquals(250, bounded.apps.size)
        assertEquals(
            rawEntries.map { it.packageName },
            bounded.apps.map { it.packageName },
        )

        val encodedFrame = FrameCodec.encode(bounded.toEnvelope())
        assertTrue(
            "Expected encoded frame <= ${Plan2Limits.MAX_APPS_FRAME_BYTES}, got ${encodedFrame.size}",
            encodedFrame.size <= Plan2Limits.MAX_APPS_FRAME_BYTES,
        )
        assertTrue(encodedFrame.size < FrameCodec.MAX_FRAME_BYTES)

        val withIconCount = bounded.apps.count { it.iconPngB64.isNotEmpty() }
        val withoutIconCount = bounded.apps.count { it.iconPngB64.isEmpty() }
        assertTrue("Expected some icons to fit in budget", withIconCount > 0)
        assertTrue("Expected overflow icons to be dropped", withoutIconCount > 0)
    }

    @Test
    fun boundedNotificationAppsPayloadDropsOversizedAndInvalidIconsSafely() {
        val oversizedIcon = syntheticPngBase64(Plan2Limits.MAX_ICON_RAW_BYTES + 1)
        val validIcon = syntheticPngBase64(512)
        val rawEntries = listOf(
            AppFilterEntryPayload("com.a", "A", true, oversizedIcon),
            AppFilterEntryPayload("com.b", "B", true, "not-valid-base64!!!"),
            AppFilterEntryPayload("com.c", "C", false, validIcon),
        )

        val bounded = buildBoundedNotificationAppsPayload(
            defaultAllow = true,
            rawEntries = rawEntries,
        )

        assertEquals(3, bounded.apps.size)
        assertEquals("", bounded.apps[0].iconPngB64)
        assertEquals("", bounded.apps[1].iconPngB64)
        assertEquals(validIcon, bounded.apps[2].iconPngB64)
    }

    @Test
    fun shouldRequestNotificationRebindOnlyWhenDisconnectedWithAccess() {
        assertTrue(shouldRequestNotificationRebind(listenerConnected = false, hasNotificationAccess = true))
        assertFalse(shouldRequestNotificationRebind(listenerConnected = true, hasNotificationAccess = true))
        assertFalse(shouldRequestNotificationRebind(listenerConnected = false, hasNotificationAccess = false))
        assertFalse(shouldRequestNotificationRebind(listenerConnected = true, hasNotificationAccess = false))
    }

    @Test
    fun groupSummaryAndNonClearableOngoingDoNotConsumeSmsDeduperToken() {
        val policy = NotificationFilterPolicy(defaultAllow = true)
        val deduper = SmsNotificationDeduper(windowMs = 10_000L, clock = { 1_000L })
        val smsPkg = "com.google.android.apps.messaging"
        deduper.recordIncomingSms("+15551234567", "Dinner at 7?")

        val summary = sampleRaw(
            key = "0|$smsPkg|1|summary|1001",
            packageName = smsPkg,
            title = "+15551234567",
            body = "Dinner at 7?",
            isGroupSummary = true,
        )
        assertFalse(
            shouldSuppressPostedSmsNotification(
                raw = summary,
                policy = policy,
                smsSyncActive = true,
                hasSmsPermission = true,
                defaultSmsPackage = smsPkg,
                smsDeduper = deduper,
            ),
        )

        val ongoing = sampleRaw(
            key = "0|$smsPkg|2|ongoing|1001",
            packageName = smsPkg,
            title = "+15551234567",
            body = "Dinner at 7?",
            ongoing = true,
            clearable = false,
        )
        assertFalse(
            shouldSuppressPostedSmsNotification(
                raw = ongoing,
                policy = policy,
                smsSyncActive = true,
                hasSmsPermission = true,
                defaultSmsPackage = smsPkg,
                smsDeduper = deduper,
            ),
        )

        val childSms = sampleRaw(
            key = "0|$smsPkg|3|null|1001",
            packageName = smsPkg,
            title = "+15551234567",
            body = "Dinner at 7?",
            isGroupSummary = false,
            ongoing = false,
            clearable = true,
        )
        assertTrue(
            shouldSuppressPostedSmsNotification(
                raw = childSms,
                policy = policy,
                smsSyncActive = true,
                hasSmsPermission = true,
                defaultSmsPackage = smsPkg,
                smsDeduper = deduper,
            ),
        )

        // One-shot token is now consumed by the real child notification.
        assertFalse(
            shouldSuppressPostedSmsNotification(
                raw = childSms,
                policy = policy,
                smsSyncActive = true,
                hasSmsPermission = true,
                defaultSmsPackage = smsPkg,
                smsDeduper = deduper,
            ),
        )
    }

    @Test
    fun callNotificationDedupSuppressesOnlyActiveCallCategoryAndNeverMissedCalls() {
        val policy = NotificationFilterPolicy(defaultAllow = true)
        val dialerPkg = "com.android.dialer"

        val ongoingCall = sampleRaw(
            key = "0|$dialerPkg|10|call|1001",
            packageName = dialerPkg,
            title = "Alice",
            body = "Incoming call",
            ongoing = true,
            clearable = true,
            category = "call",
        )
        assertTrue(
            shouldSuppressCallNotification(
                raw = ongoingCall,
                policy = policy,
                callsSyncActive = true,
                hasPhonePermission = true,
                isCallRingingOrActive = true,
            ),
        )
        assertFalse(
            shouldSuppressCallNotification(
                raw = ongoingCall,
                policy = policy,
                callsSyncActive = true,
                hasPhonePermission = true,
                isCallRingingOrActive = false,
            ),
        )
        assertFalse(
            shouldSuppressCallNotification(
                raw = ongoingCall,
                policy = policy,
                callsSyncActive = true,
                hasPhonePermission = false,
                isCallRingingOrActive = true,
            ),
        )
        assertFalse(
            shouldSuppressCallNotification(
                raw = ongoingCall,
                policy = policy,
                callsSyncActive = false,
                hasPhonePermission = true,
                isCallRingingOrActive = true,
            ),
        )

        val missedCall = sampleRaw(
            key = "0|$dialerPkg|11|missed|1001",
            packageName = dialerPkg,
            title = "Missed call",
            body = "Alice",
            ongoing = false,
            clearable = true,
            category = "missed_call",
        )
        assertFalse(
            shouldSuppressCallNotification(
                raw = missedCall,
                policy = policy,
                callsSyncActive = true,
                hasPhonePermission = true,
                isCallRingingOrActive = true,
            ),
        )

        val groupSummaryCall = ongoingCall.copy(isGroupSummary = true)
        assertFalse(NotificationMapper.shouldInclude(groupSummaryCall, policy))
        assertFalse(
            shouldSuppressCallNotification(
                raw = groupSummaryCall,
                policy = policy,
                callsSyncActive = true,
                hasPhonePermission = true,
                isCallRingingOrActive = true,
            ),
        )
    }
}
