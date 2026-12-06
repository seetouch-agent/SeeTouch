package com.seetouch.app.history

import com.seetouch.app.task.FailureReason
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.file.Files
import java.nio.file.LinkOption

data class HistoryFeedback(val positive: Boolean?, val comment: String)

data class HistoryTask(
    val taskId: String,
    val instruction: String,
    val status: String,
    val startedAt: Double,
    val finishedAt: Double?,
    val totalSteps: Int,
    val elapsedSeconds: Double,
    val inputUsage: Long,
    val outputUsage: Long,
    val reasonCode: String,
    val terminalReason: String,
    val answer: String,
    val sourceStep: Int?,
    val sourceScreenshot: String?,
    val feedback: HistoryFeedback?,
    val active: Boolean,
    val model: String,
    val historyStatus: String = "saved",
    val apps: List<String> = emptyList(),
) {
    val statusLabel: String get() = when (status) {
        "RUNNING" -> "执行中"
        "PAUSED" -> "已暂停"
        "WAITING_USER" -> "等待回答"
        "TAKEOVER" -> "人工接管中"
        "STOPPED" -> "已终止"
        "COMPLETED" -> "已完成"
        "ABORTED" -> "任务中止"
        "ERROR" -> "执行出错"
        "INTERRUPTED" -> "执行已中断"
        else -> status.ifBlank { "状态未知" }
    }
    companion object {
        fun fromJson(o: JSONObject): HistoryTask = HistoryTask(
            taskId = o.getString("task_id"), instruction = o.text("instruction"),
            status = o.text("status").uppercase(), startedAt = o.optDouble("started_at", 0.0),
            finishedAt = o.optDouble("finished_at", 0.0).takeIf { it > 0 },
            totalSteps = o.optInt("total_steps"), elapsedSeconds = o.optDouble("elapsed_seconds", 0.0),
            inputUsage = o.optLong("input_usage"), outputUsage = o.optLong("output_usage"),
            reasonCode = FailureReason.from(o.text("reason_code"), o.text("terminal_reason"))
                ?.name?.lowercase() ?: o.text("reason_code"), terminalReason = o.text("terminal_reason"),
            answer = o.text("answer"), sourceStep = o.optInt("source_step").takeIf { it > 0 },
            sourceScreenshot = o.text("source_screenshot").takeIf(String::isNotBlank),
            feedback = o.optJSONObject("feedback")?.let {
                HistoryFeedback(if (it.has("positive") && !it.isNull("positive")) it.optBoolean("positive") else null,
                    it.text("comment"))
            },
            active = o.optBoolean("active"),
            model = listOf(o.text("reasoner"), o.text("model_id")).filter(String::isNotBlank).joinToString(" / "),
            historyStatus = o.text("history_status").ifBlank { "saved" },
            apps = o.optJSONArray("apps").strings(),
        )
    }
}

data class HistoryPage(val tasks: List<HistoryTask>, val total: Int, val offset: Int, val limit: Int,
    val warnings: List<String>) {
    internal val validOffset: Int
        get() {
            val pageSize = limit.coerceAtLeast(1)
            val lastPageOffset = (total.coerceAtLeast(1) - 1) / pageSize * pageSize
            return offset.coerceIn(0, lastPageOffset)
        }

    companion object {
        fun fromJson(o: JSONObject) = HistoryPage(o.optJSONArray("tasks").objects().map(HistoryTask::fromJson),
            o.optInt("total"), o.optInt("offset"), o.optInt("limit", 20), o.optJSONArray("warnings").strings())
    }
}

data class HistoryDeletionFailure(val taskId: String, val reason: String)

/** A partial batch retains the IDs already deleted, even when cleanup must be retried. */
data class HistoryDeleteResult(
    val complete: Boolean,
    val requestedCount: Int,
    val deletedTaskIds: List<String>,
    val skippedTaskIds: List<String>,
    val failedTaskIds: List<String>,
    val failures: List<HistoryDeletionFailure>,
    val cleanupPendingTaskIds: List<String>,
    val warnings: List<String>,
    val localCleanupPending: Boolean = false,
) {
    companion object {
        fun fromJson(o: JSONObject) = HistoryDeleteResult(
            complete = o.optBoolean("complete"),
            requestedCount = o.optInt("requested_count"),
            deletedTaskIds = o.optJSONArray("deleted_task_ids").strings(),
            skippedTaskIds = o.optJSONArray("skipped_task_ids").strings(),
            failedTaskIds = o.optJSONArray("failed_task_ids").strings(),
            failures = o.optJSONArray("failures").objects().map {
                HistoryDeletionFailure(it.text("task_id"), it.text("reason"))
            },
            cleanupPendingTaskIds = o.optJSONArray("cleanup_pending_task_ids").strings(),
            warnings = o.optJSONArray("warnings").strings(),
        )
    }
}

data class HistoryStep(val number: Int, val action: String, val summary: String, val screen: String,
    val parameters: String, val screenshot: String?, val timestamp: Double, val usage: String,
    val reasoningTime: Double, val executionTime: Double, val execution: String, val notes: List<String>) {
    companion object {
        fun fromJson(o: JSONObject): HistoryStep {
            val execution = o.optJSONObject("execution")
            val outcome = execution?.let {
                when {
                    it.text("error").isNotBlank() -> "本步遇到问题，请结合任务结果查看原因"
                    !it.optBoolean("dispatched") -> "本步未执行（等待确认、暂停或已结束）"
                    it.text("effect") in setOf("changed", "effective") -> "操作已执行，页面已有变化"
                    it.text("effect") in setOf("unchanged", "no_change", "not_changed") -> "操作已执行，页面暂未变化"
                    else -> "操作已执行"
                }
            } ?: if (o.has("execution_success") && !o.isNull("execution_success")) {
                if (o.optBoolean("execution_success")) "执行成功" else "执行失败"
            } else "未记录执行结果"
            return HistoryStep(o.optInt("step"), o.text("action_type"), o.text("action_summary"),
                o.text("screen_summary"), o.optJSONObject("parameters")?.toString(2) ?: "{}",
                o.text("screenshot").takeIf(String::isNotBlank), o.optDouble("timestamp", 0.0),
                o.opt("usage")?.takeIf { it != JSONObject.NULL }?.toString() ?: "未记录",
                o.optDouble("reasoning_time", 0.0), o.optDouble("execution_time", 0.0), outcome,
                o.optJSONArray("notes").strings())
        }
    }
}

data class HistoryEvent(val sequence: Int, val type: String, val timestamp: Double, val step: Int?, val body: String) {
    companion object {
        fun fromJson(o: JSONObject): HistoryEvent {
            return HistoryEvent(o.optInt("sequence"), o.text("type"), o.optDouble("timestamp", 0.0),
                o.optInt("step").takeIf { it > 0 }, HistoryPresentation.eventSummary(o))
        }
    }
}

data class HistoryScreenshot(val step: Int, val attempt: Int, val path: String?, val missing: Boolean, val expired: Boolean = false)

data class HistoryDetail(val task: HistoryTask, val steps: List<HistoryStep>, val events: List<HistoryEvent>,
    val warnings: List<String>, val screenshots: List<HistoryScreenshot>) {
    companion object {
        fun fromJson(o: JSONObject) = HistoryDetail(HistoryTask.fromJson(o.getJSONObject("task")),
            o.optJSONArray("steps").objects().map(HistoryStep::fromJson),
            o.optJSONArray("events").objects().map(HistoryEvent::fromJson), o.optJSONArray("warnings").strings(),
            o.optJSONArray("screenshots").objects().map {
                HistoryScreenshot(it.optInt("step"), it.optInt("attempt"), it.text("path").takeIf(String::isNotBlank),
                    it.optBoolean("missing"), it.optBoolean("expired"))
            })
    }
}

internal fun JSONObject.text(key: String): String = optString(key).takeUnless { it == "null" } ?: ""
private fun JSONArray?.objects(): List<JSONObject> = if (this == null) emptyList() else
    (0 until length()).mapNotNull { optJSONObject(it) }
private fun JSONArray?.strings(): List<String> = if (this == null) emptyList() else
    (0 until length()).mapNotNull { opt(it)?.takeUnless { value -> value == JSONObject.NULL }?.toString() }

/** A record may select an image only inside its own run. Never follow a run/image symlink. */
object HistoryImageFiles {
    fun resolve(filesDir: File, taskId: String, suppliedPath: String?): File? = runCatching {
        if (!taskId.matches(Regex("[A-Za-z0-9_-]{1,120}")) || suppliedPath.isNullOrBlank()) return null
        val supplied = File(suppliedPath).toPath()
        if (supplied.any { it.toString() == ".." || it.toString() == "." }) return null
        val runs = File(filesDir, "runs").absoluteFile.toPath().normalize()
        val root = runs.resolve(taskId)
        if (Files.isSymbolicLink(runs) || Files.isSymbolicLink(root)) return null
        val canonicalRoot = root.toFile().canonicalFile.toPath()
        val relative = if (!supplied.isAbsolute) supplied else when {
            supplied.startsWith(root) -> root.relativize(supplied)
            supplied.startsWith(canonicalRoot) -> canonicalRoot.relativize(supplied)
            else -> return null
        }
        var cursor = root
        for (part in relative) {
            cursor = cursor.resolve(part)
            if (Files.isSymbolicLink(cursor)) return null
        }
        val file = cursor.toFile()
        if (!file.canonicalFile.toPath().startsWith(canonicalRoot) ||
            !Files.isRegularFile(cursor, LinkOption.NOFOLLOW_LINKS) ||
            file.extension.lowercase() !in setOf("png", "jpg", "jpeg", "webp")) return null
        file
    }.getOrNull()
}
