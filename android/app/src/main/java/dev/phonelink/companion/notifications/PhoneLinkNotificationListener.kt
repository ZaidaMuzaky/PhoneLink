package dev.phonelink.companion.notifications

import android.app.Notification
import android.app.PendingIntent
import android.app.RemoteInput
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.provider.Telephony
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationManagerCompat
import dev.phonelink.companion.protocol.NotificationItemPayload
import dev.phonelink.companion.sms.SmsNotificationDeduper
import dev.phonelink.companion.ui.PermissionChecker
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

sealed interface NotificationBridgeEvent {
    data object ListenerConnected : NotificationBridgeEvent
    data object ListenerDisconnected : NotificationBridgeEvent
    data class Posted(val item: NotificationItemPayload) : NotificationBridgeEvent
    data class Removed(val key: String) : NotificationBridgeEvent
}

private data class ExtractedNotification(
    val raw: RawNotificationData,
    val replyAction: Pair<PendingIntent, RemoteInput>?,
)

internal fun shouldRequestNotificationRebind(
    listenerConnected: Boolean,
    hasNotificationAccess: Boolean,
): Boolean = !listenerConnected && hasNotificationAccess

internal fun shouldSuppressPostedSmsNotification(
    raw: RawNotificationData,
    policy: NotificationFilterPolicy,
    smsSyncActive: Boolean,
    hasSmsPermission: Boolean,
    defaultSmsPackage: String?,
    smsDeduper: SmsNotificationDeduper,
): Boolean {
    if (!NotificationMapper.shouldInclude(raw, policy)) return false
    if (!smsSyncActive || !hasSmsPermission) return false
    return smsDeduper.shouldSuppressNotification(
        raw.packageName,
        defaultSmsPackage,
        raw.title,
        raw.body,
    )
}

internal const val CATEGORY_CALL_VALUE = "call"

internal fun shouldSuppressCallNotification(
    raw: RawNotificationData,
    policy: NotificationFilterPolicy,
    callsSyncActive: Boolean,
    hasPhonePermission: Boolean,
    isCallRingingOrActive: Boolean,
): Boolean {
    if (!NotificationMapper.shouldInclude(raw, policy)) return false
    if (!callsSyncActive || !hasPhonePermission || !isCallRingingOrActive) return false
    return raw.category == CATEGORY_CALL_VALUE
}

object NotificationBridge {

    private val _isConnected = MutableStateFlow(false)
    val isConnected: StateFlow<Boolean> = _isConnected.asStateFlow()

    val smsDeduper = SmsNotificationDeduper()
    private val smsSyncActive = AtomicBoolean(false)
    private val callsSyncActive = AtomicBoolean(false)
    private val callRingingOrActive = AtomicBoolean(false)

    fun setSmsSyncActive(active: Boolean) {
        smsSyncActive.set(active)
    }

    fun isSmsSyncActive(): Boolean = smsSyncActive.get()

    fun setCallsSyncActive(active: Boolean) {
        callsSyncActive.set(active)
    }

    fun isCallsSyncActive(): Boolean = callsSyncActive.get()

    fun setCallRingingOrActive(active: Boolean) {
        callRingingOrActive.set(active)
    }

    fun isCallRingingOrActive(): Boolean = callRingingOrActive.get()

    fun requestRebindIfNeeded(context: Context): Boolean {
        val appContext = context.applicationContext ?: context
        val hasAccess = NotificationManagerCompat
            .getEnabledListenerPackages(appContext)
            .contains(appContext.packageName)
        if (!shouldRequestNotificationRebind(isConnected.value, hasAccess)) {
            return false
        }
        val component = ComponentName(
            appContext,
            PhoneLinkNotificationListener::class.java,
        )
        return runCatching {
            NotificationListenerService.requestRebind(component)
            true
        }.getOrDefault(false)
    }

    private val _events = MutableSharedFlow<NotificationBridgeEvent>(
        replay = 0,
        extraBufferCapacity = 64,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val events: SharedFlow<NotificationBridgeEvent> = _events.asSharedFlow()

    private val listenerRef = AtomicReference<PhoneLinkNotificationListener?>(null)
    private val forwardedKeys = ConcurrentHashMap.newKeySet<String>()
    private val lastSentByKey = ConcurrentHashMap<String, NotificationItemPayload>()
    private val replyActions = ConcurrentHashMap<String, Pair<PendingIntent, RemoteInput>>()

    internal fun onListenerConnected(listener: PhoneLinkNotificationListener) {
        listenerRef.set(listener)
        _isConnected.value = true
        _events.tryEmit(NotificationBridgeEvent.ListenerConnected)
    }

    internal fun onListenerDisconnected(listener: PhoneLinkNotificationListener) {
        if (listenerRef.compareAndSet(listener, null)) {
            _isConnected.value = false
            forwardedKeys.clear()
            lastSentByKey.clear()
            replyActions.clear()
            _events.tryEmit(NotificationBridgeEvent.ListenerDisconnected)
        }
    }

    private fun removeForwarded(key: String) {
        if (key.isNotBlank() && forwardedKeys.remove(key)) {
            lastSentByKey.remove(key)
            replyActions.remove(key)
            _events.tryEmit(NotificationBridgeEvent.Removed(key))
        }
    }

    internal fun handleNotificationPosted(
        sbn: StatusBarNotification?,
        filterStore: NotificationFilterStore,
        appCatalog: AppCatalogProvider,
        context: Context? = null,
    ) {
        if (sbn == null) return
        val extracted = extractNotification(sbn, appCatalog)
        val raw = extracted.raw
        val policy = filterStore.policy.value

        if (!NotificationMapper.shouldInclude(raw, policy)) {
            removeForwarded(raw.key)
            return
        }

        if (context != null &&
            callsSyncActive.get() &&
            callRingingOrActive.get() &&
            PermissionChecker.checkPhoneStatePermission(context) &&
            shouldSuppressCallNotification(
                raw = raw,
                policy = policy,
                callsSyncActive = true,
                hasPhonePermission = true,
                isCallRingingOrActive = true,
            )
        ) {
            removeForwarded(raw.key)
            return
        }

        if (context != null &&
            smsSyncActive.get() &&
            PermissionChecker.checkSmsPermission(context)
        ) {
            val defaultSmsPkg = runCatching { Telephony.Sms.getDefaultSmsPackage(context) }.getOrNull()
            if (shouldSuppressPostedSmsNotification(
                    raw = raw,
                    policy = policy,
                    smsSyncActive = true,
                    hasSmsPermission = true,
                    defaultSmsPackage = defaultSmsPkg,
                    smsDeduper = smsDeduper,
                )
            ) {
                return
            }
        }

        if (extracted.replyAction != null) {
            replyActions[raw.key] = extracted.replyAction
        } else {
            replyActions.remove(raw.key)
        }

        val candidate = NotificationMapper.toPayload(raw, iconPngB64 = "")
        if (NotificationMapper.isDuplicate(lastSentByKey[raw.key], candidate)) {
            return
        }

        val iconB64 = appCatalog.encodeAppIconBase64(raw.packageName)
        val item = NotificationMapper.toPayload(raw, iconPngB64 = iconB64)
        forwardedKeys.add(item.key)
        lastSentByKey[item.key] = item
        _events.tryEmit(NotificationBridgeEvent.Posted(item))
    }

    internal fun handleNotificationRemoved(sbn: StatusBarNotification?) {
        val key = sbn?.key ?: return
        if (key.isBlank()) return
        lastSentByKey.remove(key)
        replyActions.remove(key)
        if (forwardedKeys.remove(key)) {
            _events.tryEmit(NotificationBridgeEvent.Removed(key))
        }
    }

    fun getActiveSnapshot(
        filterStore: NotificationFilterStore,
        appCatalog: AppCatalogProvider,
    ): List<NotificationItemPayload> {
        val listener = listenerRef.get() ?: return emptyList()
        val active = runCatching { listener.activeNotifications }.getOrNull() ?: return emptyList()
        val policy = filterStore.policy.value

        val includedItems = mutableListOf<NotificationItemPayload>()
        val extractedReplies = hashMapOf<String, Pair<PendingIntent, RemoteInput>>()

        for (sbn in active) {
            if (sbn == null) continue
            val extracted = extractNotification(sbn, appCatalog)
            val raw = extracted.raw
            if (!NotificationMapper.shouldInclude(raw, policy)) {
                continue
            }
            val payload = NotificationMapper.toPayload(raw, iconPngB64 = "")
            includedItems.add(payload)
            if (extracted.replyAction != null) {
                extractedReplies[raw.key] = extracted.replyAction
            }
        }

        val syncList = NotificationMapper.buildSyncList(includedItems)
        val syncKeys = syncList.mapTo(hashSetOf()) { it.key }

        forwardedKeys.retainAll(syncKeys)
        forwardedKeys.addAll(syncKeys)

        lastSentByKey.keys.retainAll(syncKeys)
        for (item in syncList) {
            lastSentByKey[item.key] = item
        }

        replyActions.keys.retainAll(syncKeys)
        for (key in syncKeys) {
            val action = extractedReplies[key]
            if (action != null) {
                replyActions[key] = action
            } else {
                replyActions.remove(key)
            }
        }

        return syncList
    }

    fun dismiss(key: String): Boolean {
        if (key.isBlank()) return false
        forwardedKeys.remove(key)
        lastSentByKey.remove(key)
        replyActions.remove(key)
        val listener = listenerRef.get() ?: return false
        return runCatching {
            listener.cancelNotification(key)
            true
        }.getOrDefault(false)
    }

    fun reply(context: Context, key: String, text: String): Boolean {
        if (key.isBlank() || text.isBlank()) return false
        val (pendingIntent, remoteInput) = replyActions[key] ?: return false
        val intent = Intent()
        val results = Bundle().apply {
            putCharSequence(remoteInput.resultKey, text)
        }
        RemoteInput.addResultsToIntent(arrayOf(remoteInput), intent, results)
        return runCatching {
            pendingIntent.send(context, 0, intent)
            true
        }.getOrDefault(false)
    }

    private fun extractNotification(
        sbn: StatusBarNotification,
        appCatalog: AppCatalogProvider,
    ): ExtractedNotification {
        val notification = sbn.notification
        val extras = notification.extras
        val key = sbn.key.orEmpty()
        val packageName = sbn.packageName.orEmpty()
        val appName = appCatalog.resolveAppName(packageName)

        val title = extras?.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val body = extractBody(extras)

        val replyAction = findFreeFormReplyAction(notification)
        val replyLabel = replyAction?.let { (_, remoteInput, label) ->
            label.ifBlank { remoteInput.label?.toString().orEmpty() }.ifBlank { "Reply" }
        } ?: ""

        val raw = RawNotificationData(
            key = key,
            packageName = packageName,
            appName = appName,
            title = title,
            body = body,
            postTime = sbn.postTime,
            clearable = sbn.isClearable,
            ongoing = sbn.isOngoing || (notification.flags and Notification.FLAG_ONGOING_EVENT) != 0,
            isGroupSummary = (notification.flags and Notification.FLAG_GROUP_SUMMARY) != 0,
            canReply = replyAction != null,
            replyLabel = replyLabel,
            category = notification.category.orEmpty(),
        )
        return ExtractedNotification(
            raw = raw,
            replyAction = replyAction?.let { it.first to it.second },
        )
    }

    private fun extractBody(extras: Bundle?): String {
        if (extras == null) return ""
        val bigText = extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString().orEmpty()
        if (bigText.isNotBlank()) return bigText
        val text = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty()
        if (text.isNotBlank()) return text
        val lines = extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)
        if (lines != null && lines.isNotEmpty()) {
            val joined = lines.mapNotNull { it?.toString()?.takeIf(String::isNotBlank) }
                .joinToString(separator = "\n")
            if (joined.isNotBlank()) return joined
        }
        return ""
    }

    private fun findFreeFormReplyAction(
        notification: Notification,
    ): Triple<PendingIntent, RemoteInput, String>? {
        val actions = notification.actions ?: return null
        for (action in actions) {
            val pendingIntent = action.actionIntent ?: continue
            val remoteInputs = action.remoteInputs ?: continue
            val freeForm = remoteInputs.firstOrNull { it.allowFreeFormInput } ?: continue
            val label = action.title?.toString().orEmpty()
            return Triple(pendingIntent, freeForm, label)
        }
        return null
    }
}

class PhoneLinkNotificationListener : NotificationListenerService() {

    private lateinit var filterStore: NotificationFilterStore
    private lateinit var appCatalog: AppCatalogProvider

    override fun onCreate() {
        super.onCreate()
        filterStore = NotificationFilterStore(applicationContext)
        appCatalog = AppCatalogProvider(applicationContext)
    }

    override fun onListenerConnected() {
        super.onListenerConnected()
        NotificationBridge.onListenerConnected(this)
    }

    override fun onListenerDisconnected() {
        NotificationBridge.onListenerDisconnected(this)
        super.onListenerDisconnected()
    }

    override fun onDestroy() {
        NotificationBridge.onListenerDisconnected(this)
        super.onDestroy()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        NotificationBridge.handleNotificationPosted(sbn, filterStore, appCatalog, applicationContext)
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification?) {
        NotificationBridge.handleNotificationRemoved(sbn)
    }
}
