package com.seetouch.app.history

import android.content.Context
import android.content.ClipData
import android.content.Intent
import android.net.Uri
import androidx.core.content.FileProvider
import com.chaquo.python.Python
import com.seetouch.app.R
import com.seetouch.app.task.AgentMemory
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskResultStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** All history work is local storage work. This client never invokes the device bridge. */
class HistoryClient(context: Context) {
    private val context = context.applicationContext
    suspend fun request(action: String, params: JSONObject = JSONObject()): JSONObject = withContext(Dispatchers.IO) {
        params.put("action", action).put("protected_task_id", TaskController.activeTaskId ?: JSONObject.NULL)
            .put("protected_task_ids", JSONArray(TaskController.historyProtectionIds))
        val response = try {
            TaskResultStore.withStoreLock {
                JSONObject(Python.getInstance().getModule("seetouchapp.history_entry").callAttr("handle",
                    context.filesDir.absolutePath, context.cacheDir.absolutePath, params.toString()).toString())
            }
        } catch (error: Exception) { throw IllegalStateException("历史记录暂时无法读取，请稍后重试", error) }
        if (!response.optBoolean("ok") && action == "delete") {
            val deleted = response.optJSONObject("data")?.optJSONArray("deleted_task_ids")
            discardDeletedFiles(deleted?.let { (0 until it.length()).map(it::getString) } ?: emptyList())
        }
        check(response.optBoolean("ok")) { response.text("error").ifBlank { "历史操作失败，请重试" } }
        response.optJSONObject("data") ?: JSONObject()
    }
    suspend fun list(query: String, status: String, after: Long?, before: Long?, offset: Int, limit: Int = 20, app: String = ""): HistoryPage = withContext(Dispatchers.IO) {
        HistoryPage.fromJson(request("list", JSONObject().put("query", query).put("status", status)
            .put("started_after", after ?: JSONObject.NULL).put("started_before", before ?: JSONObject.NULL)
            .put("offset", offset).put("limit", limit).put("app", app)))
    }

    suspend fun detail(id: String): HistoryDetail = withContext(Dispatchers.IO) {
        HistoryDetail.fromJson(request("detail", JSONObject().put("task_id", id)))
    }

    /** Feedback persistence succeeds independently of the optional memory review. */
    suspend fun feedback(id: String, positive: Boolean, comment: String): String? {
        request("feedback", JSONObject().put("task_id", id).put("positive", positive).put("comment", comment))
        return withContext(Dispatchers.IO) {
            runCatching {
                val result = TaskResultStore(context).load(id)
                val ids = result?.let { (it.usedMemoryIds + listOfNotNull(it.learnedMemoryId)).distinct() } ?: emptyList()
                AgentMemory.command("review", JSONObject().put("task_id", id).put("positive", positive)
                    .put("used_ids", JSONArray(ids)))
            }.exceptionOrNull()?.let { "评价已保存；经验反馈暂未更新，可稍后重新保存评价。" }
        }
    }
    suspend fun delete(id: String) {
        val result = request("delete", JSONObject().put("task_id", id))
        withContext(Dispatchers.IO) {
            val ids = result.optJSONArray("deleted_task_ids")
            discardDeletedFiles(ids?.let { (0 until it.length()).map(it::getString) } ?: listOf(id))
        }
    }

    /** "All" is the entire local history, independent of the list's active filters. */
    suspend fun deleteMany(taskIds: Collection<String> = emptyList(), all: Boolean = false): HistoryDeleteResult {
        require(if (all) taskIds.isEmpty() else taskIds.size in 1..1000) {
            context.getString(R.string.history_error_delete_selection)
        }
        val params = if (all) JSONObject().put("scope", "all")
            else JSONObject().put("task_ids", JSONArray(taskIds.toList()))
        val result = HistoryDeleteResult.fromJson(request("delete_many", params))
        val localFailure = withContext(Dispatchers.IO) {
            runCatching { discardDeletedFiles(result.deletedTaskIds) }.isFailure
        }
        // Preserve committed IDs so the screen refreshes correctly if local cache/notification cleanup fails.
        return if (localFailure) result.copy(complete = false, localCleanupPending = true) else result
    }
    suspend fun retentionDays(): Int = request("settings_get").optInt("retention_days", 7)
    suspend fun setRetentionDays(days: Int) {
        require(days in 1..30) { "截图保留天数应为 1–30" }
        request("settings_set", JSONObject().put("days", days))
        withContext(Dispatchers.IO) { HistoryCleanupScheduler.schedule(context) }
    }
    suspend fun cleanup(): JSONObject = request("cleanup")
    suspend fun cleanupIfDue(): JSONObject = request("cleanup_if_due")

    /** The SAF destination is selected by the user; only the generated private cache archive is copied. */
    suspend fun export(id: String, includeScreenshots: Boolean, destination: Uri): List<String> = withContext(Dispatchers.IO) {
        HistoryExportFiles.pruneOld(context.cacheDir)
        val result = request("export", JSONObject().put("task_id", id).put("include_screenshots", includeScreenshots))
        val file = exportedFile(result)
        try {
            context.contentResolver.openOutputStream(destination, "w")?.use { output ->
                file.inputStream().use { input -> input.copyTo(output) }
            } ?: error("无法写入所选位置，请重新选择")
        } finally { file.delete() }
        exportWarnings(result)
    }

    /** A shared ZIP stays in private cache for receivers to finish reading it. */
    suspend fun share(id: String, includeScreenshots: Boolean): Pair<Intent, List<String>> = withContext(Dispatchers.IO) {
        HistoryExportFiles.pruneOld(context.cacheDir)
        val result = request("export", JSONObject().put("task_id", id).put("include_screenshots", includeScreenshots))
        val file = exportedFile(result)
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.history-files", file)
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "application/zip"
            putExtra(Intent.EXTRA_STREAM, uri)
            clipData = ClipData.newRawUri("任务回放压缩包", uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        intent to exportWarnings(result)
    }

    private fun exportedFile(result: JSONObject): File {
        val path = result.text("path")
        check(path.isNotBlank()) { "导出未生成文件，请重试" }
        return HistoryExportFiles.resolve(context.cacheDir, path) ?: error("导出文件不可用，请重试")
    }

    private fun exportWarnings(result: JSONObject): List<String> =
        if ((result.optJSONArray("warnings")?.length() ?: 0) > 0) listOf("部分截图已缺失或过期，文字步骤仍已导出。") else emptyList()

    private fun discardDeletedFiles(ids: Collection<String>) {
        try { HistoryExportFiles.removeForTasks(context.cacheDir, ids) }
        finally { HistoryCleanupScheduler.cancelNotifications(context, ids) }
    }
}
