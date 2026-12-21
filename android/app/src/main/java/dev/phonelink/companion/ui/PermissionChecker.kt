package dev.phonelink.companion.ui

import android.Manifest
import android.app.Activity
import android.app.NotificationManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import dev.phonelink.companion.input.AccessibilityInputBridge
import dev.phonelink.companion.input.PhoneLinkAccessibilityService
import dev.phonelink.companion.security.IdentityStore

enum class OnboardingStep {
    POST_NOTIFICATIONS,
    NOTIFICATION_ACCESS,
    DND_ACCESS,
    ACCESSIBILITY_SERVICE,
    BATTERY_UNRESTRICTED,
    PAIR_DESKTOP,
}

data class OnboardingStatus(
    val postNotifications: Boolean,
    val dndAccess: Boolean,
    val batteryUnrestricted: Boolean,
    val paired: Boolean,
    val notificationAccess: Boolean = false,
    val accessibilityEnabled: Boolean = false,
) {
    /**
     * Phase 1 pairing only requires POST_NOTIFICATIONS so that the connectedDevice
     * foreground service can display its ongoing notification without being blocked
     * by Plan 2/3 services or unqueryable HyperOS settings.
     */
    fun isReadyForPhase1Pairing(): Boolean = postNotifications

    fun missingSteps(): List<OnboardingStep> = buildList {
        if (!postNotifications) add(OnboardingStep.POST_NOTIFICATIONS)
        if (!notificationAccess) add(OnboardingStep.NOTIFICATION_ACCESS)
        if (!dndAccess) add(OnboardingStep.DND_ACCESS)
        if (!accessibilityEnabled) add(OnboardingStep.ACCESSIBILITY_SERVICE)
        if (!batteryUnrestricted) add(OnboardingStep.BATTERY_UNRESTRICTED)
        if (!paired) add(OnboardingStep.PAIR_DESKTOP)
    }
}

object PermissionChecker {

    fun check(
        context: Context,
        identityStore: IdentityStore = IdentityStore(context),
    ): OnboardingStatus {
        val postNotifications = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
        } else {
            NotificationManagerCompat.from(context).areNotificationsEnabled()
        }

        val notificationManager =
            context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
        val dndAccess = notificationManager?.isNotificationPolicyAccessGranted == true

        val powerManager = context.getSystemService(Context.POWER_SERVICE) as? PowerManager
        val batteryUnrestricted =
            powerManager?.isIgnoringBatteryOptimizations(context.packageName) == true

        val notificationAccess =
            NotificationManagerCompat.getEnabledListenerPackages(context).contains(context.packageName)

        val accessibilityEnabled = isAccessibilityServiceEnabled(context)

        return OnboardingStatus(
            postNotifications = postNotifications,
            dndAccess = dndAccess,
            batteryUnrestricted = batteryUnrestricted,
            paired = identityStore.isPaired(),
            notificationAccess = notificationAccess,
            accessibilityEnabled = accessibilityEnabled,
        )
    }

    fun isAccessibilityServiceEnabled(context: Context): Boolean {
        if (AccessibilityInputBridge.isEnabled.value) return true
        val expectedComponent = ComponentName(context, PhoneLinkAccessibilityService::class.java)
        val expectedFull = expectedComponent.flattenToString()
        val expectedShort = expectedComponent.flattenToShortString()
        val enabledRaw = runCatching {
            Settings.Secure.getString(
                context.contentResolver,
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
            )
        }.getOrNull() ?: return false
        return enabledRaw.split(':').any { entry ->
            val trimmed = entry.trim()
            if (trimmed.isEmpty()) {
                false
            } else {
                trimmed.equals(expectedFull, ignoreCase = true) ||
                    trimmed.equals(expectedShort, ignoreCase = true) ||
                    ComponentName.unflattenFromString(trimmed) == expectedComponent
            }
        }
    }

    fun openAppInfo(context: Context) {
        val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
            data = Uri.fromParts("package", context.packageName, null)
        }
        startActivitySafely(context, intent)
    }

    fun openNotificationSettings(context: Context) {
        val intent = Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
            putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
        }
        if (!startActivitySafely(context, intent)) {
            openAppInfo(context)
        }
    }

    fun openNotificationListenerSettings(context: Context) {
        val intent = Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
        if (!startActivitySafely(context, intent)) {
            openAppInfo(context)
        }
    }

    fun openDndSettings(context: Context) {
        val intent = Intent(Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS)
        if (!startActivitySafely(context, intent)) {
            openAppInfo(context)
        }
    }

    fun openAccessibilitySettings(context: Context) {
        val intent = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
        if (!startActivitySafely(context, intent)) {
            openAppInfo(context)
        }
    }

    fun openBatteryOptimizationSettings(context: Context) {
        val directRequest = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
            data = Uri.parse("package:${context.packageName}")
        }
        if (startActivitySafely(context, directRequest)) return

        val listSettings = Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
        if (!startActivitySafely(context, listSettings)) {
            openAppInfo(context)
        }
    }

    fun openMiuiBatterySettings(context: Context) {
        val miuiBattery = Intent().apply {
            component = ComponentName(
                "com.miui.powerkeeper",
                "com.miui.powerkeeper.ui.HiddenAppsConfigActivity",
            )
            putExtra("package_name", context.packageName)
            putExtra("package_label", "PhoneLink")
        }
        if (startActivitySafely(context, miuiBattery)) return
        openBatteryOptimizationSettings(context)
    }

    fun openMiuiAutostart(context: Context) {
        val candidates = listOf(
            Intent().apply {
                component = ComponentName(
                    "com.miui.securitycenter",
                    "com.miui.permcenter.autostart.AutoStartManagementActivity",
                )
            },
            Intent("miui.intent.action.OP_AUTO_START").apply {
                addCategory(Intent.CATEGORY_DEFAULT)
            },
        )
        for (intent in candidates) {
            if (startActivitySafely(context, intent)) return
        }
        openAppInfo(context)
    }

    fun openMiuiOtherPermissions(context: Context) {
        val candidates = listOf(
            Intent("miui.intent.action.APP_PERM_EDITOR").apply {
                setClassName(
                    "com.miui.securitycenter",
                    "com.miui.permcenter.permissions.PermissionsEditorActivity",
                )
                putExtra("extra_pkgname", context.packageName)
            },
            Intent("miui.intent.action.APP_PERM_EDITOR").apply {
                putExtra("extra_pkgname", context.packageName)
            },
        )
        for (intent in candidates) {
            if (startActivitySafely(context, intent)) return
        }
        openAppInfo(context)
    }

    fun openRestrictedSettingsGuide(context: Context) {
        openAppInfo(context)
    }

    private fun startActivitySafely(context: Context, intent: Intent): Boolean = try {
        if (context !is Activity) {
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(intent)
        true
    } catch (_: Exception) {
        false
    }
}
