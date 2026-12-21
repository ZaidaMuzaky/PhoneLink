package dev.phonelink.companion.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Network
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import dev.phonelink.companion.MainActivity
import dev.phonelink.companion.R
import dev.phonelink.companion.device.AndroidSystemToggleAdapter
import dev.phonelink.companion.device.DeviceStatusMonitor
import dev.phonelink.companion.device.QuickToggleController
import dev.phonelink.companion.input.AccessibilityInputBridge
import dev.phonelink.companion.media.MediaSessionBridge
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.net.ControlClient
import dev.phonelink.companion.net.DiscoveryClient
import dev.phonelink.companion.notifications.AppCatalogProvider
import dev.phonelink.companion.notifications.NotificationBridge
import dev.phonelink.companion.notifications.NotificationBridgeEvent
import dev.phonelink.companion.notifications.NotificationFilterStore
import dev.phonelink.companion.notifications.PhoneLinkNotificationListener
import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.InputEventPayload
import dev.phonelink.companion.protocol.MediaActionPayload
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.NotificationDismissPayload
import dev.phonelink.companion.protocol.NotificationFilterUpdatePayload
import dev.phonelink.companion.protocol.NotificationPostPayload
import dev.phonelink.companion.protocol.NotificationReplyPayload
import dev.phonelink.companion.protocol.NotificationSyncPayload
import dev.phonelink.companion.protocol.QuickTogglePayload
import dev.phonelink.companion.protocol.ScreenConfigPayload
import dev.phonelink.companion.protocol.ScreenStartPayload
import dev.phonelink.companion.protocol.ScreenStopPayload
import dev.phonelink.companion.screen.ScreenCaptureActivity
import dev.phonelink.companion.screen.ScreenCaptureForegroundService
import dev.phonelink.companion.screen.ScreenSessionBridge
import dev.phonelink.companion.screen.ScreenSessionEvent
import dev.phonelink.companion.security.IdentityStore
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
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

    private val snapshotPushMutex = Mutex()
    private val screenConfigLock = Any()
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
                stopSelf()
                return START_NOT_STICKY
            }

            ACTION_UNPAIR -> {
                stopConnectionLoop()
                identityStore.clearPairing()
                _connectionState.value = ConnectionState.Disconnected
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }

            ACTION_START, null -> {
                promoteToForeground("Waiting for paired desktop…")
                if (!identityStore.isPaired()) {
                    _connectionState.value = ConnectionState.Disconnected
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                    return START_NOT_STICKY
                }
                if (intent?.action == ACTION_START && _connectionState.value !is ConnectionState.Connected) {
                    stopConnectionLoop()
                }
                ensureConnectionLoopRunning()
                return START_STICKY
            }

            else -> return START_STICKY
        }
    }

    override fun onDestroy() {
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
        activeSessionJob = serviceScope.launch {
            deviceStatusMonitor.refreshNow()
            mediaSessionBridge.refresh()

            sendSafely(deviceStatusMonitor.deviceStatus.value.toEnvelope())
            sendSafely(deviceStatusMonitor.lockState.value.toEnvelope())
            sendSafely(mediaSessionBridge.mediaMetadata.value.toEnvelope())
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

    private fun stopActiveSession() {
        activeSessionJob?.cancel()
        activeSessionJob = null
        cancelCapturePromptNotification()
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
        notificationManager.createNotificationChannel(channel)
        notificationManager.createNotificationChannel(capturePromptChannel)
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

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(statusText)
            .setContentIntent(contentIntent)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .build()
    }

    companion object {
        const val ACTION_START = "dev.phonelink.companion.action.START"
        const val ACTION_DISCONNECT = "dev.phonelink.companion.action.DISCONNECT"
        const val ACTION_UNPAIR = "dev.phonelink.companion.action.UNPAIR"

        const val CHANNEL_ID = "phonelink_connection"
        const val CAPTURE_PROMPT_CHANNEL_ID = "phonelink_capture_prompt"
        const val NOTIF_ID = 1001

        private const val INITIAL_BACKOFF_MS = 2_000L
        private const val MAX_BACKOFF_MS = 30_000L

        private val _connectionState =
            MutableStateFlow<ConnectionState>(ConnectionState.Disconnected)
        val connectionState: StateFlow<ConnectionState> = _connectionState.asStateFlow()

        fun start(context: Context) {
            val intent = Intent(context, ConnectionForegroundService::class.java).apply {
                action = ACTION_START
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
    }
}
