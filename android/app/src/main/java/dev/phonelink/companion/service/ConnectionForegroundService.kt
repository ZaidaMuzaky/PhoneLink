package dev.phonelink.companion.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.content.res.AssetFileDescriptor
import android.net.Network
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.OpenableColumns
import android.provider.Telephony
import android.widget.Toast
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import dev.phonelink.companion.MainActivity
import dev.phonelink.companion.R
import dev.phonelink.companion.calls.CallController
import dev.phonelink.companion.calls.CallLogRepository
import dev.phonelink.companion.clipboard.ClipboardBridge
import dev.phonelink.companion.clipboard.ClipboardLoopGuard
import dev.phonelink.companion.clipboard.ClipboardSyncActivity
import dev.phonelink.companion.clipboard.ClipboardSyncCoordinator
import dev.phonelink.companion.clipboard.detectImageMime
import dev.phonelink.companion.device.AndroidSystemToggleAdapter
import dev.phonelink.companion.device.DeviceStatusMonitor
import dev.phonelink.companion.device.QuickToggleController
import dev.phonelink.companion.input.AccessibilityInputBridge
import dev.phonelink.companion.media.MediaSessionBridge
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.net.ControlClient
import dev.phonelink.companion.net.DiscoveryClient
import dev.phonelink.companion.net.TransferClient
import dev.phonelink.companion.notifications.AppCatalogProvider
import dev.phonelink.companion.notifications.NotificationBridge
import dev.phonelink.companion.notifications.NotificationBridgeEvent
import dev.phonelink.companion.notifications.NotificationFilterStore
import dev.phonelink.companion.notifications.PhoneLinkNotificationListener
import dev.phonelink.companion.photos.PhotoRepository
import dev.phonelink.companion.photos.PhotoSourceResult
import dev.phonelink.companion.protocol.CallActionPayload
import dev.phonelink.companion.protocol.CallLogRequestPayload
import dev.phonelink.companion.protocol.CallsChangedPayload
import dev.phonelink.companion.protocol.ClipboardSyncPayload
import dev.phonelink.companion.protocol.ContactsSearchRequestPayload
import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.InputEventPayload
import dev.phonelink.companion.protocol.MediaActionPayload
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.NotificationDismissPayload
import dev.phonelink.companion.protocol.NotificationFilterUpdatePayload
import dev.phonelink.companion.protocol.NotificationPostPayload
import dev.phonelink.companion.protocol.NotificationReplyPayload
import dev.phonelink.companion.protocol.NotificationSyncPayload
import dev.phonelink.companion.protocol.Phase2Plan1Limits
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import dev.phonelink.companion.protocol.Phase3Plan1Limits
import dev.phonelink.companion.protocol.PhotoDownloadRequestPayload
import dev.phonelink.companion.protocol.PhotoThumbnailRequestPayload
import dev.phonelink.companion.protocol.PhotoThumbnailResponsePayload
import dev.phonelink.companion.protocol.PhotosChangedPayload
import dev.phonelink.companion.protocol.PhotosListRequestPayload
import dev.phonelink.companion.protocol.QuickTogglePayload
import dev.phonelink.companion.protocol.ScreenConfigPayload
import dev.phonelink.companion.protocol.ScreenStartPayload
import dev.phonelink.companion.protocol.ScreenStopPayload
import dev.phonelink.companion.protocol.SmsChangedPayload
import dev.phonelink.companion.protocol.SmsMessagesRequestPayload
import dev.phonelink.companion.protocol.SmsSendRequestPayload
import dev.phonelink.companion.protocol.SmsThreadsRequestPayload
import dev.phonelink.companion.protocol.TransferAcceptPayload
import dev.phonelink.companion.protocol.TransferOfferPayload
import dev.phonelink.companion.screen.ScreenCaptureActivity
import dev.phonelink.companion.screen.ScreenCaptureForegroundService
import dev.phonelink.companion.screen.ScreenSessionBridge
import dev.phonelink.companion.screen.ScreenSessionEvent
import dev.phonelink.companion.security.IdentityStore
import dev.phonelink.companion.sms.SmsRepository
import dev.phonelink.companion.sms.SmsSender
import dev.phonelink.companion.transfer.AndroidMediaStoreStorage
import dev.phonelink.companion.transfer.TransferBridge
import dev.phonelink.companion.transfer.TransferConnector
import dev.phonelink.companion.transfer.TransferManager
import dev.phonelink.companion.transfer.TransferNaming
import dev.phonelink.companion.transfer.TransferRecord
import dev.phonelink.companion.transfer.TransferSource
import dev.phonelink.companion.transfer.TransferTarget
import dev.phonelink.companion.ui.PermissionChecker
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.util.Locale
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

class ConnectionForegroundService : Service() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private lateinit var identityStore: IdentityStore
    private lateinit var discoveryClient: DiscoveryClient
    private lateinit var controlClient: ControlClient
    private lateinit var notificationManager: NotificationManager
    private lateinit var deviceStatusMonitor: DeviceStatusMonitor
    private lateinit var quickToggleController: QuickToggleController
    private lateinit var mediaSessionBridge: MediaSessionBridge
    private lateinit var notificationFilterStore: NotificationFilterStore
    private lateinit var appCatalogProvider: AppCatalogProvider
    private lateinit var transferClient: TransferClient
    private lateinit var transferManager: TransferManager
    private lateinit var clipboardLoopGuard: ClipboardLoopGuard
    private lateinit var clipboardCoordinator: ClipboardSyncCoordinator
    private lateinit var clipboardIncomingDir: File
    private lateinit var clipboardOutgoingDir: File
    private lateinit var photoRepository: PhotoRepository
    private lateinit var smsRepository: SmsRepository
    private lateinit var smsSender: SmsSender
    private lateinit var callLogRepository: CallLogRepository
    private lateinit var callController: CallController
    private var smsReceivedReceiver: BroadcastReceiver? = null
    private val outgoingClipboardFiles = ConcurrentHashMap<String, File>()
    private val activePhotoJobs: MutableSet<Job> = ConcurrentHashMap.newKeySet()
    private val activeSmsJobs: MutableSet<Job> = ConcurrentHashMap.newKeySet()
    private val activeCallJobs: MutableSet<Job> = ConcurrentHashMap.newKeySet()

    private val mainHandler = Handler(Looper.getMainLooper())
    private val snapshotPushMutex = Mutex()
    private val screenConfigLock = Any()
    private val transferNotifLock = Any()
    @Volatile
    private var currentActiveNetwork: Network? = null
    @Volatile
    private var latestScreenConfig: ScreenConfigPayload = ScreenConfigPayload.IDLE
    private var connectionLoopJob: Job? = null
    private var activeSessionJob: Job? = null

    override fun onCreate() {
        super.onCreate()
        identityStore = IdentityStore(applicationContext)
        discoveryClient = DiscoveryClient(applicationContext)
        deviceStatusMonitor = DeviceStatusMonitor(applicationContext)
        quickToggleController = QuickToggleController(AndroidSystemToggleAdapter(applicationContext))
        mediaSessionBridge = MediaSessionBridge(
            applicationContext,
            ComponentName(applicationContext, PhoneLinkNotificationListener::class.java),
        )
        notificationFilterStore = NotificationFilterStore(applicationContext)
        appCatalogProvider = AppCatalogProvider(applicationContext)
        deviceStatusMonitor.start()
        mediaSessionBridge.start()
        controlClient = ControlClient(identityStore, onMessage = ::handleIncomingMessage)
        transferClient = TransferClient(identityStore)
        transferManager = TransferManager(
            connector = TransferConnector { transferId ->
                transferClient.connect(transferId, currentActiveNetwork)
            },
            storage = AndroidMediaStoreStorage(applicationContext),
            sendControl = { envelope -> controlClient.send(envelope) },
            onRecordUpdate = { rec ->
                if (rec.purpose == "file") {
                    TransferBridge.update(rec)
                    updateTransferNotification()
                } else if (rec.purpose == "clipboard_image" && !rec.isActive) {
                    outgoingClipboardFiles.remove(rec.transferId)?.let { file ->
                        runCatching { file.delete() }
                    }
                }
            },
            scope = serviceScope,
        )
        clipboardIncomingDir = File(cacheDir, "clipboard_incoming")
        clipboardOutgoingDir = File(cacheDir, "clipboard_outgoing")
        cleanupOrphanedFiles(clipboardIncomingDir)
        cleanupOrphanedFiles(clipboardOutgoingDir)
        clipboardLoopGuard = ClipboardLoopGuard()
        clipboardCoordinator = ClipboardSyncCoordinator(
            loopGuard = clipboardLoopGuard,
            sendControl = { envelope -> controlClient.send(envelope) },
            enqueueOutgoingImage = { source, transferId ->
                if (source is FileBackedTransferSource) {
                    outgoingClipboardFiles[transferId] = source.file
                }
                try {
                    transferManager.enqueueOutgoing(
                        source = source,
                        purpose = "clipboard_image",
                        transferId = transferId,
                    )
                } catch (e: Exception) {
                    outgoingClipboardFiles.remove(transferId)?.let { file ->
                        runCatching { file.delete() }
                    }
                    throw e
                }
            },
            cancelTransfer = { transferId, reason ->
                transferManager.cancelTransfer(transferId, reason)
            },
            onApplyText = { text, hash ->
                ClipboardBridge.applyRemoteText(applicationContext, text, hash, clipboardLoopGuard)
            },
            onApplyImage = { file, mime, hash ->
                ClipboardBridge.applyRemoteImage(applicationContext, file, mime, hash, clipboardLoopGuard)
            },
            onCleanupFile = { file -> runCatching { file.delete() } },
        )
        transferManager.registerPurposeHandler("clipboard_image") { offer ->
            createIncomingClipboardImageTarget(offer)
        }
        photoRepository = PhotoRepository(applicationContext)
        runCatching {
            photoRepository.startObserving { reason -> emitPhotosChanged(reason) }
        }
        smsRepository = SmsRepository(applicationContext)
        smsSender = SmsSender(applicationContext)
        runCatching {
            smsRepository.startObserving { reason, threadId ->
                emitSmsChanged(reason = reason, threadId = threadId)
            }
        }
        callLogRepository = CallLogRepository(
            context = applicationContext,
            displayNameLookup = smsRepository::lookupDisplayName,
        )
        callController = CallController(
            context = applicationContext,
            displayNameLookup = smsRepository::lookupDisplayName,
        )
        runCatching {
            callController.start()
        }
        runCatching {
            callLogRepository.startObserving { reason ->
                emitCallsChanged(reason = reason)
            }
        }
        registerSmsReceivedReceiver()
        notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        createNotificationChannel()
        NotificationBridge.requestRebindIfNeeded(applicationContext)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_DISCONNECT -> {
                stopConnectionLoop()
                _connectionState.value = ConnectionState.Disconnected
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf(startId)
                return START_NOT_STICKY
            }

            ACTION_UNPAIR -> {
                stopConnectionLoop()
                identityStore.clearPairing()
                _connectionState.value = ConnectionState.Disconnected
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf(startId)
                return START_NOT_STICKY
            }

            ACTION_SEND_FILES -> {
                promoteToForeground(currentConnectionStatusText())
                if (!identityStore.isPaired()) {
                    _connectionState.value = ConnectionState.Disconnected
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                    return START_NOT_STICKY
                }
                ensureConnectionLoopRunning()
                val uris = extractUrisFromIntent(intent)
                if (uris.isEmpty()) {
                    showToast("No supported files to send")
                } else if (_connectionState.value !is ConnectionState.Connected) {
                    showToast("Connect to desktop first to send files")
                } else {
                    enqueueOutgoingUris(uris)
                }
                return START_STICKY
            }

            ACTION_CANCEL_TRANSFER -> {
                val transferId = intent.getStringExtra(EXTRA_TRANSFER_ID)
                if (!transferId.isNullOrBlank()) {
                    transferManager.cancelTransfer(transferId)
                }
                return START_STICKY
            }

            ACTION_SEND_CLIPBOARD_TEXT -> {
                promoteToForeground(currentConnectionStatusText())
                if (!identityStore.isPaired()) {
                    _connectionState.value = ConnectionState.Disconnected
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                    return START_NOT_STICKY
                }
                ensureConnectionLoopRunning()
                val text = intent.getStringExtra(EXTRA_CLIPBOARD_TEXT)
                val force = intent.getBooleanExtra(EXTRA_CLIPBOARD_FORCE, true)
                if (!text.isNullOrEmpty()) {
                    if (_connectionState.value !is ConnectionState.Connected) {
                        if (force) showToast("Connect to desktop first")
                    } else if (text.toByteArray(Charsets.UTF_8).size > Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES) {
                        if (force) showToast("Clipboard item exceeds size limit")
                    } else {
                        serviceScope.launch {
                            val sent = clipboardCoordinator.sendText(text, force = force)
                            if (!sent && force) {
                                showToast("Unable to send clipboard text")
                            }
                        }
                    }
                }
                return START_STICKY
            }

            ACTION_SEND_CLIPBOARD_IMAGE -> {
                promoteToForeground(currentConnectionStatusText())
                if (!identityStore.isPaired()) {
                    _connectionState.value = ConnectionState.Disconnected
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                    return START_NOT_STICKY
                }
                ensureConnectionLoopRunning()
                val uri = extractUrisFromIntent(intent).firstOrNull()
                val force = intent.getBooleanExtra(EXTRA_CLIPBOARD_FORCE, true)
                if (uri != null) {
                    if (_connectionState.value !is ConnectionState.Connected) {
                        if (force) showToast("Connect to desktop first")
                    } else {
                        sendClipboardImageFromUri(uri, force = force)
                    }
                }
                return START_STICKY
            }

            ACTION_PHOTO_PERMISSION_CHANGED -> {
                emitPhotosChanged("permission_changed")
                return START_STICKY
            }

            ACTION_SMS_PERMISSION_CHANGED -> {
                emitSmsChanged(reason = "permission_changed")
                return START_STICKY
            }

            ACTION_CALLS_PERMISSION_CHANGED -> {
                if (::callController.isInitialized) {
                    runCatching { callController.ensureRegistered() }
                }
                emitCallsChanged(reason = "permission_changed")
                return START_STICKY
            }

            ACTION_START, null -> {
                promoteToForeground("Waiting for paired desktop…")
                if (!identityStore.isPaired()) {
                    _connectionState.value = ConnectionState.Disconnected
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf(startId)
                    return START_NOT_STICKY
                }
                val forceReconnect = intent?.getBooleanExtra(EXTRA_FORCE_RECONNECT, false) == true
                if (shouldRestartConnectionLoop(intent?.action, forceReconnect, _connectionState.value)) {
                    stopConnectionLoop()
                    _connectionState.value = ConnectionState.Disconnected
                }
                ensureConnectionLoopRunning()
                return START_STICKY
            }

            else -> return START_STICKY
        }
    }

    override fun onDestroy() {
        currentActiveNetwork = null
        NotificationBridge.setSmsSyncActive(false)
        NotificationBridge.smsDeduper.clear()
        NotificationBridge.setCallsSyncActive(false)
        NotificationBridge.setCallRingingOrActive(false)
        unregisterSmsReceivedReceiver()
        if (::photoRepository.isInitialized) {
            photoRepository.stopObserving()
        }
        if (::smsRepository.isInitialized) {
            smsRepository.stopObserving()
        }
        if (::smsSender.isInitialized) {
            smsSender.unregisterAll()
        }
        if (::callLogRepository.isInitialized) {
            callLogRepository.stopObserving()
        }
        if (::callController.isInitialized) {
            callController.stop()
        }
        stopActiveSession()
        stopConnectionLoop()
        deviceStatusMonitor.stop()
        mediaSessionBridge.stop()
        serviceScope.cancel()
        _connectionState.value = ConnectionState.Disconnected
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun ensureConnectionLoopRunning() {
        if (connectionLoopJob?.isActive == true) return
        connectionLoopJob = serviceScope.launch {
            discoveryClient.observeWifiOrVpnNetwork().collectLatest { network ->
                handleNetworkState(network)
            }
        }
    }

    private suspend fun handleNetworkState(network: Network?) {
        currentActiveNetwork = network
        if (network == null) {
            _connectionState.value = ConnectionState.Disconnected
            updateNotification("Waiting for Wi-Fi or VPN…")
            return
        }

        var backoffMs = INITIAL_BACKOFF_MS
        while (currentCoroutineContext().isActive) {
            val pinned = identityStore.getPinnedDesktop()
            if (pinned == null) {
                _connectionState.value = ConnectionState.Disconnected
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return
            }

            var connected = attemptConnection(
                host = pinned.host,
                port = pinned.port,
                fallbackHostName = pinned.hostName,
                network = network,
            )
            if (connected) {
                backoffMs = INITIAL_BACKOFF_MS
            }

            if (!connected && currentCoroutineContext().isActive) {
                updateNotification("Searching local network for ${pinned.hostName}…")
                val discovered = runCatching {
                    discoveryClient
                        .discover(
                            expectedFpPrefix = pinned.sha256Hex,
                            timeoutMs = DiscoveryClient.DEFAULT_BROWSE_TIMEOUT_MS,
                        )
                        .firstOrNull()
                }.getOrElse { err ->
                    if (err is CancellationException) throw err
                    null
                }

                if (discovered != null && (discovered.host != pinned.host || discovered.port != pinned.port)) {
                    identityStore.updateDesktopAddress(discovered.host, discovered.port)
                    connected = attemptConnection(
                        host = discovered.host,
                        port = discovered.port,
                        fallbackHostName = discovered.hostName,
                        network = network,
                    )
                    if (connected) {
                        backoffMs = INITIAL_BACKOFF_MS
                    }
                }
            }

            if (currentCoroutineContext().isActive) {
                delay(backoffMs)
                backoffMs = (backoffMs * 2).coerceAtMost(MAX_BACKOFF_MS)
            }
        }
    }

    private suspend fun attemptConnection(
        host: String,
        port: Int,
        fallbackHostName: String,
        network: Network,
    ): Boolean {
        var reachedConnected = false
        stopActiveSession()
        try {
            controlClient.connect(host, port, network).collect { state ->
                when (state) {
                    is ConnectionState.Connecting -> {
                        _connectionState.value = state
                        updateNotification("Connecting to $fallbackHostName…")
                    }

                    is ConnectionState.Connected -> {
                        reachedConnected = true
                        _connectionState.value = state
                        updateNotification("Connected to ${state.hostName}")
                        startActiveSession()
                    }

                    is ConnectionState.Error -> {
                        stopActiveSession()
                        _connectionState.value = state
                        updateNotification("Reconnecting to $fallbackHostName…")
                    }

                    is ConnectionState.Disconnected -> {
                        stopActiveSession()
                        if (reachedConnected || _connectionState.value !is ConnectionState.Error) {
                            _connectionState.value = state
                            updateNotification("Disconnected from $fallbackHostName")
                        }
                    }
                }
            }
        } finally {
            stopActiveSession()
        }
        return reachedConnected
    }

    private fun startActiveSession() {
        stopActiveSession()
        NotificationBridge.setSmsSyncActive(true)
        NotificationBridge.setCallsSyncActive(true)
        if (::callController.isInitialized) {
            runCatching { callController.ensureRegistered() }
            runCatching { callController.refreshAudioFlags() }
        }
        activeSessionJob = serviceScope.launch {
            deviceStatusMonitor.refreshNow()
            mediaSessionBridge.refresh()

            sendSafely(deviceStatusMonitor.deviceStatus.value.toEnvelope())
            sendSafely(deviceStatusMonitor.lockState.value.toEnvelope())
            sendSafely(mediaSessionBridge.mediaMetadata.value.toEnvelope())
            if (::callController.isInitialized) {
                sendSafely(callController.callState.value.toEnvelope())
            }
            val initialScreenConfig = updateScreenConfig {
                ScreenConfigPayload.IDLE.copy(accessibilityEnabled = AccessibilityInputBridge.isEnabled.value)
            }
            sendSafely(initialScreenConfig.toEnvelope())

            launch {
                deviceStatusMonitor.deviceStatus.drop(1).collect { status ->
                    sendSafely(status.toEnvelope())
                }
            }
            launch {
                deviceStatusMonitor.lockState.drop(1).collect { lockState ->
                    sendSafely(lockState.toEnvelope())
                }
            }
            launch {
                mediaSessionBridge.mediaMetadata.drop(1).collect { metadata ->
                    sendSafely(metadata.toEnvelope())
                }
            }
            if (::callController.isInitialized) {
                launch {
                    callController.callState.drop(1).collect { callState ->
                        sendSafely(callState.toEnvelope())
                    }
                }
            }
            launch {
                AccessibilityInputBridge.isEnabled.drop(1).collect { enabled ->
                    val updated = updateScreenConfig { it.copy(accessibilityEnabled = enabled) }
                    sendSafely(updated.toEnvelope())
                }
            }
            launch {
                ScreenSessionBridge.events.collect { event ->
                    when (event) {
                        is ScreenSessionEvent.ConfigChanged -> {
                            if (
                                event.config.active ||
                                event.config.state == "stopped" ||
                                event.config.state == "error"
                            ) {
                                cancelCapturePromptNotification()
                            }
                            val updated = updateScreenConfig {
                                event.config.copy(
                                    accessibilityEnabled = AccessibilityInputBridge.isEnabled.value,
                                )
                            }
                            sendSafely(updated.toEnvelope())
                        }

                        is ScreenSessionEvent.Stopped -> {
                            cancelCapturePromptNotification()
                            val updated = synchronized(screenConfigLock) {
                                if (latestScreenConfig.state == "stopped" && latestScreenConfig.reason == event.reason) {
                                    null
                                } else {
                                    ScreenConfigPayload(
                                        active = false,
                                        width = 0,
                                        height = 0,
                                        rotation = 0,
                                        accessibilityEnabled = AccessibilityInputBridge.isEnabled.value,
                                        state = "stopped",
                                        reason = event.reason,
                                    ).also { latestScreenConfig = it }
                                }
                            }
                            if (updated != null) {
                                sendSafely(ScreenStopPayload(event.reason).toEnvelope())
                                sendSafely(updated.toEnvelope())
                            }
                        }
                    }
                }
            }
            launch {
                NotificationBridge.events.collect { event ->
                    when (event) {
                        NotificationBridgeEvent.ListenerConnected -> {
                            mediaSessionBridge.refresh()
                            pushSyncOnly()
                        }

                        is NotificationBridgeEvent.Posted -> {
                            sendSafely(NotificationPostPayload(event.item).toEnvelope())
                        }

                        is NotificationBridgeEvent.Removed -> {
                            sendSafely(NotificationDismissPayload(event.key, "android").toEnvelope())
                        }

                        NotificationBridgeEvent.ListenerDisconnected -> {
                            mediaSessionBridge.refresh()
                        }
                    }
                }
            }
            launch {
                notificationFilterStore.policy.drop(1).collect {
                    pushAppsAndSyncSnapshot()
                }
            }

            NotificationBridge.requestRebindIfNeeded(applicationContext)
            pushAppsAndSyncSnapshot()
        }
    }

    private suspend fun pushAppsAndSyncSnapshot() {
        snapshotPushMutex.withLock {
            val policy = notificationFilterStore.policy.value
            val activeItems = NotificationBridge.getActiveSnapshot(
                notificationFilterStore,
                appCatalogProvider,
            )
            val activePkgs = activeItems.mapTo(linkedSetOf()) { it.packageName }
            val appsPayload = appCatalogProvider.buildAppsPayload(
                policy = policy,
                extraPackages = activePkgs,
            )
            sendSafely(appsPayload.toEnvelope())
            sendSafely(NotificationSyncPayload(activeItems).toEnvelope())
        }
    }

    private suspend fun pushSyncOnly() {
        snapshotPushMutex.withLock {
            val activeItems = NotificationBridge.getActiveSnapshot(
                notificationFilterStore,
                appCatalogProvider,
            )
            sendSafely(NotificationSyncPayload(activeItems).toEnvelope())
        }
    }

    private suspend fun sendSafely(envelope: Envelope) {
        runCatching {
            controlClient.send(envelope)
        }.onFailure { err ->
            if (err is CancellationException) throw err
        }
    }

    private suspend fun handleIncomingMessage(envelope: Envelope) {
        runCatching {
            when (envelope.type) {
                MessageTypes.QUICK_TOGGLE -> {
                    val req = QuickTogglePayload.fromJsonObject(envelope.payload)
                    val result = quickToggleController.handle(req)
                    sendSafely(result.toEnvelope())
                    deviceStatusMonitor.refreshNow()
                }

                MessageTypes.MEDIA_ACTION -> {
                    val req = MediaActionPayload.fromJsonObject(envelope.payload)
                    mediaSessionBridge.handleAction(req)
                }

                MessageTypes.NOTIFICATION_DISMISS -> {
                    val req = NotificationDismissPayload.fromJsonObject(envelope.payload)
                    NotificationBridge.dismiss(req.key)
                }

                MessageTypes.NOTIFICATION_REPLY -> {
                    val req = NotificationReplyPayload.fromJsonObject(envelope.payload)
                    NotificationBridge.reply(applicationContext, req.key, req.text)
                }

                MessageTypes.NOTIFICATION_FILTER_UPDATE -> {
                    val req = NotificationFilterUpdatePayload.fromJsonObject(envelope.payload)
                    notificationFilterStore.applyUpdate(req.defaultAllow, req.overrides)
                }

                MessageTypes.SCREEN_START -> {
                    val req = ScreenStartPayload.fromJsonObject(envelope.payload)
                    if (deviceStatusMonitor.lockState.value.locked) {
                        cancelCapturePromptNotification()
                        sendSafely(ScreenStopPayload("phone_locked").toEnvelope())
                        val lockedConfig = updateScreenConfig {
                            ScreenConfigPayload(
                                active = false,
                                width = 0,
                                height = 0,
                                rotation = 0,
                                accessibilityEnabled = AccessibilityInputBridge.isEnabled.value,
                                state = "stopped",
                                reason = "phone_locked",
                            )
                        }
                        sendSafely(lockedConfig.toEnvelope())
                    } else if (ScreenSessionBridge.isStreaming.value) {
                        val liveConfig = updateScreenConfig {
                            it.copy(accessibilityEnabled = AccessibilityInputBridge.isEnabled.value)
                        }
                        sendSafely(liveConfig.toEnvelope())
                    } else {
                        val awaitingConfig = updateScreenConfig {
                            ScreenConfigPayload(
                                active = false,
                                width = 0,
                                height = 0,
                                rotation = 0,
                                accessibilityEnabled = AccessibilityInputBridge.isEnabled.value,
                                state = "awaiting_permission",
                                reason = "tap_phone_notification",
                            )
                        }
                        sendSafely(awaitingConfig.toEnvelope())
                        launchCapturePrompt(req)
                    }
                }

                MessageTypes.SCREEN_STOP -> {
                    val req = ScreenStopPayload.fromJsonObject(envelope.payload)
                    cancelCapturePromptNotification()
                    val wasStreaming = ScreenSessionBridge.isStreaming.value
                    val wasAwaiting = synchronized(screenConfigLock) {
                        latestScreenConfig.state == "awaiting_permission"
                    }
                    if (wasStreaming) {
                        ScreenSessionBridge.requestStop(req.reason)
                    } else {
                        if (wasAwaiting) {
                            runCatching {
                                ScreenCaptureForegroundService.stopCapture(applicationContext, req.reason)
                            }
                        }
                        val stoppedConfig = updateScreenConfig {
                            ScreenConfigPayload(
                                active = false,
                                width = 0,
                                height = 0,
                                rotation = 0,
                                accessibilityEnabled = AccessibilityInputBridge.isEnabled.value,
                                state = "stopped",
                                reason = req.reason,
                            )
                        }
                        sendSafely(stoppedConfig.toEnvelope())
                    }
                }

                MessageTypes.REQUEST_KEYFRAME -> {
                    ScreenSessionBridge.requestKeyframe()
                }

                MessageTypes.INPUT_EVENT -> {
                    val event = InputEventPayload.fromJsonObject(envelope.payload)
                    AccessibilityInputBridge.dispatch(event)
                }

                MessageTypes.TRANSFER_OFFER,
                MessageTypes.TRANSFER_ACCEPT,
                MessageTypes.TRANSFER_CANCEL,
                MessageTypes.TRANSFER_COMPLETE -> {
                    transferManager.handleControlMessage(envelope)
                }

                MessageTypes.CLIPBOARD_SYNC -> {
                    val payload = ClipboardSyncPayload.fromJsonObject(envelope.payload)
                    clipboardCoordinator.handleIncomingSync(payload)
                }

                MessageTypes.PHOTOS_LIST_REQUEST -> {
                    val req = PhotosListRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedPhotoJob {
                        val response = runCatching {
                            photoRepository.listPhotos(req.limit, req.cursor)
                        }.getOrElse { err ->
                            if (err is CancellationException) throw err
                            return@launchTrackedPhotoJob
                        }
                        sendSafely(response.toEnvelope())
                    }
                }

                MessageTypes.PHOTO_THUMBNAIL_REQUEST -> {
                    val req = PhotoThumbnailRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedPhotoJob {
                        for (photoId in req.photoIds) {
                            if (!currentCoroutineContext().isActive) break
                            val response = runCatching {
                                photoRepository.loadThumbnail(photoId, req.maxDim)
                            }.getOrElse { err ->
                                if (err is CancellationException) throw err
                                PhotoThumbnailResponsePayload(
                                    photoId = photoId,
                                    mimeType = "",
                                    width = 0,
                                    height = 0,
                                    dataB64 = "",
                                    error = "decode_error",
                                )
                            }
                            sendSafely(response.toEnvelope())
                        }
                    }
                }

                MessageTypes.PHOTO_DOWNLOAD_REQUEST -> {
                    val req = PhotoDownloadRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedPhotoJob {
                        val result = runCatching {
                            photoRepository.openPhotoSource(req.photoId)
                        }.getOrElse { err ->
                            if (err is CancellationException) throw err
                            PhotoSourceResult.NotFound
                        }
                        when (result) {
                            is PhotoSourceResult.Ready -> {
                                try {
                                    transferManager.enqueueOutgoing(
                                        source = result.source,
                                        purpose = "photo",
                                        transferId = req.transferId,
                                    )
                                } catch (_: IllegalArgumentException) {
                                    sendSafely(
                                        TransferAcceptPayload(
                                            transferId = req.transferId,
                                            accepted = false,
                                            reason = "rejected",
                                        ).toEnvelope(),
                                    )
                                }
                            }

                            PhotoSourceResult.NotFound -> {
                                sendSafely(
                                    TransferAcceptPayload(
                                        transferId = req.transferId,
                                        accepted = false,
                                        reason = "not_found",
                                    ).toEnvelope(),
                                )
                            }

                            PhotoSourceResult.PermissionDenied -> {
                                sendSafely(
                                    TransferAcceptPayload(
                                        transferId = req.transferId,
                                        accepted = false,
                                        reason = "rejected",
                                    ).toEnvelope(),
                                )
                            }

                            PhotoSourceResult.TooLarge -> {
                                sendSafely(
                                    TransferAcceptPayload(
                                        transferId = req.transferId,
                                        accepted = false,
                                        reason = "too_large",
                                    ).toEnvelope(),
                                )
                            }
                        }
                    }
                }

                MessageTypes.SMS_THREADS_REQUEST -> {
                    val req = SmsThreadsRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedSmsJob {
                        val response = runCatching {
                            smsRepository.listThreads(req.limit, req.cursor)
                        }.getOrElse { err ->
                            if (err is CancellationException) throw err
                            return@launchTrackedSmsJob
                        }
                        sendSafely(response.toEnvelope())
                    }
                }

                MessageTypes.SMS_MESSAGES_REQUEST -> {
                    val req = SmsMessagesRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedSmsJob {
                        val response = runCatching {
                            smsRepository.listMessages(req.threadId, req.limit, req.cursor)
                        }.getOrElse { err ->
                            if (err is CancellationException) throw err
                            return@launchTrackedSmsJob
                        }
                        sendSafely(response.toEnvelope())
                    }
                }

                MessageTypes.SMS_SEND_REQUEST -> {
                    val req = SmsSendRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedSmsJob {
                        smsSender.send(req) { result ->
                            if (_connectionState.value is ConnectionState.Connected) {
                                serviceScope.launch {
                                    val resolvedThreadId = if (result.threadId.isEmpty() && result.status != "failed") {
                                        resolveThreadIdSafely(req.address)
                                    } else {
                                        result.threadId
                                    }
                                    sendSafely(result.copy(threadId = resolvedThreadId).toEnvelope())
                                }
                            }
                        }
                    }
                }

                MessageTypes.CONTACTS_SEARCH_REQUEST -> {
                    val req = ContactsSearchRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedSmsJob {
                        val response = runCatching {
                            smsRepository.searchContacts(req.query, req.limit)
                        }.getOrElse { err ->
                            if (err is CancellationException) throw err
                            return@launchTrackedSmsJob
                        }
                        sendSafely(response.toEnvelope())
                    }
                }

                MessageTypes.CALL_ACTION -> {
                    val req = CallActionPayload.fromJsonObject(envelope.payload)
                    launchTrackedCallJob {
                        val result = callController.handleAction(req)
                        sendSafely(result.toEnvelope())
                    }
                }

                MessageTypes.CALL_LOG_REQUEST -> {
                    val req = CallLogRequestPayload.fromJsonObject(envelope.payload)
                    launchTrackedCallJob {
                        val response = runCatching {
                            callLogRepository.listCallLog(req.limit, req.cursor)
                        }.getOrElse { err ->
                            if (err is CancellationException) throw err
                            return@launchTrackedCallJob
                        }
                        sendSafely(response.toEnvelope())
                    }
                }
            }
        }.onFailure { err ->
            if (err is CancellationException) throw err
        }
    }

    private fun updateScreenConfig(
        transform: (ScreenConfigPayload) -> ScreenConfigPayload,
    ): ScreenConfigPayload = synchronized(screenConfigLock) {
        val updated = transform(latestScreenConfig)
        latestScreenConfig = updated
        updated
    }

    private fun launchCapturePrompt(req: ScreenStartPayload) {
        val intent = ScreenCaptureActivity.createIntent(
            context = this,
            maxSize = req.maxSize,
            fps = req.fps,
            bitrateBps = req.bitrateBps,
        )
        val pendingIntent = PendingIntent.getActivity(
            this,
            ScreenSessionBridge.CAPTURE_PROMPT_NOTIF_ID,
            intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val notification = NotificationCompat.Builder(this, CAPTURE_PROMPT_CHANNEL_ID)
            .setSmallIcon(android.R.drawable.presence_video_online)
            .setContentTitle("Screen sharing requested")
            .setContentText("Tap to start screen sharing with your desktop")
            .setContentIntent(pendingIntent)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .build()
        runCatching {
            notificationManager.notify(ScreenSessionBridge.CAPTURE_PROMPT_NOTIF_ID, notification)
        }
        runCatching {
            startActivity(intent)
        }
    }

    private fun cancelCapturePromptNotification() {
        if (::notificationManager.isInitialized) {
            runCatching {
                notificationManager.cancel(ScreenSessionBridge.CAPTURE_PROMPT_NOTIF_ID)
            }
        }
    }

    private fun stopConnectionLoop() {
        stopActiveSession()
        connectionLoopJob?.cancel()
        connectionLoopJob = null
    }

    private fun currentConnectionStatusText(): String = when (val state = _connectionState.value) {
        is ConnectionState.Connected -> "Connected to ${state.hostName}"
        is ConnectionState.Connecting -> "Connecting…"
        else -> "Waiting for paired desktop…"
    }

    private fun extractUrisFromIntent(intent: Intent): List<Uri> {
        val seen = LinkedHashSet<Uri>()
        intent.clipData?.let { clip ->
            for (i in 0 until clip.itemCount) {
                clip.getItemAt(i)?.uri?.let { uri ->
                    if (isSupportedTransferUri(uri)) seen.add(uri)
                }
            }
        }
        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(Intent.EXTRA_STREAM) as? Uri
            }
        }.getOrNull()?.let { uri ->
            if (isSupportedTransferUri(uri)) seen.add(uri)
        }
        runCatching {
            val list = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)
            }
            list?.forEach { uri ->
                if (uri != null && isSupportedTransferUri(uri)) seen.add(uri)
            }
        }
        return ArrayList(seen)
    }

    private fun isSupportedTransferUri(uri: Uri): Boolean {
        val scheme = uri.scheme?.lowercase(Locale.ROOT) ?: return false
        return scheme == "content" || scheme == "file"
    }

    private sealed interface SourceResolution {
        data class Resolved(val source: TransferSource) : SourceResolution
        data class Unreadable(val filename: String) : SourceResolution
        data class TooLarge(val filename: String, val mimeType: String, val sizeBytes: Long) : SourceResolution
    }

    private fun enqueueOutgoingUris(uris: List<Uri>) {
        serviceScope.launch {
            var skippedUnreadable = 0
            var skippedTooLarge = 0
            for (uri in uris) {
                when (val resolution = resolveTransferSource(uri)) {
                    is SourceResolution.Unreadable -> {
                        skippedUnreadable++
                        TransferBridge.update(
                            TransferRecord(
                                transferId = "tx-err-${UUID.randomUUID().toString().replace("-", "")}",
                                direction = "phone_to_desktop",
                                purpose = "file",
                                filename = resolution.filename,
                                mimeType = "",
                                sizeBytes = 0L,
                                bytesTransferred = 0L,
                                state = TransferRecord.STATE_FAILED,
                                error = "unreadable_file",
                            ),
                        )
                    }

                    is SourceResolution.TooLarge -> {
                        skippedTooLarge++
                        TransferBridge.update(
                            TransferRecord(
                                transferId = "tx-err-${UUID.randomUUID().toString().replace("-", "")}",
                                direction = "phone_to_desktop",
                                purpose = "file",
                                filename = resolution.filename,
                                mimeType = resolution.mimeType,
                                sizeBytes = resolution.sizeBytes,
                                bytesTransferred = 0L,
                                state = TransferRecord.STATE_FAILED,
                                error = "too_large",
                            ),
                        )
                    }

                    is SourceResolution.Resolved -> {
                        val source = resolution.source
                        runCatching {
                            transferManager.enqueueOutgoing(source, purpose = "file")
                        }.onFailure { err ->
                            skippedUnreadable++
                            TransferBridge.update(
                                TransferRecord(
                                    transferId = "tx-err-${UUID.randomUUID().toString().replace("-", "")}",
                                    direction = "phone_to_desktop",
                                    purpose = "file",
                                    filename = source.filename,
                                    mimeType = source.mimeType,
                                    sizeBytes = source.sizeBytes,
                                    bytesTransferred = 0L,
                                    state = TransferRecord.STATE_FAILED,
                                    error = err.message ?: "enqueue_failed",
                                ),
                            )
                        }
                    }
                }
            }
            when {
                skippedTooLarge > 0 && skippedUnreadable == 0 ->
                    showToast("Skipped $skippedTooLarge file(s) over 4 GiB limit")
                skippedUnreadable > 0 && skippedTooLarge == 0 ->
                    showToast("Skipped $skippedUnreadable unreadable file(s)")
                skippedUnreadable > 0 && skippedTooLarge > 0 ->
                    showToast("Skipped $skippedUnreadable unreadable and $skippedTooLarge oversized file(s)")
            }
        }
    }

    private fun resolveTransferSource(uri: Uri): SourceResolution {
        val resolver = applicationContext.contentResolver
        var displayName: String? = null
        var queriedSize: Long = -1L

        runCatching {
            resolver.query(
                uri,
                arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE),
                null,
                null,
                null,
            )?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (nameIdx >= 0 && !cursor.isNull(nameIdx)) {
                        displayName = cursor.getString(nameIdx)
                    }
                    val sizeIdx = cursor.getColumnIndex(OpenableColumns.SIZE)
                    if (sizeIdx >= 0 && !cursor.isNull(sizeIdx)) {
                        queriedSize = cursor.getLong(sizeIdx)
                    }
                }
            }
        }

        val isFileScheme = uri.scheme.equals("file", ignoreCase = true)
        val rawName: String = displayName?.takeIf { it.isNotBlank() }
            ?: (if (isFileScheme) uri.path?.let { File(it).name } else null)
            ?: uri.lastPathSegment
            ?: "file"
        val filename = TransferNaming.sanitizeFilename(rawName, fallback = "file")

        val mimeType = runCatching { resolver.getType(uri) }.getOrNull().orEmpty()

        val maxBytes = Phase2Plan1Limits.MAX_BYTES_FILE
        var sizeBytes = queriedSize
        if (sizeBytes < 0L && isFileScheme && uri.path != null) {
            sizeBytes = runCatching {
                val f = File(uri.path!!)
                if (f.isFile) f.length() else -1L
            }.getOrDefault(-1L)
        }
        if (sizeBytes < 0L) {
            sizeBytes = runCatching {
                resolver.openAssetFileDescriptor(uri, "r")?.use { afd ->
                    val len = afd.length
                    if (len != AssetFileDescriptor.UNKNOWN_LENGTH && len >= 0L) len else -1L
                } ?: -1L
            }.getOrDefault(-1L)
        }
        if (sizeBytes < 0L) {
            val counted = countStreamBytes(uri, maxBytes)
            when {
                counted == null -> return SourceResolution.Unreadable(filename)
                counted == STREAM_TOO_LARGE -> return SourceResolution.TooLarge(filename, mimeType, maxBytes + 1L)
                else -> sizeBytes = counted
            }
        } else {
            if (sizeBytes > maxBytes) {
                return SourceResolution.TooLarge(filename, mimeType, sizeBytes)
            }
            // Verify readability before enqueuing
            val readable = runCatching {
                resolver.openInputStream(uri)?.use { true } ?: false
            }.getOrDefault(false)
            if (!readable) return SourceResolution.Unreadable(filename)
        }

        val source = object : TransferSource {
            override val filename: String = filename
            override val mimeType: String = mimeType
            override val sizeBytes: Long = sizeBytes
            override val photoId: String = ""
            override fun openInputStream(): InputStream =
                resolver.openInputStream(uri)
                    ?: throw IOException("Unable to open stream for $uri")
        }
        return SourceResolution.Resolved(source)
    }

    private fun countStreamBytes(uri: Uri, maxBytes: Long): Long? = runCatching {
        applicationContext.contentResolver.openInputStream(uri)?.use { input ->
            val buf = ByteArray(16_384)
            var total = 0L
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                total += n.toLong()
                if (total > maxBytes) return@use STREAM_TOO_LARGE
            }
            total
        }
    }.getOrNull()

    private fun updateTransferNotification() {
        synchronized(transferNotifLock) {
            if (!::notificationManager.isInitialized) return
            val active = TransferBridge.transfers.value.filter { it.isActive }
            if (active.isEmpty()) {
                runCatching { notificationManager.cancel(TRANSFER_NOTIF_ID) }
                return
            }

            val launchIntent = Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            val contentIntent = PendingIntent.getActivity(
                this,
                TRANSFER_NOTIF_ID,
                launchIntent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )

            val smallIcon = if (active.size == 1 && active[0].direction == "desktop_to_phone") {
                android.R.drawable.stat_sys_download
            } else {
                android.R.drawable.stat_sys_upload
            }

            val builder = NotificationCompat.Builder(this, CHANNEL_TRANSFERS_ID)
                .setSmallIcon(smallIcon)
                .setContentIntent(contentIntent)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .setCategory(NotificationCompat.CATEGORY_PROGRESS)

            if (active.size == 1) {
                val item = active[0]
                val verb = if (item.direction == "phone_to_desktop") "Sending" else "Receiving"
                builder.setContentTitle("$verb ${item.filename}")
                if (item.sizeBytes > 0L) {
                    val pct = ((item.bytesTransferred * 100L) / item.sizeBytes).toInt().coerceIn(0, 100)
                    builder.setProgress(100, pct, false)
                    builder.setContentText(
                        "${formatByteCount(item.bytesTransferred)} / ${formatByteCount(item.sizeBytes)}",
                    )
                } else {
                    builder.setProgress(0, 0, true)
                    builder.setContentText("Starting…")
                }
            } else {
                val totalBytes = active.sumOf { it.sizeBytes.coerceAtLeast(0L) }
                val transferredBytes = active.sumOf { it.bytesTransferred.coerceAtLeast(0L) }
                builder.setContentTitle("Transferring ${active.size} files")
                if (totalBytes > 0L) {
                    val pct = ((transferredBytes * 100L) / totalBytes).toInt().coerceIn(0, 100)
                    builder.setProgress(100, pct, false)
                    builder.setContentText(
                        "${formatByteCount(transferredBytes)} / ${formatByteCount(totalBytes)}",
                    )
                } else {
                    builder.setProgress(0, 0, true)
                    builder.setContentText("${active.size} active transfers")
                }
            }

            runCatching {
                notificationManager.notify(TRANSFER_NOTIF_ID, builder.build())
            }
        }
    }

    private fun cancelTransferNotification() {
        synchronized(transferNotifLock) {
            if (::notificationManager.isInitialized) {
                runCatching {
                    notificationManager.cancel(TRANSFER_NOTIF_ID)
                }
            }
        }
    }

    private fun showToast(message: String) {
        mainHandler.post {
            Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
        }
    }

    private fun formatByteCount(bytes: Long): String = when {
        bytes < 1_024L -> "$bytes B"
        bytes < 1_048_576L -> "${bytes / 1_024L} KB"
        bytes < 1_073_741_824L -> String.format(Locale.US, "%.1f MB", bytes / 1_048_576.0)
        else -> String.format(Locale.US, "%.2f GB", bytes / 1_073_741_824.0)
    }

    private fun launchTrackedPhotoJob(block: suspend () -> Unit) {
        val job = serviceScope.launch(start = CoroutineStart.LAZY) {
            block()
        }
        activePhotoJobs.add(job)
        job.invokeOnCompletion { activePhotoJobs.remove(job) }
        job.start()
    }

    private fun cancelActivePhotoJobs() {
        val jobs = activePhotoJobs.toList()
        activePhotoJobs.clear()
        for (job in jobs) {
            job.cancel()
        }
    }

    private fun emitPhotosChanged(reason: String) {
        if (_connectionState.value !is ConnectionState.Connected) return
        serviceScope.launch {
            sendSafely(PhotosChangedPayload(reason).toEnvelope())
        }
    }

    private fun launchTrackedSmsJob(block: suspend () -> Unit) {
        val job = serviceScope.launch(start = CoroutineStart.LAZY) {
            block()
        }
        activeSmsJobs.add(job)
        job.invokeOnCompletion { activeSmsJobs.remove(job) }
        job.start()
    }

    private fun cancelActiveSmsJobs() {
        val jobs = activeSmsJobs.toList()
        activeSmsJobs.clear()
        for (job in jobs) {
            job.cancel()
        }
    }

    private fun launchTrackedCallJob(block: suspend () -> Unit) {
        val job = serviceScope.launch(start = CoroutineStart.LAZY) {
            block()
        }
        activeCallJobs.add(job)
        job.invokeOnCompletion { activeCallJobs.remove(job) }
        job.start()
    }

    private fun cancelActiveCallJobs() {
        val jobs = activeCallJobs.toList()
        activeCallJobs.clear()
        for (job in jobs) {
            job.cancel()
        }
    }

    private fun emitCallsChanged(reason: String) {
        if (_connectionState.value !is ConnectionState.Connected) return
        serviceScope.launch {
            sendSafely(CallsChangedPayload(reason).toEnvelope())
        }
    }

    private fun emitSmsChanged(
        reason: String,
        threadId: String = "",
        sender: String = "",
        displayName: String = "",
        bodyPreview: String = "",
    ) {
        if (_connectionState.value !is ConnectionState.Connected) return
        val boundedPreview = bodyPreview.take(Phase3Plan1Limits.SMS_BODY_PREVIEW_MAX_CHARS)
        serviceScope.launch {
            sendSafely(
                SmsChangedPayload(
                    reason = reason,
                    threadId = threadId,
                    sender = sender,
                    displayName = displayName,
                    bodyPreview = boundedPreview,
                ).toEnvelope(),
            )
        }
    }

    private fun registerSmsReceivedReceiver() {
        if (smsReceivedReceiver != null) return
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                if (intent?.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
                handleSmsReceivedBroadcast(intent)
            }
        }
        // Ruling 5: API 34+ requires RECEIVER_EXPORTED for system SMS_RECEIVED broadcasts.
        ContextCompat.registerReceiver(
            this,
            receiver,
            IntentFilter(Telephony.Sms.Intents.SMS_RECEIVED_ACTION),
            ContextCompat.RECEIVER_EXPORTED,
        )
        smsReceivedReceiver = receiver
    }

    private fun unregisterSmsReceivedReceiver() {
        val receiver = smsReceivedReceiver ?: return
        smsReceivedReceiver = null
        runCatching { unregisterReceiver(receiver) }
    }

    private fun handleSmsReceivedBroadcast(intent: Intent) {
        val parts = Telephony.Sms.Intents.getMessagesFromIntent(intent)
        if (parts.isNullOrEmpty()) return
        val sender = parts.firstNotNullOfOrNull {
            it.originatingAddress?.takeIf(String::isNotBlank)
                ?: it.displayOriginatingAddress?.takeIf(String::isNotBlank)
        }.orEmpty()
        val body = buildString {
            for (part in parts) {
                append(part.messageBody.orEmpty())
            }
        }
        if (NotificationBridge.isSmsSyncActive() && PermissionChecker.checkSmsPermission(applicationContext)) {
            NotificationBridge.smsDeduper.recordIncomingSms(sender, body)
        }
        if (_connectionState.value !is ConnectionState.Connected) return
        launchTrackedSmsJob {
            val displayName = if (sender.isNotBlank()) {
                runCatching { smsRepository.lookupDisplayName(sender) }.getOrDefault("")
            } else {
                ""
            }
            val threadId = resolveThreadIdSafely(sender)
            emitSmsChanged(
                reason = "sms_received",
                threadId = threadId,
                sender = sender,
                displayName = displayName,
                bodyPreview = body,
            )
        }
    }

    private fun resolveThreadIdSafely(address: String): String {
        if (address.isBlank()) return ""
        return runCatching {
            Telephony.Threads.getOrCreateThreadId(applicationContext, address)
                .takeIf { it >= 0L }
                ?.toString()
                .orEmpty()
        }.getOrDefault("")
    }

    private fun stopActiveSession() {
        NotificationBridge.setSmsSyncActive(false)
        NotificationBridge.smsDeduper.clear()
        NotificationBridge.setCallsSyncActive(false)
        NotificationBridge.setCallRingingOrActive(false)
        activeSessionJob?.cancel()
        activeSessionJob = null
        cancelActivePhotoJobs()
        cancelActiveSmsJobs()
        cancelActiveCallJobs()
        cancelCapturePromptNotification()
        if (::transferManager.isInitialized) {
            transferManager.cancelAll("disconnected")
        }
        if (::clipboardCoordinator.isInitialized) {
            clipboardCoordinator.clearPending()
        }
        clearOutgoingClipboardFiles()
        cancelTransferNotification()
        if (ScreenSessionBridge.isStreaming.value) {
            ScreenSessionBridge.requestStop("disconnected")
        }
        updateScreenConfig {
            ScreenConfigPayload.IDLE.copy(accessibilityEnabled = AccessibilityInputBridge.isEnabled.value)
        }
    }

    private fun createNotificationChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "PhoneLink Connection",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Maintains encrypted Wi-Fi connection to your paired desktop"
            setShowBadge(false)
        }
        val capturePromptChannel = NotificationChannel(
            CAPTURE_PROMPT_CHANNEL_ID,
            "Screen Mirroring Requests",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Prompts you to approve screen sharing requested from your desktop"
        }
        val transfersChannel = NotificationChannel(
            CHANNEL_TRANSFERS_ID,
            "File Transfers",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Shows active file transfer progress"
            setShowBadge(false)
        }
        notificationManager.createNotificationChannel(channel)
        notificationManager.createNotificationChannel(capturePromptChannel)
        notificationManager.createNotificationChannel(transfersChannel)
    }

    private fun promoteToForeground(statusText: String) {
        ServiceCompat.startForeground(
            this,
            NOTIF_ID,
            buildNotification(statusText),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE,
        )
    }

    private fun updateNotification(statusText: String) {
        runCatching {
            notificationManager.notify(NOTIF_ID, buildNotification(statusText))
        }
    }

    private fun createIncomingClipboardImageTarget(offer: TransferOfferPayload): TransferTarget {
        if (offer.mimeType !in Phase2Plan2Limits.IMAGE_MIME_TYPES) {
            throw IOException("Unsupported clipboard image MIME type: ${offer.mimeType}")
        }
        if (offer.sizeBytes !in 1L..Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES) {
            throw IOException("Clipboard image size out of bounds: ${offer.sizeBytes}")
        }
        if (!clipboardIncomingDir.exists() && !clipboardIncomingDir.mkdirs()) {
            throw IOException("Unable to create clipboard incoming directory")
        }
        val tempFile = File(
            clipboardIncomingDir,
            ".part-${offer.transferId}-${UUID.randomUUID().toString().take(8)}.tmp",
        )
        val rawOut = try {
            FileOutputStream(tempFile)
        } catch (e: IOException) {
            runCatching { tempFile.delete() }
            throw e
        }
        val digest = MessageDigest.getInstance("SHA-256")
        var bytesWritten = 0L
        val countingOut = object : OutputStream() {
            override fun write(b: Int) {
                bytesWritten += 1L
                digest.update(b.toByte())
                rawOut.write(b)
            }

            override fun write(b: ByteArray, off: Int, len: Int) {
                if (len <= 0) return
                bytesWritten += len.toLong()
                digest.update(b, off, len)
                rawOut.write(b, off, len)
            }

            override fun flush() {
                rawOut.flush()
            }

            override fun close() {
                rawOut.close()
            }
        }

        return object : TransferTarget {
            private val streamClosed = AtomicBoolean(false)
            private val finalized = AtomicBoolean(false)

            override val outputStream: OutputStream = countingOut
            override val savedName: String = tempFile.name

            override fun commit() {
                if (!finalized.compareAndSet(false, true)) return
                var handedOff = false
                try {
                    if (streamClosed.compareAndSet(false, true)) {
                        countingOut.close()
                    }
                    if (bytesWritten != offer.sizeBytes ||
                        bytesWritten !in 1L..Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES
                    ) {
                        throw IOException("Clipboard image size mismatch: expected ${offer.sizeBytes}, got $bytesWritten")
                    }
                    val sha256Hex = digest.digest().toHexLower()
                    handedOff = true
                    clipboardCoordinator.onIncomingImageCommitted(
                        transferId = offer.transferId,
                        file = tempFile,
                        mimeType = offer.mimeType,
                        sizeBytes = bytesWritten,
                        sha256Hex = sha256Hex,
                    )
                } finally {
                    if (!handedOff) {
                        runCatching { tempFile.delete() }
                    }
                }
            }

            override fun abort() {
                if (!finalized.compareAndSet(false, true)) return
                if (streamClosed.compareAndSet(false, true)) {
                    runCatching { countingOut.close() }
                }
                runCatching { tempFile.delete() }
            }
        }
    }

    private class FileBackedTransferSource(
        val file: File,
        override val filename: String,
        override val mimeType: String,
        override val sizeBytes: Long,
        override val photoId: String = "",
    ) : TransferSource {
        override fun openInputStream(): InputStream = FileInputStream(file)
    }

    private fun cleanupOrphanedFiles(dir: File) {
        if (!dir.exists() || !dir.isDirectory) return
        dir.listFiles()?.forEach { entry ->
            if (entry.isFile) {
                runCatching { entry.delete() }
            }
        }
    }

    private fun clearOutgoingClipboardFiles() {
        val ids = outgoingClipboardFiles.keys.toList()
        for (id in ids) {
            outgoingClipboardFiles.remove(id)?.let { file ->
                runCatching { file.delete() }
            }
        }
    }

    private fun sendClipboardImageFromUri(uri: Uri, force: Boolean) {
        serviceScope.launch {
            if (!clipboardOutgoingDir.exists() && !clipboardOutgoingDir.mkdirs()) {
                if (force) showToast("Unable to prepare clipboard image")
                return@launch
            }
            val tempFile = File(
                clipboardOutgoingDir,
                "clip-out-${System.currentTimeMillis()}-${UUID.randomUUID().toString().take(8)}.tmp",
            )
            val maxBytes = Phase2Plan2Limits.MAX_CLIPBOARD_IMAGE_BYTES
            val header = ByteArray(12)
            var headerLen = 0
            var totalBytes = 0L
            val digest = MessageDigest.getInstance("SHA-256")
            val readOk = try {
                applicationContext.contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(tempFile).use { output ->
                        val buffer = ByteArray(16_384)
                        while (true) {
                            val n = input.read(buffer)
                            if (n < 0) break
                            if (n == 0) continue
                            if (headerLen < header.size) {
                                val copyLen = minOf(n, header.size - headerLen)
                                System.arraycopy(buffer, 0, header, headerLen, copyLen)
                                headerLen += copyLen
                            }
                            totalBytes += n.toLong()
                            if (totalBytes > maxBytes) {
                                return@use false
                            }
                            digest.update(buffer, 0, n)
                            output.write(buffer, 0, n)
                        }
                        output.flush()
                        true
                    }
                } ?: false
            } catch (e: CancellationException) {
                runCatching { tempFile.delete() }
                throw e
            } catch (_: Exception) {
                false
            }

            if (!readOk) {
                runCatching { tempFile.delete() }
                if (force) {
                    val msg = if (totalBytes > maxBytes) {
                        "Clipboard image exceeds 20 MB limit"
                    } else {
                        "Unable to read clipboard image"
                    }
                    showToast(msg)
                }
                return@launch
            }

            val mime = if (headerLen > 0) detectImageMime(header.copyOf(headerLen)) else null
            if (totalBytes !in 1L..maxBytes || mime == null) {
                runCatching { tempFile.delete() }
                if (force) showToast("Unsupported clipboard image format")
                return@launch
            }

            val sha256Hex = digest.digest().toHexLower()
            val filename = "clipboard.${ClipboardBridge.imageExtensionForMime(mime)}"
            val source = FileBackedTransferSource(
                file = tempFile,
                filename = filename,
                mimeType = mime,
                sizeBytes = totalBytes,
            )
            val transferId = try {
                clipboardCoordinator.sendImage(source, sha256Hex, force = force)
            } catch (e: CancellationException) {
                if (!outgoingClipboardFiles.containsValue(tempFile)) {
                    runCatching { tempFile.delete() }
                }
                throw e
            } catch (_: Exception) {
                if (!outgoingClipboardFiles.containsValue(tempFile)) {
                    runCatching { tempFile.delete() }
                }
                null
            }
            if (transferId == null) {
                runCatching { tempFile.delete() }
                if (force) showToast("Unable to send clipboard image")
            }
        }
    }

    private fun ByteArray.toHexLower(): String = buildString(size * 2) {
        val hex = "0123456789abcdef"
        for (b in this@toHexLower) {
            val v = b.toInt() and 0xFF
            append(hex[v ushr 4])
            append(hex[v and 0x0F])
        }
    }

    private fun buildNotification(statusText: String): Notification {
        val launchIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val contentIntent = PendingIntent.getActivity(
            this,
            0,
            launchIntent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val sendClipboardPendingIntent = PendingIntent.getActivity(
            this,
            SEND_CLIPBOARD_NOTIF_REQ_CODE,
            ClipboardSyncActivity.createIntent(this),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(statusText)
            .setContentIntent(contentIntent)
            .addAction(
                android.R.drawable.ic_menu_share,
                "Send Clipboard",
                sendClipboardPendingIntent,
            )
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .build()
    }

    companion object {
        const val ACTION_START = "dev.phonelink.companion.action.START"
        const val ACTION_DISCONNECT = "dev.phonelink.companion.action.DISCONNECT"
        const val ACTION_UNPAIR = "dev.phonelink.companion.action.UNPAIR"
        const val ACTION_SEND_FILES = "dev.phonelink.companion.action.SEND_FILES"
        const val ACTION_CANCEL_TRANSFER = "dev.phonelink.companion.action.CANCEL_TRANSFER"
        const val ACTION_SEND_CLIPBOARD_TEXT = "dev.phonelink.companion.action.SEND_CLIPBOARD_TEXT"
        const val ACTION_SEND_CLIPBOARD_IMAGE = "dev.phonelink.companion.action.SEND_CLIPBOARD_IMAGE"
        const val ACTION_PHOTO_PERMISSION_CHANGED = "dev.phonelink.companion.action.PHOTO_PERMISSION_CHANGED"
        const val ACTION_SMS_PERMISSION_CHANGED = "dev.phonelink.companion.action.SMS_PERMISSION_CHANGED"
        const val ACTION_CALLS_PERMISSION_CHANGED = "dev.phonelink.companion.action.CALLS_PERMISSION_CHANGED"
        const val EXTRA_TRANSFER_ID = "transfer_id"
        const val EXTRA_CLIPBOARD_TEXT = "clipboard_text"
        const val EXTRA_CLIPBOARD_FORCE = "clipboard_force"
        const val EXTRA_FORCE_RECONNECT = "force_reconnect"

        const val CHANNEL_ID = "phonelink_connection"
        const val CAPTURE_PROMPT_CHANNEL_ID = "phonelink_capture_prompt"
        const val CHANNEL_TRANSFERS_ID = "phonelink_transfers"
        const val NOTIF_ID = 1001
        const val TRANSFER_NOTIF_ID = 1004
        private const val SEND_CLIPBOARD_NOTIF_REQ_CODE = 2001

        private const val INITIAL_BACKOFF_MS = 2_000L
        private const val MAX_BACKOFF_MS = 30_000L
        private const val STREAM_TOO_LARGE = -2L

        private val _connectionState =
            MutableStateFlow<ConnectionState>(ConnectionState.Disconnected)
        val connectionState: StateFlow<ConnectionState> = _connectionState.asStateFlow()

        internal fun shouldRestartConnectionLoop(
            action: String?,
            forceReconnect: Boolean,
            currentState: ConnectionState,
        ): Boolean = action == ACTION_START && (forceReconnect || currentState !is ConnectionState.Connected)

        fun start(context: Context, forceReconnect: Boolean = false) {
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_START
                if (forceReconnect) {
                    putExtra(EXTRA_FORCE_RECONNECT, true)
                }
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun disconnect(context: Context) {
            _connectionState.value = ConnectionState.Disconnected
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_DISCONNECT
            }
            runCatching { context.startService(intent) }
        }

        fun unpair(context: Context) {
            _connectionState.value = ConnectionState.Disconnected
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_UNPAIR
            }
            runCatching { context.startService(intent) }
        }

        fun sendFiles(context: Context, uris: List<Uri>) {
            if (uris.isEmpty()) return
            val clip = ClipData.newRawUri("PhoneLink files", uris.first()).apply {
                for (i in 1 until uris.size) {
                    addItem(ClipData.Item(uris[i]))
                }
            }
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_SEND_FILES
                clipData = clip
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun cancelTransfer(context: Context, transferId: String) {
            if (transferId.isBlank()) return
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_CANCEL_TRANSFER
                putExtra(EXTRA_TRANSFER_ID, transferId)
            }
            runCatching { context.startService(intent) }
        }

        fun sendClipboardText(context: Context, text: String, force: Boolean = true) {
            if (text.isEmpty()) return
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_SEND_CLIPBOARD_TEXT
                putExtra(EXTRA_CLIPBOARD_TEXT, text)
                putExtra(EXTRA_CLIPBOARD_FORCE, force)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun sendClipboardImage(context: Context, uri: Uri, force: Boolean = true) {
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_SEND_CLIPBOARD_IMAGE
                clipData = ClipData.newRawUri("PhoneLink clipboard image", uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                putExtra(EXTRA_CLIPBOARD_FORCE, force)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun notifyPhotoPermissionChanged(context: Context) {
            if (_connectionState.value !is ConnectionState.Connected) return
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_PHOTO_PERMISSION_CHANGED
            }
            runCatching { context.startService(intent) }
        }

        fun notifySmsPermissionChanged(context: Context) {
            if (_connectionState.value !is ConnectionState.Connected) return
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_SMS_PERMISSION_CHANGED
            }
            runCatching { context.startService(intent) }
        }

        fun notifyCallsPermissionChanged(context: Context) {
            if (_connectionState.value !is ConnectionState.Connected) return
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_CALLS_PERMISSION_CHANGED
            }
            runCatching { context.startService(intent) }
        }
    }
}
