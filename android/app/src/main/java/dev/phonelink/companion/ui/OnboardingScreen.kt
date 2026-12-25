package dev.phonelink.companion.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver

@Composable
fun OnboardingScreen(
    status: OnboardingStatus,
    onRefreshStatus: () -> Unit,
    onRequestPostNotifications: () -> Unit,
    onContinueToPairing: () -> Unit,
    onRequestPhotoPermission: () -> Unit = {},
    onRequestSmsPermission: () -> Unit = {},
    onRequestContactsPermission: () -> Unit = {},
    onRequestCallsPermission: () -> Unit = {},
    onBackToDashboard: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    @Suppress("DEPRECATION")
    val lifecycleOwner = LocalLifecycleOwner.current

    var restrictedSettingsDone by rememberSaveable { mutableStateOf(false) }
    var autostartDone by rememberSaveable { mutableStateOf(false) }
    var backgroundPopupDone by rememberSaveable { mutableStateOf(false) }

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

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(
            text = "PhoneLink Setup",
            style = MaterialTheme.typography.headlineMedium,
            fontWeight = FontWeight.SemiBold,
        )
        Text(
            text = "Configure Android & HyperOS 3 permissions for reliable encrypted Wi-Fi sync. Only Notifications is required to start Phase 1 pairing.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        SectionHeader("Live Permission Status")

        PermissionStatusCard(
            title = "Notifications (POST_NOTIFICATIONS)",
            description = "Required for the connectedDevice foreground service notification.",
            badgeText = if (status.postNotifications) "Granted" else "Required",
            isPositive = status.postNotifications,
            actionLabel = if (status.postNotifications) null else "Grant",
            onAction = onRequestPostNotifications,
        )

        PermissionStatusCard(
            title = "Notification Access",
            description = "Powers real-time notifications on GNOME and Now Playing media controls. If disabled on a sideloaded APK, complete 'Allow Restricted Settings' in App Info first.",
            badgeText = if (status.notificationAccess) "Granted" else "Not granted",
            isPositive = status.notificationAccess,
            actionLabel = if (status.notificationAccess) null else "Open Settings",
            onAction = { PermissionChecker.openNotificationListenerSettings(context) },
        )

        PermissionStatusCard(
            title = "Do Not Disturb Access",
            description = "Recommended for toggling phone DND from your Fedora desktop.",
            badgeText = if (status.dndAccess) "Granted" else "Not granted",
            isPositive = status.dndAccess,
            actionLabel = if (status.dndAccess) null else "Open Settings",
            onAction = { PermissionChecker.openDndSettings(context) },
        )

        PermissionStatusCard(
            title = "Accessibility Service",
            description = "Enables remote touch, swipe, scroll, navigation, and text input during screen mirroring. If disabled on a sideloaded APK, complete 'Allow Restricted Settings' in App Info first.",
            badgeText = if (status.accessibilityEnabled) "Enabled" else "Not enabled",
            isPositive = status.accessibilityEnabled,
            actionLabel = if (status.accessibilityEnabled) null else "Open Settings",
            onAction = { PermissionChecker.openAccessibilitySettings(context) },
        )

        val (photoBadge, photoPositive, photoAction) = when (status.photoPermissionState) {
            PhotoPermissionState.GRANTED_ALL -> Triple("All Photos", true, null)
            PhotoPermissionState.GRANTED_SELECTED -> Triple("Selected Photos", true, "Manage")
            PhotoPermissionState.DENIED -> Triple("Not granted", false, "Grant")
        }
        PermissionStatusCard(
            title = "Photos Access",
            description = "Allows your Fedora desktop to browse recent photos, view thumbnails, and download full-resolution images.",
            badgeText = photoBadge,
            isPositive = photoPositive,
            actionLabel = photoAction,
            onAction = onRequestPhotoPermission,
        )

        PermissionStatusCard(
            title = "SMS Access",
            description = "Allows reading SMS threads, receiving live SMS alerts, and sending texts from your Fedora desktop. On HyperOS 3 / sideloaded APKs, complete Allow restricted settings & Enable Send SMS in Other Permissions.",
            badgeText = if (status.smsPermissionGranted) "Granted" else "Not granted",
            isPositive = status.smsPermissionGranted,
            actionLabel = if (status.smsPermissionGranted) null else "Grant",
            onAction = onRequestSmsPermission,
        )

        PermissionStatusCard(
            title = "Contacts Access",
            description = "Resolves sender names and lets you search contacts when starting a new SMS conversation on your Fedora desktop.",
            badgeText = if (status.contactsPermissionGranted) "Granted" else "Not granted",
            isPositive = status.contactsPermissionGranted,
            actionLabel = if (status.contactsPermissionGranted) null else "Grant",
            onAction = onRequestContactsPermission,
        )

        PermissionStatusCard(
            title = "Phone & Call Log Access",
            description = "Enables live call alerts, call log browsing, and call control from your Fedora desktop. Granting Phone access also enables dual-SIM SMS selection. On HyperOS 3 / sideloaded APKs, complete 'Allow Restricted Settings' in App Info first.",
            badgeText = if (status.callsPermissionGranted) "Granted" else "Not granted",
            isPositive = status.callsPermissionGranted,
            actionLabel = if (status.callsPermissionGranted) null else "Grant",
            onAction = onRequestCallsPermission,
        )

        PermissionStatusCard(
            title = "Battery Saver: \"No restrictions\"",
            description = "Prevents HyperOS from killing the background Wi-Fi sync service.",
            badgeText = if (status.batteryUnrestricted) "Unrestricted" else "Restricted",
            isPositive = status.batteryUnrestricted,
            actionLabel = if (status.batteryUnrestricted) null else "Open Settings",
            onAction = { PermissionChecker.openMiuiBatterySettings(context) },
        )

        PermissionStatusCard(
            title = "Desktop Pairing",
            description = "Pair with your Fedora workstation via QR code or 6-digit manual code.",
            badgeText = if (status.paired) "Paired" else "Not paired",
            isPositive = status.paired,
            actionLabel = null,
            onAction = {},
        )

        HorizontalDivider(modifier = Modifier.padding(vertical = 4.dp))
        SectionHeader("HyperOS 3 / MIUI Manual Steps")
        Text(
            text = "These Xiaomi settings cannot be queried reliably by Android apps. Open each screen and check it off once enabled.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        ManualChecklistCard(
            title = "Allow Restricted Settings",
            description = "In App Info, tap ⋮ (top right) → Allow restricted settings (needed for sideloaded APKs).",
            checked = restrictedSettingsDone,
            onCheckedChange = { restrictedSettingsDone = it },
            actionLabel = "App Info",
            onAction = { PermissionChecker.openRestrictedSettingsGuide(context) },
        )

        ManualChecklistCard(
            title = "Background Autostart",
            description = "Enable Autostart so PhoneLink reconnects automatically after a phone reboot.",
            checked = autostartDone,
            onCheckedChange = { autostartDone = it },
            actionLabel = "Autostart",
            onAction = { PermissionChecker.openMiuiAutostart(context) },
        )

        ManualChecklistCard(
            title = "Display Pop-up Windows in Background",
            description = "In Other Permissions, allow background pop-up windows for screen mirroring & replies.",
            checked = backgroundPopupDone,
            onCheckedChange = { backgroundPopupDone = it },
            actionLabel = "Other Perms",
            onAction = { PermissionChecker.openMiuiOtherPermissions(context) },
        )

        Spacer(modifier = Modifier.height(8.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            OutlinedButton(
                onClick = onRefreshStatus,
                modifier = Modifier.weight(1f),
            ) {
                Text("Refresh Status")
            }

            if (status.paired && onBackToDashboard != null) {
                Button(
                    onClick = onBackToDashboard,
                    modifier = Modifier.weight(1f),
                ) {
                    Text("Back to Status")
                }
            } else {
                Button(
                    onClick = onContinueToPairing,
                    enabled = status.isReadyForPhase1Pairing(),
                    modifier = Modifier.weight(1f),
                ) {
                    Text("Continue to Pairing")
                }
            }
        }
    }
}

@Composable
private fun SectionHeader(title: String) {
    Text(
        text = title,
        style = MaterialTheme.typography.titleMedium,
        fontWeight = FontWeight.SemiBold,
    )
}

@Composable
private fun StatusBadge(
    text: String,
    isPositive: Boolean,
    isNeutral: Boolean = false,
) {
    val containerColor = when {
        isNeutral -> MaterialTheme.colorScheme.secondaryContainer
        isPositive -> MaterialTheme.colorScheme.primaryContainer
        else -> MaterialTheme.colorScheme.errorContainer
    }
    val contentColor = when {
        isNeutral -> MaterialTheme.colorScheme.onSecondaryContainer
        isPositive -> MaterialTheme.colorScheme.onPrimaryContainer
        else -> MaterialTheme.colorScheme.onErrorContainer
    }
    Surface(
        color = containerColor,
        contentColor = contentColor,
        shape = MaterialTheme.shapes.small,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
        )
    }
}

@Composable
private fun PermissionStatusCard(
    title: String,
    description: String,
    badgeText: String,
    isPositive: Boolean,
    actionLabel: String?,
    onAction: () -> Unit,
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Column(
            modifier = Modifier.padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.Medium,
                    modifier = Modifier.weight(1f),
                )
                Spacer(modifier = Modifier.width(8.dp))
                StatusBadge(text = badgeText, isPositive = isPositive)
            }
            Text(
                text = description,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (actionLabel != null) {
                OutlinedButton(onClick = onAction) {
                    Text(actionLabel)
                }
            }
        }
    }
}

@Composable
private fun ManualChecklistCard(
    title: String,
    description: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    actionLabel: String,
    onAction: () -> Unit,
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Checkbox(checked = checked, onCheckedChange = onCheckedChange)
            Spacer(modifier = Modifier.width(8.dp))
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.Medium,
                )
                Text(
                    text = description,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Spacer(modifier = Modifier.width(8.dp))
            OutlinedButton(onClick = onAction) {
                Text(actionLabel)
            }
        }
    }
}
