package com.seetouch.app.device

import org.junit.Assert.*
import org.junit.Test

class UiNodeFlagsTest {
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
}
