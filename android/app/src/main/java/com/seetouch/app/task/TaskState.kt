package com.seetouch.app.task

import org.json.JSONObject

/** 任务生命周期状态。 */
enum class TaskStatus { IDLE, RUNNING, PAUSED, WAITING_USER, TAKEOVER, STOPPED, COMPLETED, ABORTED, ERROR, INTERRUPTED }

data class PendingQuestion(val id: Long, val question: String, val options: List<String>,
    val voiceDraft: String = "", val voiceRevision: Long = 0)

/** 单步执行摘要(task_entry.py _step_summary 的 Kotlin 映射)。 */
data class StepInfo(
    val step: Int,
    val action: String,
    val parameters: String,
    val actionSummary: String,
    val screenSummary: String,
    val success: Boolean?,
    val notes: List<String>,
    val reasoningTime: Double,
    val screenshotPath: String? = null,
) {
    companion object {
        fun fromJson(json: String): StepInfo {
            val o = JSONObject(json)
            val notes = mutableListOf<String>()
            o.optJSONArray("notes")?.let { arr ->
                for (i in 0 until arr.length()) notes.add(arr.getString(i))
            }
            return StepInfo(
                step = o.optInt("step"),
                action = o.optString("action"),
                parameters = o.optJSONObject("parameters")?.toString() ?: "{}",
                actionSummary = o.optString("action_summary"),
                screenSummary = o.optString("screen_summary"),
                success = if (o.isNull("success")) null else o.optBoolean("success"),
                notes = notes,
                reasoningTime = o.optDouble("reasoning_time", 0.0),
                screenshotPath = o.optString("screenshot_path").takeIf { it.isNotBlank() && it != "null" },
            )
        }
    }
}

/** 敏感动作待确认信息。 */
data class PendingConfirmation(val message: String, val id: Long = 0,
    val screenshotPath: String? = null, val action: String = "", val parameters: String = "{}",
    val consequences: String = "", val deadlineNanos: Long = 0, val repeatWarning: String = "") {
    companion object {
        fun fromRequest(message: String): PendingConfirmation = runCatching {
            val o = JSONObject(message)
            val warning = o.optString("repeat_warning").takeUnless { it.isBlank() || it == "null" }
                ?: if (o.optBoolean("repeated_sensitive_action")) "此前已执行过类似操作，请先检查是否已经完成，避免重复执行。" else ""
            val displayMessage = o.getString("description") +
                if (warning.isNotBlank()) "\n重复操作提醒：$warning" else ""
            PendingConfirmation(displayMessage, screenshotPath = o.optString("screenshot_path")
                .takeIf { it.isNotBlank() && it != "null" }, action = o.optString("action"),
                parameters = o.optJSONObject("parameters")?.toString() ?: "{}", consequences = o.optString("consequences"),
                repeatWarning = warning)
        }.getOrElse { fromRunnerMessage(message) }
        fun fromRunnerMessage(message: String): PendingConfirmation {
            val display = message.lineSequence().filterNot {
                val line = it.trim()
                line.startsWith("====") || line.startsWith("截图路径:") ||
                    line == "继续执行?[y/N]:"
            }.joinToString("\n").trim()
            val warning = message.lineSequence().map(String::trim)
                .firstOrNull { it.startsWith("重复操作提醒:") || it.startsWith("重复操作提醒：") }
                ?.drop(7)?.trim().orEmpty()
            return PendingConfirmation(display, repeatWarning = warning)
        }
    }
}

/** UI 可观察的整体任务状态。 */
data class TaskUiState(
    val status: TaskStatus = TaskStatus.IDLE,
    val instruction: String = "",
    val steps: List<StepInfo> = emptyList(),
    val pendingConfirmation: PendingConfirmation? = null,
    val resultSummary: String? = null,
    val errorDetail: String? = null,
    val maxSteps: Int = 45,
    val progress: TaskProgress = TaskProgress(),
    val workerActive: Boolean = false,
    val pendingQuestion: PendingQuestion? = null,
    val controlReason: String = "",
    val taskGeneration: Long = 0,
    val result: TaskResult? = null,
    val recoveryCategory: String = "",
)
