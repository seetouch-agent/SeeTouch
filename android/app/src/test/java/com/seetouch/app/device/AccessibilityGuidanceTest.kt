package com.seetouch.app.device

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AccessibilityGuidanceTest {

    @Test fun oemFamilyRecognizesBrandsAndAliases() {
        assertEquals(OemFamily.XIAOMI, oemFamily("Xiaomi"))
        assertEquals(OemFamily.XIAOMI, oemFamily("Redmi"))
        assertEquals(OemFamily.XIAOMI, oemFamily("POCO"))
        assertEquals(OemFamily.HONOR, oemFamily("HONOR"))
        assertEquals(OemFamily.HUAWEI, oemFamily("HUAWEI"))
        assertEquals(OemFamily.OPPO, oemFamily("OPPO"))
        assertEquals(OemFamily.OPPO, oemFamily("realme"))
        assertEquals(OemFamily.OPPO, oemFamily("OnePlus"))
        assertEquals(OemFamily.VIVO, oemFamily("vivo"))
        assertEquals(OemFamily.VIVO, oemFamily("iQOO"))
        assertEquals(OemFamily.SAMSUNG, oemFamily("samsung"))
    }

    @Test fun oemFamilyIsCaseAndWhitespaceInsensitive() {
        assertEquals(OemFamily.XIAOMI, oemFamily("  xiaomi "))
        assertEquals(OemFamily.HONOR, oemFamily("Honor"))
        assertEquals(OemFamily.OPPO, oemFamily("REALME"))
    }

    @Test fun genericOrMissingManufacturerFallsBack() {
        assertEquals(OemFamily.GENERIC, oemFamily(null))
        assertEquals(OemFamily.GENERIC, oemFamily(""))
        assertEquals(OemFamily.GENERIC, oemFamily("Google"))
    }

    @Test fun everyGuidanceHasTwoStepFlowThatNamesSeeTouch() {
        for (family in OemFamily.entries) {
            val guidance = guidanceFor(family)
            assertTrue(family.name, guidance.displayName.isNotBlank())
            assertTrue(family.name, guidance.batteryHint.isNotBlank())
            assertTrue(family.name, guidance.accessibilitySteps.isNotEmpty())
            // 引导流程必须 ≤ 2 步，第二步落在 SeeTouch 开关上。
            assertTrue(family.name, guidance.accessibilitySteps.size <= 2)
            assertTrue(family.name, guidance.accessibilitySteps.last().contains("SeeTouch"))
        }
    }

    @Test fun vendorEntriesAreWellFormedComponents() {
        val component = Regex("^[A-Za-z0-9_.]+/[A-Za-z0-9_.\\$]+$")
        for (family in OemFamily.entries) {
            val guidance = guidanceFor(family)
            val all = guidance.accessibilityCandidates + guidance.autoStartCandidates
            for (entry in all) assertTrue("$family: $entry", component.matches(entry))
        }
    }

    @Test fun majorVendorsExposeAutoStartEntry() {
        val withAutoStart = listOf(OemFamily.XIAOMI, OemFamily.HONOR, OemFamily.HUAWEI,
            OemFamily.OPPO, OemFamily.VIVO)
        for (family in withAutoStart) {
            assertTrue(family.name, guidanceFor(family).autoStartCandidates.isNotEmpty())
        }
        assertTrue(guidanceFor(OemFamily.SAMSUNG).autoStartCandidates.isEmpty())
        assertTrue(guidanceFor(OemFamily.GENERIC).autoStartCandidates.isEmpty())
    }

    @Test fun restrictedSettingsOnlyAppliesFromAndroid13() {
        for (family in OemFamily.entries) {
            assertNull(family.name, restrictedSettingsNotice(32, family))
            val notice = restrictedSettingsNotice(33, family)
            assertNotNull(family.name, notice)
            assertTrue(family.name, notice!!.contains("受限设置"))
            assertTrue(family.name, notice.contains("允许受限设置"))
            assertNotNull(family.name, restrictedSettingsNotice(34, family))
        }
    }

    @Test fun notificationExplanationOnlyAppliesFromAndroid13() {
        assertNull(notificationDeniedExplanation(32))
        val explanation = notificationDeniedExplanation(33)
        assertNotNull(explanation)
        assertTrue(explanation!!.contains("权限中心"))
        assertTrue(explanation.contains("仍可正常运行"))
        assertNotNull(notificationDeniedExplanation(34))
    }

    @Test fun xiaomiWarnsAboutAdbOpenedServiceMarkedCrashed() {
        val note = guidanceFor(OemFamily.XIAOMI).manualNote
        assertNotNull(note)
        assertTrue(note!!.contains("Crashed"))
        assertNull(guidanceFor(OemFamily.GENERIC).manualNote)
    }

    @Test fun genericGuidanceHasNoVendorDeepLinks() {
        val guidance = guidanceFor(OemFamily.GENERIC)
        assertTrue(guidance.accessibilityCandidates.isEmpty())
        assertTrue(guidance.autoStartCandidates.isEmpty())
        assertFalse(guidance.accessibilitySteps.any { it.contains("设置 →") })
    }
}
