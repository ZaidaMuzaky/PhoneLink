package dev.phonelink.companion

import android.Manifest
import android.content.ClipboardManager
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import dev.phonelink.companion.clipboard.ClipboardBridge
import dev.phonelink.companion.clipboard.ClipboardSyncActivity
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.net.ControlClient
import dev.phonelink.companion.notifications.NotificationBridge
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import dev.phonelink.companion.security.IdentityStore
import dev.phonelink.companion.service.ConnectionForegroundService
import dev.phonelink.companion.ui.HomeScreen
import dev.phonelink.companion.ui.NotificationFilterScreen
import dev.phonelink.companion.ui.PairingMode
import dev.phonelink.companion.ui.PairingScreen
import dev.phonelink.companion.ui.PermissionChecker
import dev.phonelink.companion.ui.PhotoPermissionState
import dev.phonelink.companion.ui.UiPreferences
import dev.phonelink.companion.ui.WelcomePairScreen
import dev.phonelink.companion.ui.theme.PhoneLinkTheme

private enum class AppScreen {
    WELCOME,
    PAIRING,
    HOME,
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
        val uiPreferences = UiPreferences(applicationContext)

        setContent {
            PhoneLinkTheme {
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = MaterialTheme.colorScheme.background,
                ) {
                    PhoneLinkApp(
                        identityStore = identityStore,
                        controlClient = controlClient,
                        uiPreferences = uiPreferences,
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
    uiPreferences: UiPreferences,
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
            if (identityStore.isPaired()) AppScreen.HOME else AppScreen.WELCOME,
        )
    }
    var pairingInitialMode by rememberSaveable { mutableStateOf(PairingMode.QR) }
    var pairingFromHome by rememberSaveable { mutableStateOf(false) }
    var notificationDeniedNote by rememberSaveable { mutableStateOf(false) }
    var pendingQrAfterNotificationPrompt by rememberSaveable { mutableStateOf(false) }

    var restrictedBannerDismissed by remember {
        mutableStateOf(uiPreferences.restrictedBannerDismissed)
    }
    var autostartChecked by remember {
        mutableStateOf(uiPreferences.autostartChecked)
    }
    var backgroundPopupChecked by remember {
        mutableStateOf(uiPreferences.backgroundPopupChecked)
    }

    fun refreshAll() {
        onboardingStatus = PermissionChecker.check(context, identityStore)
        pinnedDesktop = identityStore.getPinnedDesktop()
    }

    val postNotificationsLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission(),
    ) { granted ->
        refreshAll()
        if (pendingQrAfterNotificationPrompt) {
            pendingQrAfterNotificationPrompt = false
            if (!granted) {
                notificationDeniedNote = true
            }
            pairingFromHome = false
            pairingInitialMode = PairingMode.QR
            currentScreen = AppScreen.PAIRING
        } else if (!granted) {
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

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        contentWindowInsets = WindowInsets(0),
    ) { _ ->
        val safeModifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()

        when (currentScreen) {
            AppScreen.WELCOME -> {
                WelcomePairScreen(
                    notificationsGranted = onboardingStatus.postNotifications,
                    notificationDeniedNote = notificationDeniedNote,
                    onScanQr = {
                        refreshAll()
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                            !onboardingStatus.postNotifications
                        ) {
                            pendingQrAfterNotificationPrompt = true
                            postNotificationsLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                        } else {
                            pairingFromHome = false
                            pairingInitialMode = PairingMode.QR
                            currentScreen = AppScreen.PAIRING
                        }
                    },
                    onEnterCode = {
                        refreshAll()
                        pairingFromHome = false
                        pairingInitialMode = PairingMode.MANUAL
                        currentScreen = AppScreen.PAIRING
                    },
                    modifier = safeModifier,
                )
            }

            AppScreen.PAIRING -> {
                key(pairingInitialMode, pairingFromHome) {
                    PairingScreen(
                        controlClient = controlClient,
                        initialMode = pairingInitialMode,
                        backLabel = if (pairingFromHome) "Cancel" else "Back",
                        onPaired = {
                            val wasFromHome = pairingFromHome
                            pairingFromHome = false
                            refreshAll()
                            if (wasFromHome &&
                                ConnectionForegroundService.connectionState.value !is ConnectionState.Disconnected
                            ) {
                                ConnectionForegroundService.disconnect(context)
                            }
                            runCatching { ConnectionForegroundService.start(context) }
                            currentScreen = AppScreen.HOME
                        },
                        onBackToOnboarding = {
                            val wasFromHome = pairingFromHome
                            pairingFromHome = false
                            refreshAll()
                            currentScreen = if (wasFromHome) AppScreen.HOME else AppScreen.WELCOME
                        },
                        modifier = safeModifier,
                    )
                }
            }

            AppScreen.HOME -> {
                val connectionState by ConnectionForegroundService.connectionState.collectAsState()
                LaunchedEffect(connectionState) {
                    if (connectionState is ConnectionState.Connected) {
                        pinnedDesktop = identityStore.getPinnedDesktop()
                    }
                }
                HomeScreen(
                    status = onboardingStatus,
                    pinnedDesktop = pinnedDesktop,
                    connectionState = connectionState,
                    restrictedBannerDismissed = restrictedBannerDismissed,
                    autostartChecked = autostartChecked,
                    backgroundPopupChecked = backgroundPopupChecked,
                    onRefreshStatus = ::refreshAll,
                    onDismissRestrictedBanner = {
                        restrictedBannerDismissed = true
                        uiPreferences.restrictedBannerDismissed = true
                    },
                    onAutostartCheckedChange = { checked ->
                        autostartChecked = checked
                        uiPreferences.autostartChecked = checked
                    },
                    onBackgroundPopupCheckedChange = { checked ->
                        backgroundPopupChecked = checked
                        uiPreferences.backgroundPopupChecked = checked
                    },
                    onRequestPostNotifications = {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                            pendingQrAfterNotificationPrompt = false
                            postNotificationsLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                        } else {
                            PermissionChecker.openNotificationSettings(context)
                        }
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
                    onReconnect = {
                        runCatching { ConnectionForegroundService.start(context) }
                    },
                    onDisconnect = {
                        ConnectionForegroundService.disconnect(context)
                    },
                    onPairNewDevice = {
                        pairingFromHome = true
                        pairingInitialMode = PairingMode.QR
                        currentScreen = AppScreen.PAIRING
                    },
                    onUnpair = {
                        ConnectionForegroundService.unpair(context)
                        identityStore.clearPairing()
                        refreshAll()
                        currentScreen = AppScreen.WELCOME
                    },
                    onOpenNotificationFilter = {
                        currentScreen = AppScreen.NOTIFICATION_FILTER
                    },
                    modifier = Modifier.fillMaxSize(),
                )
            }

            AppScreen.NOTIFICATION_FILTER -> {
                BackHandler { currentScreen = AppScreen.HOME }
                NotificationFilterScreen(
                    onBack = { currentScreen = AppScreen.HOME },
                    modifier = safeModifier,
                )
            }
        }
    }
}
