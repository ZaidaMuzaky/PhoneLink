package dev.phonelink.companion.notifications

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Build
import dev.phonelink.companion.protocol.AppFilterEntryPayload
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.NotificationAppsPayload
import dev.phonelink.companion.protocol.Plan2Limits
import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.Locale

private const val ICON_SIZE_PX = 32

fun buildBoundedNotificationAppsPayload(
    defaultAllow: Boolean,
    rawEntries: List<AppFilterEntryPayload>,
    maxFrameBytes: Int = Plan2Limits.MAX_APPS_FRAME_BYTES,
): NotificationAppsPayload {
    val sanitizedIcons = rawEntries.map { entry ->
        val rawIcon = entry.iconPngB64
        if (rawIcon.isEmpty()) {
            ""
        } else {
            val decoded = try {
                Base64.getDecoder().decode(rawIcon)
            } catch (_: IllegalArgumentException) {
                null
            }
            if (decoded == null || decoded.isEmpty() || decoded.size > Plan2Limits.MAX_ICON_RAW_BYTES) {
                ""
            } else {
                rawIcon
            }
        }
    }

    val iconless = rawEntries.map { it.copy(iconPngB64 = "") }
    val baselineBytes = FrameCodec.encode(
        NotificationAppsPayload(defaultAllow = defaultAllow, apps = iconless).toEnvelope(),
    ).size

    var usedBytes = baselineBytes
    val bounded = rawEntries.mapIndexed { index, entry ->
        val icon = sanitizedIcons[index]
        if (icon.isEmpty()) {
            entry.copy(iconPngB64 = "")
        } else {
            val iconBytes = icon.toByteArray(Charsets.UTF_8).size
            if (usedBytes + iconBytes <= maxFrameBytes) {
                usedBytes += iconBytes
                entry.copy(iconPngB64 = icon)
            } else {
                entry.copy(iconPngB64 = "")
            }
        }
    }.toMutableList()

    var payload = NotificationAppsPayload(defaultAllow = defaultAllow, apps = bounded)
    var encodedSize = FrameCodec.encode(payload.toEnvelope()).size
    if (encodedSize > maxFrameBytes) {
        for (i in bounded.lastIndex downTo 0) {
            if (bounded[i].iconPngB64.isNotEmpty()) {
                bounded[i] = bounded[i].copy(iconPngB64 = "")
                payload = NotificationAppsPayload(defaultAllow = defaultAllow, apps = bounded)
                encodedSize = FrameCodec.encode(payload.toEnvelope()).size
                if (encodedSize <= maxFrameBytes) {
                    break
                }
            }
        }
    }

    return NotificationAppsPayload(defaultAllow = defaultAllow, apps = bounded.toList())
}

class AppCatalogProvider(private val context: Context) {

    private val appContext = context.applicationContext ?: context
    private val packageManager: PackageManager = appContext.packageManager
    private val ownPackage: String = appContext.packageName ?: SELF_PACKAGE

    fun resolveAppName(packageName: String): String {
        if (packageName.isBlank()) {
            return packageName
        }
        return runCatching {
            val appInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                packageManager.getApplicationInfo(
                    packageName,
                    PackageManager.ApplicationInfoFlags.of(0L),
                )
            } else {
                @Suppress("DEPRECATION")
                packageManager.getApplicationInfo(packageName, 0)
            }
            packageManager.getApplicationLabel(appInfo).toString().trim().ifEmpty { packageName }
        }.getOrDefault(packageName)
    }

    fun encodeAppIconBase64(packageName: String): String {
        if (packageName.isBlank() || packageName == ownPackage || packageName == SELF_PACKAGE) {
            return ""
        }
        return runCatching {
            val drawable = packageManager.getApplicationIcon(packageName)
            val bitmap = Bitmap.createBitmap(ICON_SIZE_PX, ICON_SIZE_PX, Bitmap.Config.ARGB_8888)
            try {
                val canvas = Canvas(bitmap)
                drawable.setBounds(0, 0, ICON_SIZE_PX, ICON_SIZE_PX)
                drawable.draw(canvas)
                val out = ByteArrayOutputStream()
                if (!bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)) {
                    return@runCatching ""
                }
                val bytes = out.toByteArray()
                if (bytes.isEmpty() || bytes.size > Plan2Limits.MAX_ICON_RAW_BYTES) {
                    ""
                } else {
                    Base64.getEncoder().encodeToString(bytes)
                }
            } finally {
                bitmap.recycle()
            }
        }.getOrDefault("")
    }

    fun buildAppsPayload(
        policy: NotificationFilterPolicy,
        extraPackages: Set<String> = emptySet(),
    ): NotificationAppsPayload {
        val packages = linkedSetOf<String>()
        val launcherIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val resolveInfos = runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                packageManager.queryIntentActivities(
                    launcherIntent,
                    PackageManager.ResolveInfoFlags.of(0L),
                )
            } else {
                @Suppress("DEPRECATION")
                packageManager.queryIntentActivities(launcherIntent, 0)
            }
        }.getOrDefault(emptyList())

        for (info in resolveInfos) {
            val pkg = info.activityInfo?.packageName
            if (!pkg.isNullOrBlank() && pkg != ownPackage && pkg != policy.selfPackage) {
                packages.add(pkg)
            }
        }
        for (pkg in extraPackages) {
            if (pkg.isNotBlank() && pkg != ownPackage && pkg != policy.selfPackage) {
                packages.add(pkg)
            }
        }

        val entries = packages.map { pkg ->
            AppFilterEntryPayload(
                packageName = pkg,
                appName = resolveAppName(pkg),
                allowed = policy.isAllowed(pkg),
                iconPngB64 = encodeAppIconBase64(pkg),
            )
        }.sortedWith(
            compareBy<AppFilterEntryPayload>(
                { it.appName.lowercase(Locale.ROOT) },
                { it.packageName },
            ),
        )

        return buildBoundedNotificationAppsPayload(
            defaultAllow = policy.defaultAllow,
            rawEntries = entries,
        )
    }
}
