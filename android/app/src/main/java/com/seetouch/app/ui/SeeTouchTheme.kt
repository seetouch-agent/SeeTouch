package com.seetouch.app.ui

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat

private val LightColors = lightColorScheme(
    primary = Color(0xFF5848E5),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFE8E3FF),
    onPrimaryContainer = Color(0xFF241A73),
    secondary = Color(0xFF3565C5),
    secondaryContainer = Color(0xFFDCE7FF),
    tertiary = Color(0xFF6D4BA8),
    background = Color(0xFFF9F8FD),
    onBackground = Color(0xFF1C1B20),
    surface = Color(0xFFF9F8FD),
    surfaceVariant = Color(0xFFE7E3ED),
    surfaceContainer = Color(0xFFF1EFF7),
    surfaceContainerHigh = Color(0xFFEAE7F0),
    onSurface = Color(0xFF1C1B20),
    onSurfaceVariant = Color(0xFF49454F),
    outline = Color(0xFF7A7580),
    outlineVariant = Color(0xFFCBC6D0),
    error = Color(0xFFBA1A1A),
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFFC7BFFF),
    onPrimary = Color(0xFF2B227F),
    primaryContainer = Color(0xFF4338B5),
    onPrimaryContainer = Color(0xFFE6E0FF),
    secondary = Color(0xFFAFC6FF),
    secondaryContainer = Color(0xFF24468E),
    tertiary = Color(0xFFD7B9FF),
    background = Color(0xFF141318),
    onBackground = Color(0xFFE6E1E9),
    surface = Color(0xFF141318),
    surfaceVariant = Color(0xFF49454F),
    surfaceContainer = Color(0xFF211F26),
    surfaceContainerHigh = Color(0xFF2B2930),
    onSurface = Color(0xFFE6E1E9),
    onSurfaceVariant = Color(0xFFCAC4D0),
    outline = Color(0xFF938F99),
    outlineVariant = Color(0xFF49454F),
    error = Color(0xFFFFB4AB),
)

@Composable
fun SeeTouchTheme(content: @Composable () -> Unit) {
    val darkTheme = isSystemInDarkTheme()
    val view = LocalView.current
    SideEffect {
        if (!view.isInEditMode) {
            val window = view.context.findActivity()?.window ?: return@SideEffect
            val icons = systemBarIconStyle(darkTheme)
            WindowCompat.getInsetsController(window, view).apply {
                isAppearanceLightStatusBars = icons.darkStatusBarIcons
                isAppearanceLightNavigationBars = icons.darkNavigationBarIcons
            }
        }
    }
    MaterialTheme(
        colorScheme = if (darkTheme) DarkColors else LightColors,
        typography = MaterialTheme.typography,
    ) {
        CompositionLocalProvider(
            LocalContentColor provides MaterialTheme.colorScheme.onBackground,
            content = content,
        )
    }
}

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}
