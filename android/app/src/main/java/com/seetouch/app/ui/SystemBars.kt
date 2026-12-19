package com.seetouch.app.ui

/**
 * Whether the status and navigation bars should use dark icons.
 *
 * With edge-to-edge drawing the app background shows behind the system bars, so
 * light themes need dark icons and dark themes need light icons. Keeping the
 * decision pure lets the Compose theme and its unit test share one source.
 */
data class SystemBarIconStyle(
    val darkStatusBarIcons: Boolean,
    val darkNavigationBarIcons: Boolean,
)

fun systemBarIconStyle(useDarkTheme: Boolean): SystemBarIconStyle = SystemBarIconStyle(
    darkStatusBarIcons = !useDarkTheme,
    darkNavigationBarIcons = !useDarkTheme,
)
