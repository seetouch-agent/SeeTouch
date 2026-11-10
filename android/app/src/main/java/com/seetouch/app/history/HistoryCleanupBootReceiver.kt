package com.seetouch.app.history

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/** Restores the periodic job after boot/update; cleanup itself remains in the scheduled JobService. */
class HistoryCleanupBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (!accepts(intent.action)) return
        runCatching { HistoryCleanupScheduler.schedule(context.applicationContext) }
            .onFailure { error ->
                Log.w("SeeTouchHistory", "Cleanup scheduling failed: ${error.javaClass.simpleName}")
            }
    }

    companion object {
        internal fun accepts(action: String?): Boolean =
            action == Intent.ACTION_BOOT_COMPLETED || action == Intent.ACTION_MY_PACKAGE_REPLACED
    }
}
