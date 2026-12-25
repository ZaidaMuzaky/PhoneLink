package dev.phonelink.companion.ui.theme

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat

@Immutable
data class PhoneLinkStatusColors(
    val connected: Color,
    val connectedContainer: Color,
    val warning: Color,
    val warningContainer: Color,
    val danger: Color,
    val dangerContainer: Color,
)

private val DarkStatusColors = PhoneLinkStatusColors(
    connected = Color(0xFF34D399),
    connectedContainer = Color(0xFF0F352A),
    warning = Color(0xFFFBBF24),
    warningContainer = Color(0xFF3B2A0C),
    danger = Color(0xFFF87171),
    dangerContainer = Color(0xFF441B22),
)

private val LightStatusColors = PhoneLinkStatusColors(
    connected = Color(0xFF059669),
    connectedContainer = Color(0xFFD1FAE5),
    warning = Color(0xFFB45309),
    warningContainer = Color(0xFFFEF3C7),
    danger = Color(0xFFDC2626),
    dangerContainer = Color(0xFFFEE2E2),
)

val LocalPhoneLinkStatusColors = staticCompositionLocalOf<PhoneLinkStatusColors> {
    DarkStatusColors
}

private val DarkColorScheme = darkColorScheme(
    primary = Color(0xFF38BDF8),
    onPrimary = Color(0xFF06253A),
    primaryContainer = Color(0xFF0B4A6E),
    onPrimaryContainer = Color(0xFFE0F2FE),
    secondary = Color(0xFF7DD3FC),
    onSecondary = Color(0xFF082F49),
    secondaryContainer = Color(0xFF173248),
    onSecondaryContainer = Color(0xFFBAE6FD),
    background = Color(0xFF0C1219),
    onBackground = Color(0xFFE6F0F8),
    surface = Color(0xFF16202B),
    onSurface = Color(0xFFE6F0F8),
    surfaceVariant = Color(0xFF1F2D3C),
    onSurfaceVariant = Color(0xFFA8BCCE),
    error = Color(0xFFF87171),
    onError = Color(0xFF3F0D12),
    errorContainer = Color(0xFF4C1D24),
    onErrorContainer = Color(0xFFFEE2E2),
    outline = Color(0xFF2C3F52),
    outlineVariant = Color(0xFF223242),
)

private val LightColorScheme = lightColorScheme(
    primary = Color(0xFF0369A1),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFF0284C7),
    onPrimaryContainer = Color(0xFFFFFFFF),
    secondary = Color(0xFF0284C7),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFE0F2FE),
    onSecondaryContainer = Color(0xFF0C4A6E),
    background = Color(0xFFF1F7FC),
    onBackground = Color(0xFF0F1D2B),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF0F1D2B),
    surfaceVariant = Color(0xFFE2F0FB),
    onSurfaceVariant = Color(0xFF476078),
    error = Color(0xFFDC2626),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFEE2E2),
    onErrorContainer = Color(0xFF7F1D1D),
    outline = Color(0xFFC5D9EB),
    outlineVariant = Color(0xFFD8E6F3),
)

val BentoShapes = Shapes(
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(22.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

object PhoneLinkSpacing {
    val xs = 4.dp
    val sm = 8.dp
    val md = 12.dp
    val lg = 16.dp
    val xl = 24.dp
    val xxl = 32.dp
}

internal fun useLightSystemBars(darkTheme: Boolean): Boolean = !darkTheme

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

@Composable
fun PhoneLinkTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    val colorScheme = if (darkTheme) DarkColorScheme else LightColorScheme
    val statusColors = if (darkTheme) DarkStatusColors else LightStatusColors
    val view = LocalView.current

    if (!view.isInEditMode) {
        SideEffect {
            val window = view.context.findActivity()?.window ?: return@SideEffect
            val lightBars = useLightSystemBars(darkTheme)
            WindowCompat.getInsetsController(window, view).apply {
                isAppearanceLightStatusBars = lightBars
                isAppearanceLightNavigationBars = lightBars
            }
        }
    }

    CompositionLocalProvider(
        LocalPhoneLinkStatusColors provides statusColors,
    ) {
        MaterialTheme(
            colorScheme = colorScheme,
            shapes = BentoShapes,
            content = content,
        )
    }
}
