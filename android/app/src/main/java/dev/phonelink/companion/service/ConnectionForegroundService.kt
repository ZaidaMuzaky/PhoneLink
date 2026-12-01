package dev.phonelink.companion.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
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
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.net.ControlClient
import dev.phonelink.companion.net.DiscoveryClient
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
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class ConnectionForegroundService : Service() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private lateinit var identityStore: IdentityStore
    private lateinit var discoveryClient: DiscoveryClient
    private lateinit var controlClient: ControlClient
    private lateinit var notificationManager: NotificationManager

    private var connectionLoopJob: Job? = null

    override fun onCreate() {
        super.onCreate()
        identityStore = IdentityStore(applicationContext)
        discoveryClient = DiscoveryClient(applicationContext)
        controlClient = ControlClient(identityStore)
        notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        createNotificationChannel()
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
        stopConnectionLoop()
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
                }

                is ConnectionState.Error -> {
                    _connectionState.value = state
                    updateNotification("Reconnecting to $fallbackHostName…")
                }

                is ConnectionState.Disconnected -> {
                    if (reachedConnected || _connectionState.value !is ConnectionState.Error) {
                        _connectionState.value = state
                        updateNotification("Disconnected from $fallbackHostName")
                    }
                }
            }
        }
        return reachedConnected
    }

    private fun stopConnectionLoop() {
        connectionLoopJob?.cancel()
        connectionLoopJob = null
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
        notificationManager.createNotificationChannel(channel)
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
