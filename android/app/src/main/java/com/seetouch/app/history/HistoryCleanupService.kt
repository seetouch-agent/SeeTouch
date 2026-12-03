package com.seetouch.app.history

import android.app.job.JobParameters
import android.app.job.JobService
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicBoolean

/** No model or device action: removes expired screenshots and retains task text. */
class HistoryCleanupService : JobService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val working = AtomicBoolean(false)
    @Volatile private var stopped = false

    override fun onStartJob(params: JobParameters): Boolean {
        if (HistoryCleanupScheduler.retentionDays(this) == 0 || !working.compareAndSet(false, true)) return false
        stopped = false
        scope.launch {
            try {
                HistoryClient(this@HistoryCleanupService).cleanupIfDue()
            } catch (error: Exception) {
                Log.w("SeeTouchHistory", "Local cleanup did not complete: ${error.javaClass.simpleName}")
            } finally {
                working.set(false)
                if (!stopped) jobFinished(params, false)
            }
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean {
        stopped = true
        // Do not interrupt a filesystem/database transaction half way through.
        return HistoryCleanupScheduler.retentionDays(this) != 0
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}
