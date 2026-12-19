package com.seetouch.app.device

import org.junit.Assert.*
import org.junit.Test

class UiNodeFlagsTest {
    @Test fun checkboxSelectionAndDisabledFlagsAreExplicit() {
        assertEquals("unchecked", UiNodeFlags.encode(false, false, false, false, false, checked = false))
        assertEquals("click,checked,selected",
            UiNodeFlags.encode(true, false, false, false, false, checked = true, selected = true))
        assertEquals("click,disabled", UiNodeFlags.encode(true, false, false, false, false, enabled = false))
    }

    @Test fun passwordOnlyNodeRetainsItsSemanticFlag() {
        assertEquals("password", UiNodeFlags.encode(false, false, false, false, true))
        assertNotNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("", true, false))))
    }

    @Test fun passwordFlagTravelsAlongsideExistingInputFlags() {
        assertEquals("click,edit,focus,password",
            UiNodeFlags.encode(true, false, true, true, true))
    }

    @Test fun ordinaryNodesPreserveLegacyFlags() {
        assertEquals("-", UiNodeFlags.encode(false, false, false, false, false))
        assertEquals("click,scroll,edit,focus", UiNodeFlags.encode(true, true, true, true, false))
        assertNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("搜索", false, true))))
    }

    @Test fun stateFlagsReportCheckedSelectedAndDisabled() {
        assertEquals("click,checked", UiNodeFlags.encode(true, false, false, false, false,
            checked = true))
        assertEquals("click,selected", UiNodeFlags.encode(true, false, false, false, false,
            selected = true))
        assertEquals("click,disabled", UiNodeFlags.encode(true, false, false, false, false,
            enabled = false))
    }

    @Test fun stateFlagsKeepCanonicalOrder() {
        assertEquals("click,scroll,edit,focus,password,checked,selected,disabled",
            UiNodeFlags.encode(true, true, true, true, true,
                checked = true, selected = true, enabled = false))
    }
}
