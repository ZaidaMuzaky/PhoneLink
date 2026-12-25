package dev.phonelink.companion.ui

import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.displayCutoutPadding
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import dev.phonelink.companion.clipboard.ClipboardSyncActivity
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.security.PinnedDesktop
import dev.phonelink.companion.service.ConnectionForegroundService
import dev.phonelink.companion.transfer.TransferBridge
import dev.phonelink.companion.transfer.TransferRecord
import dev.phonelink.companion.ui.components.PhoneLinkLogo
import dev.phonelink.companion.ui.theme.LocalPhoneLinkStatusColors
import dev.phonelink.companion.ui.theme.PhoneLinkSpacing
import java.util.Locale

enum class SmsTileAction {
    REQUEST_SMS,
    REQUEST_CONTACTS,
    NONE,
}

data class SmsTileUiState(
    val isOn: Boolean,
    val badgeText: String,
    val subLabel: String,
    val action: SmsTileAction,
)

fun heroConnectionLabel(state: ConnectionState): String = when (state) {
    is ConnectionState.Connected -> "Connected"
    ConnectionState.Connecting -> "Connecting…"
    ConnectionState.Disconnected, is ConnectionState.Error -> "Disconnected"
}

fun resolveSmsTileUiState(status: OnboardingStatus): SmsTileUiState = when {
    status.smsPermissionGranted && status.contactsPermissionGranted -> SmsTileUiState(
        isOn = true,
        badgeText = "On",
        subLabel = "Texts & names",
        action = SmsTileAction.NONE,
    )

    status.smsPermissionGranted -> SmsTileUiState(
        isOn = false,
        badgeText = "Grant",
        subLabel = "Contacts",
        action = SmsTileAction.REQUEST_CONTACTS,
    )

    else -> SmsTileUiState(
        isOn = false,
        badgeText = "Off",
        subLabel = "Grant access",
        action = SmsTileAction.REQUEST_SMS,
    )
}

@Composable
fun HomeScreen(
    status: OnboardingStatus,
    pinnedDesktop: PinnedDesktop?,
    connectionState: ConnectionState,
    restrictedBannerDismissed: Boolean,
    autostartChecked: Boolean,
    backgroundPopupChecked: Boolean,
    onRefreshStatus: () -> Unit,
    onDismissRestrictedBanner: () -> Unit,
    onAutostartCheckedChange: (Boolean) -> Unit,
    onBackgroundPopupCheckedChange: (Boolean) -> Unit,
    onRequestPostNotifications: () -> Unit,
    onRequestPhotoPermission: () -> Unit,
    onRequestSmsPermission: () -> Unit,
    onRequestContactsPermission: () -> Unit,
    onRequestCallsPermission: () -> Unit,
    onReconnect: () -> Unit,
    onDisconnect: () -> Unit,
    onPairNewDevice: () -> Unit,
    onUnpair: () -> Unit,
    onOpenNotificationFilter: () -> Unit,
    modifier: Modifier = Modifier,
    isXiaomiDevice: Boolean = PermissionChecker.isXiaomiDevice(),
) {
    val context = LocalContext.current
    @Suppress("DEPRECATION")
    val lifecycleOwner = LocalLifecycleOwner.current
    val transfers by TransferBridge.transfers.collectAsState()
    val statusColors = LocalPhoneLinkStatusColors.current

    var menuExpanded by remember { mutableStateOf(false) }
    var confirmUnpair by remember { mutableStateOf(false) }
    var detailsExpanded by rememberSaveable { mutableStateOf(false) }

    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                onRefreshStatus()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }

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

    val isConnected = connectionState is ConnectionState.Connected
    val navBarBottom = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    val showPostNotificationsBanner = PermissionChecker.shouldShowPostNotificationsBanner(status)
    val showRestrictedBanner = PermissionChecker.shouldShowRestrictedBanner(status, restrictedBannerDismissed)
    val activeCount = PermissionChecker.activeFeatureCount(status)
    val smsTileState = resolveSmsTileUiState(status)

    Box(modifier = modifier.fillMaxSize()) {
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .displayCutoutPadding(),
            contentPadding = PaddingValues(
                start = PhoneLinkSpacing.lg,
                end = PhoneLinkSpacing.lg,
                top = PhoneLinkSpacing.sm,
                bottom = 104.dp + navBarBottom,
            ),
            verticalArrangement = Arrangement.spacedBy(PhoneLinkSpacing.md),
        ) {
            item(key = "top_bar") {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = PhoneLinkSpacing.xs),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    PhoneLinkLogo(size = 26.dp)
                    Spacer(modifier = Modifier.width(10.dp))
                    Text(
                        text = "PhoneLink",
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Bold,
                        color = MaterialTheme.colorScheme.onBackground,
                        modifier = Modifier.weight(1f),
                    )
                    Box {
                        IconButton(
                            onClick = { menuExpanded = true },
                            modifier = Modifier.semantics { contentDescription = "More options" },
                        ) {
                            MoreVertGlyph(color = MaterialTheme.colorScheme.onBackground)
                        }
                        DropdownMenu(
                            expanded = menuExpanded,
                            onDismissRequest = { menuExpanded = false },
                        ) {
                            DropdownMenuItem(
                                text = { Text("Pair New Device") },
                                onClick = {
                                    menuExpanded = false
                                    onPairNewDevice()
                                },
                            )
                            DropdownMenuItem(
                                text = {
                                    Text(
                                        text = "Unpair Desktop",
                                        color = MaterialTheme.colorScheme.error,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    confirmUnpair = true
                                },
                            )
                        }
                    }
                }
            }

            item(key = "hero_card") {
                HeroConnectionCard(
                    connectionState = connectionState,
                    pinnedDesktop = pinnedDesktop,
                    activeCount = activeCount,
                    detailsExpanded = detailsExpanded,
                    onToggleDetails = { detailsExpanded = !detailsExpanded },
                    onReconnect = onReconnect,
                    onDisconnect = onDisconnect,
                )
            }

            if (showPostNotificationsBanner) {
                item(key = "post_notifications_banner") {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(22.dp),
                        color = statusColors.warningContainer,
                        border = BorderStroke(1.dp, statusColors.warning.copy(alpha = 0.4f)),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 16.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Text(
                                text = "Notifications are off — enable them to keep background sync reliable.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurface,
                                modifier = Modifier.weight(1f),
                            )
                            Button(
                                onClick = onRequestPostNotifications,
                                shape = RoundedCornerShape(percent = 50),
                                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                            ) {
                                Text("Enable")
                            }
                        }
                    }
                }
            }

            if (showRestrictedBanner) {
                item(key = "restricted_settings_banner") {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(22.dp),
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
                    ) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(start = 16.dp, end = 8.dp, top = 12.dp, bottom = 14.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.Top,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(
                                    text = "Button greyed out? Sideloaded apps need App Info → ⋮ → Allow restricted settings once. Hides automatically after your first grant.",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurface,
                                    modifier = Modifier
                                        .weight(1f)
                                        .padding(top = 4.dp),
                                )
                                IconButton(
                                    onClick = onDismissRestrictedBanner,
                                    modifier = Modifier
                                        .size(32.dp)
                                        .semantics { contentDescription = "Dismiss banner" },
                                ) {
                                    CloseGlyph(color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                            OutlinedButton(
                                onClick = { PermissionChecker.openAppInfo(context) },
                                shape = RoundedCornerShape(percent = 50),
                            ) {
                                Text("Open App Info")
                            }
                        }
                    }
                }
            }

            item(key = "notifications_media_card") {
                NotificationsMediaCard(
                    notificationAccess = status.notificationAccess,
                    dndAccess = status.dndAccess,
                    onOpenNotificationListener = {
                        PermissionChecker.openNotificationListenerSettings(context)
                    },
                    onOpenDndSettings = {
                        PermissionChecker.openDndSettings(context)
                    },
                )
            }

            item(key = "bento_grid_row_1") {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(PhoneLinkSpacing.md),
                ) {
                    BentoToggleTile(
                        title = "Screen",
                        subLabel = "Remote control",
                        badgeText = if (status.accessibilityEnabled) "On" else "Off",
                        isOn = status.accessibilityEnabled,
                        onClick = { PermissionChecker.openAccessibilitySettings(context) },
                        modifier = Modifier.weight(1f),
                    )

                    val (photoBadge, photoSub, photoOn) = when (status.photoPermissionState) {
                        PhotoPermissionState.GRANTED_ALL -> Triple("All", "Full library", true)
                        PhotoPermissionState.GRANTED_SELECTED -> Triple("Selected", "Tap to manage", true)
                        PhotoPermissionState.DENIED -> Triple("Grant", "Browse gallery", false)
                    }
                    BentoToggleTile(
                        title = "Photos",
                        subLabel = photoSub,
                        badgeText = photoBadge,
                        isOn = photoOn,
                        onClick = onRequestPhotoPermission,
                        modifier = Modifier.weight(1f),
                    )
                }
            }

            item(key = "bento_grid_row_2") {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(PhoneLinkSpacing.md),
                ) {
                    BentoToggleTile(
                        title = "SMS",
                        subLabel = smsTileState.subLabel,
                        badgeText = smsTileState.badgeText,
                        isOn = smsTileState.isOn,
                        onClick = {
                            when (smsTileState.action) {
                                SmsTileAction.REQUEST_SMS -> onRequestSmsPermission()
                                SmsTileAction.REQUEST_CONTACTS -> onRequestContactsPermission()
                                SmsTileAction.NONE -> Unit
                            }
                        },
                        modifier = Modifier.weight(1f),
                    )

                    BentoToggleTile(
                        title = "Calls",
                        subLabel = "Dial, log & dual-SIM",
                        badgeText = if (status.callsPermissionGranted) "On" else "Off",
                        isOn = status.callsPermissionGranted,
                        onClick = onRequestCallsPermission,
                        modifier = Modifier.weight(1f),
                    )
                }
            }

            if (transfers.isNotEmpty()) {
                item(key = "recent_transfers") {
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
            }

            item(key = "notification_filter_row") {
                Surface(
                    onClick = onOpenNotificationFilter,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(22.dp),
                    color = MaterialTheme.colorScheme.surface,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(2.dp),
                        ) {
                            Text(
                                text = "Notification Filter",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.SemiBold,
                                color = MaterialTheme.colorScheme.onSurface,
                            )
                            Text(
                                text = "Choose which apps mirror to desktop",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        Spacer(modifier = Modifier.width(8.dp))
                        ChevronRightGlyph(color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }

            item(key = "battery_card") {
                BackgroundBatteryCard(
                    batteryUnrestricted = status.batteryUnrestricted,
                    isXiaomiDevice = isXiaomiDevice,
                    autostartChecked = autostartChecked,
                    backgroundPopupChecked = backgroundPopupChecked,
                    onOpenBatterySettings = {
                        if (isXiaomiDevice) {
                            PermissionChecker.openMiuiBatterySettings(context)
                        } else {
                            PermissionChecker.openBatteryOptimizationSettings(context)
                        }
                    },
                    onAutostartCheckedChange = onAutostartCheckedChange,
                    onOpenAutostart = { PermissionChecker.openMiuiAutostart(context) },
                    onBackgroundPopupCheckedChange = onBackgroundPopupCheckedChange,
                    onOpenBackgroundPopup = { PermissionChecker.openMiuiOtherPermissions(context) },
                )
            }
        }

        // Thumb-first floating bottom action dock
        Surface(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .navigationBarsPadding()
                .padding(horizontal = PhoneLinkSpacing.lg, vertical = PhoneLinkSpacing.md)
                .fillMaxWidth(),
            shape = RoundedCornerShape(percent = 50),
            color = MaterialTheme.colorScheme.surface.copy(alpha = 0.96f),
            tonalElevation = 6.dp,
            shadowElevation = 8.dp,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(6.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Button(
                    onClick = { openDocumentsLauncher.launch(arrayOf("*/*")) },
                    enabled = isConnected,
                    shape = RoundedCornerShape(percent = 50),
                    modifier = Modifier
                        .weight(1f)
                        .height(48.dp),
                ) {
                    Text(
                        text = "Send Files",
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }

                FilledTonalButton(
                    onClick = {
                        context.startActivity(ClipboardSyncActivity.createIntent(context))
                    },
                    enabled = isConnected,
                    shape = RoundedCornerShape(percent = 50),
                    colors = ButtonDefaults.filledTonalButtonColors(
                        containerColor = MaterialTheme.colorScheme.secondaryContainer,
                        contentColor = MaterialTheme.colorScheme.onSecondaryContainer,
                    ),
                    modifier = Modifier
                        .weight(1f)
                        .height(48.dp),
                ) {
                    Text(
                        text = "Clipboard",
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
private fun HeroConnectionCard(
    connectionState: ConnectionState,
    pinnedDesktop: PinnedDesktop?,
    activeCount: Int,
    detailsExpanded: Boolean,
    onToggleDetails: () -> Unit,
    onReconnect: () -> Unit,
    onDisconnect: () -> Unit,
) {
    val statusColors = LocalPhoneLinkStatusColors.current
    val isConnected = connectionState is ConnectionState.Connected
    val isConnecting = connectionState is ConnectionState.Connecting
    val label = heroConnectionLabel(connectionState)
    val desktopName = when (connectionState) {
        is ConnectionState.Connected -> connectionState.hostName
        else -> pinnedDesktop?.hostName
    }

    val containerColor = if (isConnected) {
        MaterialTheme.colorScheme.primaryContainer
    } else {
        MaterialTheme.colorScheme.surface
    }
    val contentColor = if (isConnected) {
        MaterialTheme.colorScheme.onPrimaryContainer
    } else {
        MaterialTheme.colorScheme.onSurface
    }
    val secondaryTextColor = if (isConnected) {
        contentColor.copy(alpha = 0.85f)
    } else {
        MaterialTheme.colorScheme.onSurfaceVariant
    }
    val borderStroke = if (isConnected) {
        null
    } else {
        BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(28.dp),
        color = containerColor,
        contentColor = contentColor,
        border = borderStroke,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        when {
                            isConnected -> PulsingConnectedDot(
                                dotColor = Color(0xFF4ADE80),
                                ringColor = Color.White.copy(alpha = 0.92f),
                            )
                            isConnecting -> CircularProgressIndicator(
                                modifier = Modifier.size(14.dp),
                                strokeWidth = 2.dp,
                                color = MaterialTheme.colorScheme.primary,
                            )
                            connectionState is ConnectionState.Error -> Box(
                                modifier = Modifier
                                    .size(10.dp)
                                    .clip(CircleShape)
                                    .background(statusColors.danger),
                            )
                            else -> Box(
                                modifier = Modifier
                                    .size(10.dp)
                                    .clip(CircleShape)
                                    .background(MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.6f)),
                            )
                        }
                        Text(
                            text = label,
                            style = MaterialTheme.typography.headlineSmall,
                            fontWeight = FontWeight.Bold,
                            color = contentColor,
                        )
                    }

                    if (!desktopName.isNullOrBlank()) {
                        Text(
                            text = desktopName,
                            style = MaterialTheme.typography.bodyMedium,
                            color = secondaryTextColor,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }

                    if (isConnected) {
                        Text(
                            text = "$activeCount/6 active",
                            style = MaterialTheme.typography.labelMedium,
                            color = secondaryTextColor,
                        )
                    } else if (connectionState is ConnectionState.Error && connectionState.message.isNotBlank()) {
                        Text(
                            text = connectionState.message,
                            style = MaterialTheme.typography.bodySmall,
                            color = statusColors.danger,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }

                when {
                    isConnected -> OutlinedButton(
                        onClick = onDisconnect,
                        shape = RoundedCornerShape(percent = 50),
                        border = BorderStroke(1.dp, contentColor.copy(alpha = 0.45f)),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = contentColor),
                    ) {
                        Text("Disconnect")
                    }

                    !isConnecting -> Button(
                        onClick = onReconnect,
                        shape = RoundedCornerShape(percent = 50),
                    ) {
                        Text("Reconnect")
                    }
                }
            }

            if (pinnedDesktop != null) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(12.dp))
                        .clickable(onClick = onToggleDetails)
                        .padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Connection details",
                        style = MaterialTheme.typography.labelMedium,
                        color = secondaryTextColor,
                    )
                    ChevronVerticalGlyph(
                        expanded = detailsExpanded,
                        color = secondaryTextColor,
                    )
                }

                AnimatedVisibility(visible = detailsExpanded) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(14.dp))
                            .background(
                                if (isConnected) {
                                    Color.Black.copy(alpha = 0.14f)
                                } else {
                                    MaterialTheme.colorScheme.surfaceVariant
                                },
                            )
                            .padding(12.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Text(
                            text = "Host: ${pinnedDesktop.hostName}",
                            style = MaterialTheme.typography.bodySmall,
                            color = contentColor,
                        )
                        Text(
                            text = "${pinnedDesktop.host}:${pinnedDesktop.port}",
                            style = MaterialTheme.typography.bodySmall,
                            fontFamily = FontFamily.Monospace,
                            color = secondaryTextColor,
                        )
                        Text(
                            text = "Cert: ${pinnedDesktop.sha256Hex.take(16)}…",
                            style = MaterialTheme.typography.bodySmall,
                            fontFamily = FontFamily.Monospace,
                            color = secondaryTextColor,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun PulsingConnectedDot(
    dotColor: Color = Color(0xFF4ADE80),
    ringColor: Color = Color.White.copy(alpha = 0.92f),
) {
    val transition = rememberInfiniteTransition(label = "connectedPulse")
    val pulseScale by transition.animateFloat(
        initialValue = 1f,
        targetValue = 1.9f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1200, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "pulseScale",
    )
    val pulseAlpha by transition.animateFloat(
        initialValue = 0.65f,
        targetValue = 0f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1200, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "pulseAlpha",
    )

    Box(
        modifier = Modifier.size(18.dp),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            modifier = Modifier
                .size(10.dp)
                .scale(pulseScale)
                .alpha(pulseAlpha)
                .clip(CircleShape)
                .background(ringColor),
        )
        Canvas(modifier = Modifier.size(13.dp)) {
            val ringWidth = 1.5.dp.toPx()
            drawCircle(
                color = ringColor,
                radius = size.minDimension / 2f,
            )
            drawCircle(
                color = dotColor,
                radius = (size.minDimension / 2f) - ringWidth,
            )
        }
    }
}

@Composable
private fun NotificationsMediaCard(
    notificationAccess: Boolean,
    dndAccess: Boolean,
    onOpenNotificationListener: () -> Unit,
    onOpenDndSettings: () -> Unit,
) {
    val statusColors = LocalPhoneLinkStatusColors.current
    val cornerRadius by animateDpAsState(
        targetValue = if (notificationAccess) 20.dp else 24.dp,
        label = "notifCardCorner",
    )

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(cornerRadius),
        color = if (notificationAccess) {
            MaterialTheme.colorScheme.surface
        } else {
            MaterialTheme.colorScheme.surfaceVariant
        },
        border = if (notificationAccess) {
            BorderStroke(1.5.dp, MaterialTheme.colorScheme.primary)
        } else {
            BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
        },
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClick = onOpenNotificationListener)
                .padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(3.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = "Notifications & Media",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                    StatusPill(
                        text = if (notificationAccess) "On" else "Off",
                        isPositive = notificationAccess,
                    )
                }
                Text(
                    text = "Mirror alerts & Now Playing",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            Surface(
                onClick = onOpenDndSettings,
                shape = RoundedCornerShape(percent = 50),
                color = if (dndAccess) {
                    statusColors.connectedContainer
                } else {
                    MaterialTheme.colorScheme.surface
                },
                border = BorderStroke(
                    width = 1.dp,
                    color = if (dndAccess) {
                        statusColors.connected.copy(alpha = 0.6f)
                    } else {
                        MaterialTheme.colorScheme.outline
                    },
                ),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(7.dp)
                            .clip(CircleShape)
                            .background(
                                if (dndAccess) {
                                    statusColors.connected
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)
                                },
                            ),
                    )
                    Text(
                        text = "DND",
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                }
            }
        }
    }
}

@Composable
private fun BentoToggleTile(
    title: String,
    subLabel: String,
    badgeText: String,
    isOn: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val cornerRadius by animateDpAsState(
        targetValue = if (isOn) 20.dp else 26.dp,
        label = "bentoTileCorner",
    )

    Surface(
        onClick = onClick,
        modifier = modifier.height(112.dp),
        shape = RoundedCornerShape(cornerRadius),
        color = if (isOn) {
            MaterialTheme.colorScheme.surface
        } else {
            MaterialTheme.colorScheme.surfaceVariant
        },
        border = if (isOn) {
            BorderStroke(1.5.dp, MaterialTheme.colorScheme.primary)
        } else {
            BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
        },
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(14.dp),
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                StatusPill(text = badgeText, isPositive = isOn)
            }

            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurface,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = subLabel,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun StatusPill(
    text: String,
    isPositive: Boolean,
) {
    val statusColors = LocalPhoneLinkStatusColors.current
    Surface(
        shape = RoundedCornerShape(percent = 50),
        color = if (isPositive) {
            statusColors.connectedContainer
        } else {
            MaterialTheme.colorScheme.background.copy(alpha = 0.65f)
        },
        border = BorderStroke(
            width = 1.dp,
            color = if (isPositive) {
                statusColors.connected.copy(alpha = 0.45f)
            } else {
                MaterialTheme.colorScheme.outlineVariant
            },
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(6.dp)
                    .clip(CircleShape)
                    .background(
                        if (isPositive) {
                            statusColors.connected
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)
                        },
                    ),
            )
            Text(
                text = text,
                style = MaterialTheme.typography.labelSmall,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.onSurface,
            )
        }
    }
}

@Composable
private fun BackgroundBatteryCard(
    batteryUnrestricted: Boolean,
    isXiaomiDevice: Boolean,
    autostartChecked: Boolean,
    backgroundPopupChecked: Boolean,
    onOpenBatterySettings: () -> Unit,
    onAutostartCheckedChange: (Boolean) -> Unit,
    onOpenAutostart: () -> Unit,
    onBackgroundPopupCheckedChange: (Boolean) -> Unit,
    onOpenBackgroundPopup: () -> Unit,
) {
    val statusColors = LocalPhoneLinkStatusColors.current

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(22.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    Text(
                        text = "Background & Battery",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    Text(
                        text = "Keep encrypted Wi-Fi sync active in the background.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Surface(
                    shape = RoundedCornerShape(percent = 50),
                    color = if (batteryUnrestricted) {
                        statusColors.connectedContainer
                    } else {
                        statusColors.warningContainer
                    },
                ) {
                    Text(
                        text = if (batteryUnrestricted) "Unrestricted" else "Restricted",
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                    )
                }
            }

            OutlinedButton(
                onClick = onOpenBatterySettings,
                shape = RoundedCornerShape(percent = 50),
            ) {
                Text("Open Settings")
            }

            if (isXiaomiDevice) {
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                Text(
                    text = "Xiaomi / HyperOS Tips",
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurface,
                )

                TipCheckboxRow(
                    title = "Background Autostart",
                    subtitle = "Reconnect automatically after a reboot.",
                    checked = autostartChecked,
                    onCheckedChange = onAutostartCheckedChange,
                    onOpen = onOpenAutostart,
                )

                TipCheckboxRow(
                    title = "Background Pop-up Windows",
                    subtitle = "Allow pop-ups for screen mirroring and replies.",
                    checked = backgroundPopupChecked,
                    onCheckedChange = onBackgroundPopupCheckedChange,
                    onOpen = onOpenBackgroundPopup,
                )
            }
        }
    }
}

@Composable
private fun TipCheckboxRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    onOpen: () -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(
            checked = checked,
            onCheckedChange = onCheckedChange,
        )
        Column(
            modifier = Modifier
                .weight(1f)
                .padding(horizontal = 4.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Medium,
                color = MaterialTheme.colorScheme.onSurface,
            )
            Text(
                text = subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        TextButton(onClick = onOpen) {
            Text("Open")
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
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(22.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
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
                    color = MaterialTheme.colorScheme.onSurface,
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
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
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
                color = MaterialTheme.colorScheme.onSurface,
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
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            } else {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                Text(
                    text = if (record.state == TransferRecord.STATE_PENDING) "Waiting…" else "Transferring…",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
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

@Composable
private fun MoreVertGlyph(color: Color) {
    Canvas(modifier = Modifier.size(20.dp)) {
        val r = 2.dp.toPx()
        val cx = size.width / 2f
        drawCircle(color = color, radius = r, center = Offset(cx, size.height * 0.22f))
        drawCircle(color = color, radius = r, center = Offset(cx, size.height * 0.50f))
        drawCircle(color = color, radius = r, center = Offset(cx, size.height * 0.78f))
    }
}

@Composable
private fun CloseGlyph(color: Color) {
    Canvas(modifier = Modifier.size(16.dp)) {
        val stroke = 1.8.dp.toPx()
        val pad = 3.dp.toPx()
        drawLine(
            color = color,
            start = Offset(pad, pad),
            end = Offset(size.width - pad, size.height - pad),
            strokeWidth = stroke,
            cap = StrokeCap.Round,
        )
        drawLine(
            color = color,
            start = Offset(size.width - pad, pad),
            end = Offset(pad, size.height - pad),
            strokeWidth = stroke,
            cap = StrokeCap.Round,
        )
    }
}

@Composable
private fun ChevronRightGlyph(color: Color) {
    Canvas(modifier = Modifier.size(16.dp)) {
        val stroke = 1.8.dp.toPx()
        val path = Path().apply {
            moveTo(size.width * 0.35f, size.height * 0.2f)
            lineTo(size.width * 0.68f, size.height * 0.5f)
            lineTo(size.width * 0.35f, size.height * 0.8f)
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

@Composable
private fun ChevronVerticalGlyph(expanded: Boolean, color: Color) {
    Canvas(modifier = Modifier.size(16.dp)) {
        val stroke = 1.8.dp.toPx()
        val path = Path().apply {
            if (expanded) {
                moveTo(size.width * 0.2f, size.height * 0.65f)
                lineTo(size.width * 0.5f, size.height * 0.35f)
                lineTo(size.width * 0.8f, size.height * 0.65f)
            } else {
                moveTo(size.width * 0.2f, size.height * 0.35f)
                lineTo(size.width * 0.5f, size.height * 0.65f)
                lineTo(size.width * 0.8f, size.height * 0.35f)
            }
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}
