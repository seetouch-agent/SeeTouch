package com.seetouch.app.device

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AccessibilityRecoveryTest {

    private val component = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"

    @Test fun grantStateDistinguishesRevokedFromNeverGranted() {
        assertEquals(AccessibilityGrantState.GRANTED,
            accessibilityGrantState(everGranted = false, granted = true))
        assertEquals(AccessibilityGrantState.GRANTED,
            accessibilityGrantState(everGranted = true, granted = true))
        assertEquals(AccessibilityGrantState.REVOKED,
            accessibilityGrantState(everGranted = true, granted = false))
        assertEquals(AccessibilityGrantState.NEVER_GRANTED,
            accessibilityGrantState(everGranted = false, granted = false))
    }

    @Test fun revokedNoticeOnlyShowsForRevokedState() {
        val notice = accessibilityRevokedNotice(AccessibilityGrantState.REVOKED)
        assertNotNull(notice)
        assertTrue(notice!!.contains("清除"))
        assertTrue(notice.contains("一键恢复"))
        assertNull(accessibilityRevokedNotice(AccessibilityGrantState.NEVER_GRANTED))
        assertNull(accessibilityRevokedNotice(AccessibilityGrantState.GRANTED))
    }

    @Test fun mergeAddsComponentToEmptyOrNullList() {
        assertEquals(component, mergeEnabledAccessibilityServices(null, component))
        assertEquals(component, mergeEnabledAccessibilityServices("", component))
        assertEquals(component, mergeEnabledAccessibilityServices("   ", component))
    }

    @Test fun mergePreservesOtherServicesAndAppendsComponent() {
        val other = "com.example.other/com.example.other.Service"
        assertEquals(
            "$other:$component",
            mergeEnabledAccessibilityServices(other, component),
        )
    }

    @Test fun mergeDoesNotDuplicateExistingComponent() {
        val other = "com.example.other/com.example.other.Service"
        assertEquals(
            "$component:$other",
            mergeEnabledAccessibilityServices("$component:$other", component),
        )
        assertEquals(component, mergeEnabledAccessibilityServices(component, component))
        // 系统列表里已有重复项时也去重，避免反复写回放大列表。
        assertEquals(
            "$component:$other",
            mergeEnabledAccessibilityServices("$component:$component:$other:$other", component),
        )
    }

    @Test fun mergeTrimsWhitespaceAndDropsBlankEntries() {
        assertEquals(
            "a/b:$component",
            mergeEnabledAccessibilityServices("  a/b : : ", component),
        )
    }

    @Test fun mergeIgnoresBlankComponent() {
        assertEquals("a/b", mergeEnabledAccessibilityServices("a/b", "   "))
        assertEquals("", mergeEnabledAccessibilityServices(null, "   "))
    }

    @Test fun classifyInstallOriginPrefersPackageSource() {
        assertEquals(InstallOrigin.STORE,
            classifyInstallOrigin(null, null, PACKAGE_SOURCE_STORE))
        assertEquals(InstallOrigin.BROWSER_OR_LOCAL,
            classifyInstallOrigin(null, null, PACKAGE_SOURCE_LOCAL_FILE))
        assertEquals(InstallOrigin.BROWSER_OR_LOCAL,
            classifyInstallOrigin(null, null, PACKAGE_SOURCE_DOWNLOADED_FILE))
    }

    @Test fun classifyInstallOriginRecognizesStoresAndAdb() {
        assertEquals(InstallOrigin.STORE,
            classifyInstallOrigin("com.android.vending", null, PACKAGE_SOURCE_UNSPECIFIED))
        assertEquals(InstallOrigin.STORE,
            classifyInstallOrigin("com.huawei.appmarket", null, null))
        assertEquals(InstallOrigin.ADB,
            classifyInstallOrigin("com.android.shell", null, PACKAGE_SOURCE_OTHER))
        // adb install 的真实形态：installer 为 null，只有 initiating 是 shell。
        assertEquals(InstallOrigin.ADB,
            classifyInstallOrigin(null, "com.android.shell", PACKAGE_SOURCE_OTHER))
        assertEquals(InstallOrigin.ADB,
            classifyInstallOrigin(null, "com.android.shell", null))
    }

    @Test fun classifyInstallOriginRecognizesBrowserInitiator() {
        assertEquals(InstallOrigin.BROWSER_OR_LOCAL,
            classifyInstallOrigin("com.google.android.packageinstaller", "com.android.chrome", null))
        assertEquals(InstallOrigin.BROWSER_OR_LOCAL,
            classifyInstallOrigin("com.android.chrome", null, null))
        assertEquals(InstallOrigin.BROWSER_OR_LOCAL,
            classifyInstallOrigin("com.android.packageinstaller", null, null))
    }

    @Test fun classifyInstallOriginFallsBackToUnknown() {
        assertEquals(InstallOrigin.UNKNOWN, classifyInstallOrigin(null, null, null))
        assertEquals(InstallOrigin.UNKNOWN,
            classifyInstallOrigin(null, null, PACKAGE_SOURCE_UNSPECIFIED))
        assertEquals(InstallOrigin.UNKNOWN,
            classifyInstallOrigin(null, null, PACKAGE_SOURCE_OTHER))
        assertEquals(InstallOrigin.UNKNOWN,
            classifyInstallOrigin("com.example.custom.installer", null, null))
    }

    @Test fun installNamesAreTrimmed() {
        assertEquals(InstallOrigin.ADB,
            classifyInstallOrigin("  com.android.shell  ", null, null))
    }

    @Test fun browserLikeMatchesMarkers() {
        assertTrue(isBrowserLike("com.android.browser"))
        assertTrue(isBrowserLike("com.tencent.mtt"))
        assertTrue(isBrowserLike("com.example.mybrowser"))
        assertFalse(isBrowserLike("com.android.vending"))
        assertFalse(isBrowserLike("com.example.other"))
    }

    @Test fun restrictedSettingsIgnoredBeforeAndroid13() {
        for (origin in listOf(
            Triple("com.android.shell", null, null),
            Triple("com.android.chrome", null, null),
            Triple(null, null, null),
        )) {
            val assessment = assessRestrictedSettings(32, origin.first, origin.second, origin.third)
            assertFalse(origin.toString(), assessment.likelyRestricted)
            assertNull(origin.toString(), assessment.reason)
        }
    }

    @Test fun storeInstallIsNotRestricted() {
        val assessment = assessRestrictedSettings(33, "com.android.vending", null, PACKAGE_SOURCE_STORE)
        assertFalse(assessment.likelyRestricted)
        assertEquals(InstallOrigin.STORE, assessment.origin)
        assertNull(assessment.reason)
    }

    @Test fun adbInstallIsNotRestricted() {
        // ADB 是开发安装途径，Android 13+ 不会套用受限设置；API 36 实测服务可正常绑定。
        val assessment = assessRestrictedSettings(33, "com.android.shell", null, null)
        assertFalse(assessment.likelyRestricted)
        assertEquals(InstallOrigin.ADB, assessment.origin)
        assertNull(assessment.reason)
        val viaInitiating = assessRestrictedSettings(36, null, "com.android.shell", PACKAGE_SOURCE_OTHER)
        assertFalse(viaInitiating.likelyRestricted)
        assertEquals(InstallOrigin.ADB, viaInitiating.origin)
    }

    @Test fun browserInstallIsRestrictedWithBrowserReason() {
        val assessment = assessRestrictedSettings(
            34, "com.google.android.packageinstaller", "com.android.chrome", null)
        assertTrue(assessment.likelyRestricted)
        assertEquals(InstallOrigin.BROWSER_OR_LOCAL, assessment.origin)
        assertNotNull(assessment.reason)
        assertTrue(assessment.reason!!.contains("浏览器"))
    }

    @Test fun unknownInstallIsTreatedConservatively() {
        val assessment = assessRestrictedSettings(33, null, null, PACKAGE_SOURCE_UNSPECIFIED)
        assertTrue(assessment.likelyRestricted)
        assertEquals(InstallOrigin.UNKNOWN, assessment.origin)
        assertNotNull(assessment.reason)
        assertTrue(assessment.reason!!.contains("安装来源"))
    }
}
