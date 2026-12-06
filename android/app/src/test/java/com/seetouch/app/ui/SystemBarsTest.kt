package com.seetouch.app.ui

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SystemBarsTest {
    @Test fun darkThemeUsesLightIconsOnBothBars() {
        val style = systemBarIconStyle(useDarkTheme = true)
        assertFalse(style.darkStatusBarIcons)
        assertFalse(style.darkNavigationBarIcons)
    }

    @Test fun lightThemeUsesDarkIconsOnBothBars() {
        val style = systemBarIconStyle(useDarkTheme = false)
        assertTrue(style.darkStatusBarIcons)
        assertTrue(style.darkNavigationBarIcons)
    }

    @Test fun statusAndNavigationBarsAlwaysAgree() {
        for (dark in listOf(true, false)) {
            val style = systemBarIconStyle(dark)
            assertTrue(style.darkStatusBarIcons == style.darkNavigationBarIcons)
        }
    }
}
