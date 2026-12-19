package com.seetouch.app.device

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DocumentRowIdsTest {
    @Test fun matchesGoogleAndPlatformRowsOnlyInSystemFiles() {
        val platform = "com.android.documentsui:id/item_root"
        val google = "com.google.android.documentsui:id/item_root"
        assertEquals(listOf(google, platform), documentRowIds("com.google.android.documentsui"))
        assertEquals(listOf(platform), documentRowIds("com.android.documentsui"))
        assertTrue(documentRowIds("other.documentsui").isEmpty())
        assertTrue(documentRowIds(null).isEmpty())
    }
}
