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
import java.util.Locale

enum class OnboardingStep {
    POST_NOTIFICATIONS,
    NOTIFICATION_ACCESS,
    DND_ACCESS,
    ACCESSIBILITY_SERVICE,
    BATTERY_UNRESTRICTED,
    PAIR_DESKTOP,
}

enum class PhotoPermissionState {
    GRANTED_ALL,
    GRANTED_SELECTED,
    DENIED,
}

data class OnboardingStatus(
    val postNotifications: Boolean,
    val dndAccess: Boolean,
    val batteryUnrestricted: Boolean,
    val paired: Boolean,
    val notificationAccess: Boolean = false,
    val accessibilityEnabled: Boolean = false,
    val photoPermissionState: PhotoPermissionState = PhotoPermissionState.DENIED,
    val smsPermissionGranted: Boolean = false,
    val contactsPermissionGranted: Boolean = false,
    val callsPermissionGranted: Boolean = false,
    val phoneStatePermissionGranted: Boolean = false,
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

    private val XIAOMI_BRANDS = setOf("xiaomi", "redmi", "poco")

    fun isXiaomiManufacturer(manufacturer: String?, brand: String?): Boolean {
        val m = manufacturer?.trim()?.lowercase(Locale.ROOT)
        val b = brand?.trim()?.lowercase(Locale.ROOT)
        return (m != null && m in XIAOMI_BRANDS) || (b != null && b in XIAOMI_BRANDS)
    }

    fun isXiaomiDevice(): Boolean = isXiaomiManufacturer(Build.MANUFACTURER, Build.BRAND)

    fun hasAnyRestrictedPermission(status: OnboardingStatus): Boolean =
        status.notificationAccess ||
            status.accessibilityEnabled ||
            status.smsPermissionGranted ||
            status.callsPermissionGranted

    fun activeFeatureCount(status: OnboardingStatus): Int {
        var count = 0
        if (status.notificationAccess) count++
        if (status.dndAccess) count++
        if (status.accessibilityEnabled) count++
        if (status.photoPermissionState != PhotoPermissionState.DENIED) count++
        if (status.smsPermissionGranted) count++
        if (status.callsPermissionGranted) count++
        return count
    }

    fun shouldShowRestrictedBanner(
        status: OnboardingStatus,
        dismissed: Boolean,
    ): Boolean = !dismissed && !hasAnyRestrictedPermission(status)

    fun shouldShowPostNotificationsBanner(status: OnboardingStatus): Boolean =
        !status.postNotifications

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
        val photoPermissionState = checkPhotoPermission(context)
        val smsPermissionGranted = checkSmsPermission(context)
        val contactsPermissionGranted = checkContactsPermission(context)
        val phoneStatePermissionGranted = checkPhoneStatePermission(context)
        val callsPermissionGranted = checkCallsPermission(context)

        return OnboardingStatus(
            postNotifications = postNotifications,
            dndAccess = dndAccess,
            batteryUnrestricted = batteryUnrestricted,
            paired = identityStore.isPaired(),
            notificationAccess = notificationAccess,
            accessibilityEnabled = accessibilityEnabled,
            photoPermissionState = photoPermissionState,
            smsPermissionGranted = smsPermissionGranted,
            contactsPermissionGranted = contactsPermissionGranted,
            callsPermissionGranted = callsPermissionGranted,
            phoneStatePermissionGranted = phoneStatePermissionGranted,
        )
    }

    fun resolvePhotoPermissionState(
        sdkInt: Int,
        hasReadMediaImages: Boolean,
        hasVisualUserSelected: Boolean,
        hasReadExternalStorage: Boolean,
    ): PhotoPermissionState = when {
        sdkInt >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE -> when {
            hasReadMediaImages -> PhotoPermissionState.GRANTED_ALL
            hasVisualUserSelected -> PhotoPermissionState.GRANTED_SELECTED
            else -> PhotoPermissionState.DENIED
        }

        sdkInt >= Build.VERSION_CODES.TIRAMISU -> {
            if (hasReadMediaImages) PhotoPermissionState.GRANTED_ALL else PhotoPermissionState.DENIED
        }

        else -> {
            if (hasReadExternalStorage) PhotoPermissionState.GRANTED_ALL else PhotoPermissionState.DENIED
        }
    }

    fun checkPhotoPermission(context: Context): PhotoPermissionState {
        val sdkInt = Build.VERSION.SDK_INT
        val hasReadMediaImages = sdkInt >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.READ_MEDIA_IMAGES,
            ) == PackageManager.PERMISSION_GRANTED
        val hasVisualUserSelected = sdkInt >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE &&
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED,
            ) == PackageManager.PERMISSION_GRANTED
        val hasReadExternalStorage = sdkInt < Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.READ_EXTERNAL_STORAGE,
            ) == PackageManager.PERMISSION_GRANTED
        return resolvePhotoPermissionState(
            sdkInt = sdkInt,
            hasReadMediaImages = hasReadMediaImages,
            hasVisualUserSelected = hasVisualUserSelected,
            hasReadExternalStorage = hasReadExternalStorage,
        )
    }

    fun shouldNotifyPhotoPermissionChange(
        previous: PhotoPermissionState,
        current: PhotoPermissionState,
    ): Boolean = previous != current

    fun checkSmsPermission(context: Context): Boolean {
        val readGranted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.READ_SMS,
        ) == PackageManager.PERMISSION_GRANTED
        val receiveGranted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.RECEIVE_SMS,
        ) == PackageManager.PERMISSION_GRANTED
        val sendGranted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.SEND_SMS,
        ) == PackageManager.PERMISSION_GRANTED
        return readGranted && receiveGranted && sendGranted
    }

    fun checkContactsPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.READ_CONTACTS,
        ) == PackageManager.PERMISSION_GRANTED

    fun shouldNotifySmsPermissionChange(
        previous: Boolean,
        current: Boolean,
    ): Boolean = previous != current

    fun checkPhoneStatePermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.READ_PHONE_STATE,
        ) == PackageManager.PERMISSION_GRANTED

    fun checkCallLogPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.READ_CALL_LOG,
        ) == PackageManager.PERMISSION_GRANTED

    fun checkCallsPermission(context: Context): Boolean {
        val phoneStateGranted = checkPhoneStatePermission(context)
        val callLogGranted = checkCallLogPermission(context)
        val callPhoneGranted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.CALL_PHONE,
        ) == PackageManager.PERMISSION_GRANTED
        val answerCallsGranted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.ANSWER_PHONE_CALLS,
        ) == PackageManager.PERMISSION_GRANTED
        return phoneStateGranted && callLogGranted && callPhoneGranted && answerCallsGranted
    }

    fun shouldNotifyCallsPermissionChange(
        previous: Boolean,
        current: Boolean,
    ): Boolean = previous != current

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
