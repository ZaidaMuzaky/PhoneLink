package dev.phonelink.companion

import android.Manifest
import android.content.ClipboardManager
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import dev.phonelink.companion.clipboard.ClipboardBridge
import dev.phonelink.companion.clipboard.ClipboardSyncActivity
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.net.ControlClient
import dev.phonelink.companion.notifications.NotificationBridge
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import dev.phonelink.companion.security.IdentityStore
import dev.phonelink.companion.security.PinnedDesktop
import dev.phonelink.companion.service.ConnectionForegroundService
import dev.phonelink.companion.transfer.TransferBridge
import dev.phonelink.companion.transfer.TransferRecord
import dev.phonelink.companion.ui.NotificationFilterScreen
import dev.phonelink.companion.ui.OnboardingScreen
import dev.phonelink.companion.ui.PairingScreen
import dev.phonelink.companion.ui.PermissionChecker
import dev.phonelink.companion.ui.PhotoPermissionState
import java.util.Locale

private enum class AppScreen {
    ONBOARDING,
    PAIRING,
    DASHBOARD,
    NOTIFICATION_FILTER,
}

class MainActivity : ComponentActivity() {
    private var lastPhotoPermissionState: PhotoPermissionState? = null
    private var lastSmsPermissionGranted: Boolean? = null
    private var lastCallsPermissionGranted: Boolean? = null
    private var lastPhoneStatePermissionGranted: Boolean? = null

    internal fun syncPhotoPermissionState(forceNotify: Boolean = false) {
        val current = PermissionChecker.checkPhotoPermission(applicationContext)
        val previous = lastPhotoPermissionState
        lastPhotoPermissionState = current
        if (forceNotify ||
            (previous != null && PermissionChecker.shouldNotifyPhotoPermissionChange(previous, current))
        ) {
            ConnectionForegroundService.notifyPhotoPermissionChanged(applicationContext)
        }
    }

    internal fun syncSmsPermissionState(
        forceNotify: Boolean = false,
        onChanged: () -> Unit = {
            ConnectionForegroundService.notifySmsPermissionChanged(applicationContext)
        },
    ) {
        val current = PermissionChecker.checkSmsPermission(applicationContext)
        val previous = lastSmsPermissionGranted
        lastSmsPermissionGranted = current
        if (forceNotify ||
            (previous != null && PermissionChecker.shouldNotifySmsPermissionChange(previous, current))
        ) {
            onChanged()
        }
    }

    internal fun syncCallsPermissionState(
        forceNotify: Boolean = false,
        onCallsChanged: () -> Unit = {
            runCatching {
                ConnectionForegroundService.notifyCallsPermissionChanged(applicationContext)
            }
        },
        onSmsChanged: () -> Unit = {
            runCatching {
                ConnectionForegroundService.notifySmsPermissionChanged(applicationContext)
            }
        },
    ) {
        val currentCalls = PermissionChecker.checkCallsPermission(applicationContext)
        val currentPhoneState = PermissionChecker.checkPhoneStatePermission(applicationContext)
        val previousCalls = lastCallsPermissionGranted
        val previousPhoneState = lastPhoneStatePermissionGranted
        lastCallsPermissionGranted = currentCalls
        lastPhoneStatePermissionGranted = currentPhoneState

        val callsFlipped = previousCalls != null &&
            PermissionChecker.shouldNotifyCallsPermissionChange(previousCalls, currentCalls)
        val phoneStateFlipped = previousPhoneState != null &&
            PermissionChecker.shouldNotifyCallsPermissionChange(previousPhoneState, currentPhoneState)

        if (forceNotify || callsFlipped || phoneStateFlipped) {
            onCallsChanged()
        }
        if (phoneStateFlipped) {
            onSmsChanged()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        lastPhotoPermissionState = PermissionChecker.checkPhotoPermission(applicationContext)
        lastSmsPermissionGranted = PermissionChecker.checkSmsPermission(applicationContext)
        lastCallsPermissionGranted = PermissionChecker.checkCallsPermission(applicationContext)
        lastPhoneStatePermissionGranted = PermissionChecker.checkPhoneStatePermission(applicationContext)
        val identityStore = IdentityStore(applicationContext)
        runCatching { identityStore.getOrCreateClientIdentity() }
        val controlClient = ControlClient(identityStore)

        setContent {
            MaterialTheme {
                Surface(modifier = Modifier.fillMaxSize()) {
                    PhoneLinkApp(
                        identityStore = identityStore,
                        controlClient = controlClient,
                        onPhotoPermissionDialogResult = { syncPhotoPermissionState(forceNotify = true) },
                        onSmsPermissionDialogResult = { syncSmsPermissionState(forceNotify = true) },
                        onCallsPermissionDialogResult = { syncCallsPermissionState(forceNotify = true) },
                    )
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
        NotificationBridge.requestRebindIfNeeded(applicationContext)
        syncPhotoPermissionState(forceNotify = false)
        syncSmsPermissionState(forceNotify = false)
        syncCallsPermissionState(forceNotify = false)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus) return
        if (ClipboardSyncActivity.shouldSuppressFocusAutoSync(SystemClock.elapsedRealtime())) return
        if (ConnectionForegroundService.connectionState.value !is ConnectionState.Connected) return
        val cm = getSystemService(ClipboardManager::class.java) ?: return
        val clip = try {
            cm.primaryClip
        } catch (_: SecurityException) {
            return
        } ?: return
        if (ClipboardBridge.isClipSensitive(clip.description) || clip.itemCount <= 0) return
        val item = clip.getItemAt(0)
        val text = item.text?.toString()
        if (!text.isNullOrEmpty()) {
            if (text.toByteArray(Charsets.UTF_8).size <= Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES) {
                runCatching {
                    ConnectionForegroundService.sendClipboardText(applicationContext, text, force = false)
                }
            }
            return
        }
        val uri = item.uri ?: return
        val isImageMime = clip.description?.hasMimeType("image/*") == true ||
            runCatching { contentResolver.getType(uri)?.startsWith("image/") == true }.getOrDefault(false)
        if (isImageMime) {
            runCatching {
                ConnectionForegroundService.sendClipboardImage(applicationContext, uri, force = false)
            }
        }
    }
}

@Composable
private fun PhoneLinkApp(
    identityStore: IdentityStore,
    controlClient: ControlClient,
    onPhotoPermissionDialogResult: () -> Unit,
    onSmsPermissionDialogResult: () -> Unit,
    onCallsPermissionDialogResult: () -> Unit = {},
) {
    val context = LocalContext.current
    var onboardingStatus by remember {
        mutableStateOf(PermissionChecker.check(context, identityStore))
    }
    var pinnedDesktop by remember {
        mutableStateOf(identityStore.getPinnedDesktop())
    }
    var currentScreen by rememberSaveable {
        mutableStateOf(
            if (identityStore.isPaired()) AppScreen.DASHBOARD else AppScreen.ONBOARDING,
        )
    }

    fun refreshAll() {
        onboardingStatus = PermissionChecker.check(context, identityStore)
        pinnedDesktop = identityStore.getPinnedDesktop()
    }

    val postNotificationsLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission(),
    ) { granted ->
        refreshAll()
        if (!granted) {
            PermissionChecker.openNotificationSettings(context)
        }
    }

    val photoPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions(),
    ) { _ ->
        refreshAll()
        onPhotoPermissionDialogResult()
    }

    val smsPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions(),
    ) { _ ->
        refreshAll()
        onSmsPermissionDialogResult()
    }

    val contactsPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions(),
    ) { _ ->
        refreshAll()
    }

    val callsPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions(),
    ) { _ ->
        refreshAll()
        onCallsPermissionDialogResult()
    }

    LaunchedEffect(Unit) {
        if (identityStore.isPaired() &&
            ConnectionForegroundService.connectionState.value !is ConnectionState.Connected
        ) {
            runCatching { ConnectionForegroundService.start(context) }
        }
    }

    Scaffold { innerPadding ->
        val contentModifier = Modifier
            .fillMaxSize()
            .padding(innerPadding)

        when (currentScreen) {
            AppScreen.ONBOARDING -> {
                OnboardingScreen(
                    status = onboardingStatus,
                    onRefreshStatus = ::refreshAll,
                    onRequestPostNotifications = {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                            postNotificationsLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                        } else {
                            PermissionChecker.openNotificationSettings(context)
                        }
                    },
                    onContinueToPairing = {
                        refreshAll()
                        currentScreen = AppScreen.PAIRING
                    },
                    onRequestPhotoPermission = {
                        val permissions = when {
                            Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE -> arrayOf(
                                Manifest.permission.READ_MEDIA_IMAGES,
                                Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED,
                            )

                            Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU -> arrayOf(
                                Manifest.permission.READ_MEDIA_IMAGES,
                            )

                            else -> arrayOf(
                                Manifest.permission.READ_EXTERNAL_STORAGE,
                            )
                        }
                        photoPermissionLauncher.launch(permissions)
                    },
                    onRequestSmsPermission = {
                        smsPermissionLauncher.launch(
                            arrayOf(
                                Manifest.permission.READ_SMS,
                                Manifest.permission.RECEIVE_SMS,
                                Manifest.permission.SEND_SMS,
                            ),
                        )
                    },
                    onRequestContactsPermission = {
                        contactsPermissionLauncher.launch(
                            arrayOf(Manifest.permission.READ_CONTACTS),
                        )
                    },
                    onRequestCallsPermission = {
                        callsPermissionLauncher.launch(
                            arrayOf(
                                Manifest.permission.READ_PHONE_STATE,
                                Manifest.permission.READ_CALL_LOG,
                                Manifest.permission.CALL_PHONE,
                                Manifest.permission.ANSWER_PHONE_CALLS,
                            ),
                        )
                    },
                    onBackToDashboard = if (onboardingStatus.paired) {
                        { currentScreen = AppScreen.DASHBOARD }
                    } else {
                        null
                    },
                    modifier = contentModifier,
                )
            }

            AppScreen.PAIRING -> {
                PairingScreen(
                    controlClient = controlClient,
                    onPaired = {
                        refreshAll()
                        runCatching { ConnectionForegroundService.start(context) }
                        currentScreen = AppScreen.DASHBOARD
                    },
                    onBackToOnboarding = {
                        refreshAll()
                        currentScreen = AppScreen.ONBOARDING
                    },
                    modifier = contentModifier,
                )
            }

            AppScreen.DASHBOARD -> {
                val connectionState by ConnectionForegroundService.connectionState.collectAsState()
                LaunchedEffect(connectionState) {
                    if (connectionState is ConnectionState.Connected) {
                        pinnedDesktop = identityStore.getPinnedDesktop()
                    }
                }
                DashboardScreen(
                    pinnedDesktop = pinnedDesktop,
                    connectionState = connectionState,
                    onReconnect = {
                        runCatching { ConnectionForegroundService.start(context) }
                    },
                    onDisconnect = {
                        ConnectionForegroundService.disconnect(context)
                    },
                    onUnpair = {
                        ConnectionForegroundService.unpair(context)
                        identityStore.clearPairing()
                        refreshAll()
                        currentScreen = AppScreen.ONBOARDING
                    },
                    onOpenSetup = {
                        refreshAll()
                        currentScreen = AppScreen.ONBOARDING
                    },
                    onOpenNotificationFilter = {
                        currentScreen = AppScreen.NOTIFICATION_FILTER
                    },
                    modifier = contentModifier,
                )
            }

            AppScreen.NOTIFICATION_FILTER -> {
                NotificationFilterScreen(
                    onBack = { currentScreen = AppScreen.DASHBOARD },
                    modifier = contentModifier,
                )
            }
        }
    }
}

@Composable
private fun DashboardScreen(
    pinnedDesktop: PinnedDesktop?,
    connectionState: ConnectionState,
    onReconnect: () -> Unit,
    onDisconnect: () -> Unit,
    onUnpair: () -> Unit,
    onOpenSetup: () -> Unit,
    onOpenNotificationFilter: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var confirmUnpair by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val transfers by TransferBridge.transfers.collectAsState()
    val openDocumentsLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenMultipleDocuments(),
    ) { uris ->
        if (uris.isNotEmpty()) {
            if (ConnectionForegroundService.connectionState.value is ConnectionState.Connected) {
                runCatching {
                    ConnectionForegroundService.sendFiles(context, uris)
                }.onFailure {
                    Toast.makeText(context, "Unable to start file transfer", Toast.LENGTH_SHORT).show()
                }
            } else {
                Toast.makeText(context, "Connect to desktop first to send files", Toast.LENGTH_SHORT).show()
            }
        }
    }

    if (confirmUnpair) {
        AlertDialog(
            onDismissRequest = { confirmUnpair = false },
            title = { Text("Unpair Desktop?") },
            text = {
                Text(
                    "This removes the pinned desktop certificate and disconnects the background service. You will need to pair again to reconnect.",
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        confirmUnpair = false
                        onUnpair()
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.error,
                        contentColor = MaterialTheme.colorScheme.onError,
                    ),
                ) {
                    Text("Unpair")
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmUnpair = false }) {
                    Text("Cancel")
                }
            },
        )
    }

    val (statusLabel, isConnected) = when (connectionState) {
        is ConnectionState.Connected -> "Connected to ${connectionState.hostName}" to true
        is ConnectionState.Connecting -> "Connecting…" to false
        is ConnectionState.Disconnected -> "Disconnected" to false
        is ConnectionState.Error -> "Error: ${connectionState.message}" to false
    }

    Column(
        modifier = modifier
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text(
            text = "PhoneLink",
            style = MaterialTheme.typography.headlineMedium,
            fontWeight = FontWeight.SemiBold,
        )

        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(
                containerColor = if (isConnected) {
                    MaterialTheme.colorScheme.primaryContainer
                } else {
                    MaterialTheme.colorScheme.surfaceVariant
                },
            ),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = "Connection Status",
                    style = MaterialTheme.typography.labelMedium,
                )
                Text(
                    text = statusLabel,
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.SemiBold,
                )

                if (pinnedDesktop != null) {
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "Desktop: ${pinnedDesktop.hostName}",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                    Text(
                        text = "Address: ${pinnedDesktop.host}:${pinnedDesktop.port}",
                        style = MaterialTheme.typography.bodySmall,
                        fontFamily = FontFamily.Monospace,
                    )
                    Text(
                        text = "Fingerprint: ${pinnedDesktop.sha256Hex.take(16)}…",
                        style = MaterialTheme.typography.bodySmall,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Button(
                onClick = onReconnect,
                modifier = Modifier.weight(1f),
            ) {
                Text("Reconnect")
            }

            OutlinedButton(
                onClick = onDisconnect,
                modifier = Modifier.weight(1f),
            ) {
                Text("Disconnect")
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Button(
                onClick = { openDocumentsLauncher.launch(arrayOf("*/*")) },
                enabled = isConnected,
                modifier = Modifier.weight(1f),
            ) {
                Text("Send Files")
            }

            Button(
                onClick = {
                    context.startActivity(ClipboardSyncActivity.createIntent(context))
                },
                enabled = isConnected,
                modifier = Modifier.weight(1f),
            ) {
                Text("Send Clipboard")
            }
        }

        if (transfers.isNotEmpty()) {
            RecentTransfersCard(
                transfers = transfers.take(5),
                hasFinished = transfers.any { !it.isActive },
                onCancel = { transferId ->
                    ConnectionForegroundService.cancelTransfer(context, transferId)
                },
                onClearFinished = {
                    TransferBridge.clearFinished()
                },
            )
        }

        OutlinedButton(
            onClick = onOpenSetup,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text("HyperOS Setup Checklist")
        }

        OutlinedButton(
            onClick = onOpenNotificationFilter,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text("Per-App Notification Filter")
        }

        Spacer(modifier = Modifier.weight(1f))

        OutlinedButton(
            onClick = { confirmUnpair = true },
            colors = ButtonDefaults.outlinedButtonColors(
                contentColor = MaterialTheme.colorScheme.error,
            ),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text("Unpair Desktop")
        }
    }
}

@Composable
private fun RecentTransfersCard(
    transfers: List<TransferRecord>,
    hasFinished: Boolean,
    onCancel: (String) -> Unit,
    onClearFinished: () -> Unit,
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceVariant,
        ),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Recent Transfers",
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                )
                TextButton(
                    onClick = onClearFinished,
                    enabled = hasFinished,
                ) {
                    Text("Clear")
                }
            }

            transfers.forEachIndexed { index, rec ->
                if (index > 0) {
                    HorizontalDivider()
                }
                TransferRow(
                    record = rec,
                    onCancel = { onCancel(rec.transferId) },
                )
            }
        }
    }
}

@Composable
private fun TransferRow(
    record: TransferRecord,
    onCancel: () -> Unit,
) {
    val directionPrefix = if (record.direction == "phone_to_desktop") "↑" else "↓"
    val displayName = record.savedName.ifBlank { record.filename }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "$directionPrefix $displayName",
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Medium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (record.isActive) {
                TextButton(onClick = onCancel) {
                    Text("Cancel")
                }
            }
        }

        if (record.isActive) {
            if (record.sizeBytes > 0L) {
                val progress = (record.bytesTransferred.toFloat() / record.sizeBytes.toFloat())
                    .coerceIn(0f, 1f)
                LinearProgressIndicator(
                    progress = { progress },
                    modifier = Modifier.fillMaxWidth(),
                )
                Text(
                    text = if (record.state == TransferRecord.STATE_PENDING) {
                        "Waiting… (${formatTransferBytes(record.sizeBytes)})"
                    } else {
                        "${formatTransferBytes(record.bytesTransferred)} / ${formatTransferBytes(record.sizeBytes)}"
                    },
                    style = MaterialTheme.typography.bodySmall,
                )
            } else {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                Text(
                    text = if (record.state == TransferRecord.STATE_PENDING) "Waiting…" else "Transferring…",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        } else {
            val statusText = when (record.state) {
                TransferRecord.STATE_COMPLETED -> {
                    if (record.direction == "phone_to_desktop") {
                        "Sent • ${formatTransferBytes(record.bytesTransferred)}"
                    } else {
                        "Saved to Download/PhoneLink • ${formatTransferBytes(record.bytesTransferred)}"
                    }
                }
                TransferRecord.STATE_FAILED -> {
                    if (record.error.isNotBlank()) "Failed: ${record.error}" else "Failed"
                }
                TransferRecord.STATE_CANCELLED -> {
                    if (record.error.isNotBlank() && record.error != "user_cancelled") {
                        "Cancelled (${record.error})"
                    } else {
                        "Cancelled"
                    }
                }
                else -> record.state
            }
            Text(
                text = statusText,
                style = MaterialTheme.typography.bodySmall,
                color = if (record.state == TransferRecord.STATE_FAILED) {
                    MaterialTheme.colorScheme.error
                } else {
                    MaterialTheme.colorScheme.onSurfaceVariant
                },
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

private fun formatTransferBytes(bytes: Long): String = when {
    bytes < 1_024L -> "$bytes B"
    bytes < 1_048_576L -> "${bytes / 1_024L} KB"
    bytes < 1_073_741_824L -> String.format(Locale.US, "%.1f MB", bytes / 1_048_576.0)
    else -> String.format(Locale.US, "%.2f GB", bytes / 1_073_741_824.0)
}
