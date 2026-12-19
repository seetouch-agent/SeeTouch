package com.seetouch.app.history

import android.app.NotificationManager
import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.ComponentName
import android.content.Context
import org.json.JSONObject
import com.seetouch.app.task.TaskController
import java.io.File
import java.util.concurrent.TimeUnit

/** Only expired screenshots are removed; task text is retained. */
object HistoryCleanupScheduler {
    private const val JOB_ID = 6204

    fun retentionDays(context: Context): Int = runCatching {
        val file = File(context.filesDir, "history_settings.json")
        if (!file.isFile) 7 else {
            val settings = JSONObject(file.readText())
            val days = settings.optInt("retention_days", 7)
            if (settings.optInt("settings_version", 1) < 2) {
                if (days == 0) 7 else days.coerceIn(1, 30)
            } else days.takeIf { it in 1..30 } ?: 7
        }
    }.getOrDefault(0)

    fun schedule(context: Context) {
        val scheduler = context.getSystemService(JobScheduler::class.java) ?: return
        if (retentionDays(context) == 0) {
            scheduler.cancel(JOB_ID)
            return
        }
        if (scheduler.getPendingJob(JOB_ID) == null) {
            scheduler.schedule(JobInfo.Builder(JOB_ID, ComponentName(context, HistoryCleanupService::class.java))
                .setPeriodic(TimeUnit.DAYS.toMillis(1), TimeUnit.HOURS.toMillis(6))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_NONE)
                .build())
        }
    }

    fun cancelNotifications(context: Context, taskIds: Collection<String>) {
        val manager = context.getSystemService(NotificationManager::class.java)
        taskIds.forEach { id -> manager?.cancel(100 + (id.hashCode() and 0x3fffffff)) }
        TaskController.discardDeletedHistory(taskIds)
    }
}
