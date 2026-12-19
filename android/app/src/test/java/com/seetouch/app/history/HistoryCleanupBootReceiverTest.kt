package com.seetouch.app.history

import android.content.Intent
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HistoryCleanupBootReceiverTest {
    @Test fun schedulingIsLimitedToBootAndThisApplicationsUpdate() {
        assertTrue(HistoryCleanupBootReceiver.accepts(Intent.ACTION_BOOT_COMPLETED))
        assertTrue(HistoryCleanupBootReceiver.accepts(Intent.ACTION_MY_PACKAGE_REPLACED))
        assertFalse(HistoryCleanupBootReceiver.accepts(Intent.ACTION_PACKAGE_REPLACED))
        assertFalse(HistoryCleanupBootReceiver.accepts("com.seetouch.RUN_CLEANUP"))
        assertFalse(HistoryCleanupBootReceiver.accepts(null))
    }
}
