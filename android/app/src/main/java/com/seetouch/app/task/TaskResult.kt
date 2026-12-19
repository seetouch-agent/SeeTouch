package com.seetouch.app.task

import org.json.JSONObject

enum class FailureReason(val title: String, val suggestion: String) {
    MAX_STEPS("已达到最大步数", "可增加步数上限，或把任务拆成更小的步骤"),
    TIMEOUT("等待响应超时", "请检查网络；模型较慢时可增加请求超时"),
    STUCK_LOOP("连续重复操作，已停止", "请调整当前页面或补充更明确的任务说明"),
    MODEL_ERROR("模型调用失败", "请在设置中测试连接，检查模型和接口配置"),
    QUOTA("模型服务额度不足", "请检查服务商余额、配额或计费状态"),
    NETWORK_ERROR("网络连接失败", "请检查网络或代理连接，恢复后重试"),
    SERVER_ERROR("模型服务暂时异常", "请稍后重试；若持续失败，请检查服务商状态"),
    RATE_LIMIT("模型请求过于频繁", "请稍后重试，或降低请求频率"),
    PERMISSION_MISSING("权限或模型访问权限缺失", "请检查无障碍服务、API Key 和模型访问权限"),
    APP_NOT_INSTALLED("未找到目标应用", "请先安装应用，并使用桌面显示的应用名称"),
    TARGET_APP_UNAVAILABLE("目标应用没有可用的启动入口", "请检查目标应用能否从桌面打开"),
    TARGET_APP_LAUNCH_UNCONFIRMED("已请求启动，未确认目标应用进入前台", "请检查目标应用能否正常打开"),
    TASK_PROHIBITED("该任务不允许自动执行", "请调整任务目标，确认符合允许范围"),
    BLACKLISTED_APP("目标应用在禁止访问名单中", "请在设置中检查应用访问范围"),
    MODEL_UNABLE("模型判断当前任务无法完成", "可换一种描述，或手动调整页面后重试"),
    USER_DENIED("未允许敏感操作", "任务已停止；超时未确认也会拒绝执行"),
    USER_STOPPED("你已终止任务", "需要继续时请重新发起任务"),
    DEVICE_ERROR("设备操作异常", "请检查无障碍服务和当前页面后重试"),
    DISPATCH_UNRESOLVED("操作结果仍无法确认，任务已停止", "请先核对目标界面，避免重复操作"),
    SCREEN_SAFETY_UNAVAILABLE("连续三次无法核实界面安全", "请回到普通页面后重新发起任务"),
    SCREEN_SAFETY_UNRESOLVED("多次接管后界面仍未恢复", "请手动完成当前页面的操作，回到可操作页面后重新发起任务"),
    PROCESS_INTERRUPTED("执行已中断", "历史和恢复点已保留；请从中断任务恢复入口使用当前设置继续"),
    TARGET_APP_LOAD_FAILED("目标页面加载失败", "重新打开后仍未恢复，请检查网络或稍后重试");

    companion object {
        fun from(code: String?, terminalReason: String? = null): FailureReason? = when {
            (code.isNullOrBlank() || code.equals("device_error", true)) &&
                terminalReason.equals("screen_safety_unresolved", true) -> SCREEN_SAFETY_UNRESOLVED
            code.equals("confirmation_timeout", true) -> USER_DENIED
            else -> entries.firstOrNull { it.name.equals(code, true) }
        }
        fun classify(raw: String): FailureReason {
            val text = raw.lowercase()
            return when {
                "user_denied" in text || "confirmation_timeout" in text -> USER_DENIED
                listOf("quota", "balance", "billing", "overdue").any { it in text } -> QUOTA
                listOf("permission", "accessibility", "401", "403").any { it in text } -> PERMISSION_MISSING
                listOf("rate_limit", "429", "too many requests").any { it in text } -> RATE_LIMIT
                listOf("server_error", "502", "503", "504").any { it in text } -> SERVER_ERROR
                listOf("network_error", "connection", "network", "dns").any { it in text } -> NETWORK_ERROR
                "timeout" in text || "timed out" in text -> TIMEOUT
                "max_steps" in text -> MAX_STEPS
                "stuck_loop" in text -> STUCK_LOOP
                "app_not_installed" in text -> APP_NOT_INSTALLED
                "target_app_unavailable" in text -> TARGET_APP_UNAVAILABLE
                "target_app_launch_unconfirmed" in text -> TARGET_APP_LAUNCH_UNCONFIRMED
                "target_app_load_failed" in text -> TARGET_APP_LOAD_FAILED
                "screen_safety_unavailable" in text -> SCREEN_SAFETY_UNAVAILABLE
                "screen_safety_unresolved" in text -> SCREEN_SAFETY_UNRESOLVED
                "dispatch_unresolved" in text -> DISPATCH_UNRESOLVED
                "policy_prohibited_task" in text -> TASK_PROHIBITED
                "blacklist" in text || "blocked_app" in text -> BLACKLISTED_APP
                "model_unable" in text || "interaction_unavailable" in text -> MODEL_UNABLE
                "user_stopped" in text -> USER_STOPPED
                "reasoning_failed" in text || "model_error" in text -> MODEL_ERROR
                else -> DEVICE_ERROR
            }
        }
    }
}

data class TaskResult(
    val taskId: String,
    val instruction: String,
    val status: TaskStatus,
    val reason: FailureReason?,
    val totalSteps: Int,
    val elapsedSeconds: Double,
    val inputUsage: Long,
    val outputUsage: Long,
    val answer: String = "",
    val sourceStep: Int? = null,
    val sourceScreenshot: String? = null,
    val finishedAt: Long = System.currentTimeMillis(),
    val usedMemoryIds: List<String> = emptyList(),
    val learnedMemoryId: String? = null,
    val learningStatus: String = "disabled",
    val memorySuggestions: String = "[]",
    val historyStatus: String = "saved",
    val historyError: String = "",
) {
    val statusLabel: String get() = when (status) {
        TaskStatus.COMPLETED -> "已完成"
        TaskStatus.STOPPED -> "已终止"
        TaskStatus.INTERRUPTED -> "已中断，可恢复"
        else -> "未完成"
    }
    val speechText: String get() = "任务$statusLabel。" + (reason?.title?.plus("。") ?: "") + answer
    fun toJson(): JSONObject = JSONObject().put("task_id", taskId).put("instruction", instruction)
        .put("status", status.name).put("reason_code", reason?.name?.lowercase())
        .put("total_steps", totalSteps).put("elapsed_seconds", elapsedSeconds)
        .put("input_usage", inputUsage).put("output_usage", outputUsage).put("answer", answer)
        .put("source_step", sourceStep).put("source_screenshot", sourceScreenshot).put("finished_at", finishedAt)
        .put("used_memory_ids", org.json.JSONArray(usedMemoryIds)).put("learned_memory_id", learnedMemoryId)
        .put("learning_status", learningStatus).put("memory_suggestions", org.json.JSONArray(memorySuggestions))
        .put("history_status", historyStatus).put("history_error", historyError)

    companion object {
        fun fromJson(o: JSONObject): TaskResult = TaskResult(
            o.getString("task_id"), o.optString("instruction"), normalizeStatus(
                TaskStatus.valueOf(o.getString("status")), FailureReason.from(o.optString("reason_code"))),
            FailureReason.from(o.optString("reason_code")), o.optInt("total_steps"),
            o.optDouble("elapsed_seconds", 0.0).coerceAtLeast(0.0),
            o.optLong("input_usage"), o.optLong("output_usage"), o.optString("answer"),
            o.optInt("source_step").takeIf { it > 0 },
            o.optString("source_screenshot").takeIf { it.isNotBlank() && it != "null" }, o.optLong("finished_at"),
            memoryIds(o), o.optString("learned_memory_id").takeIf { it.isNotBlank() && it != "null" },
            o.optString("learning_status", "disabled"), o.optJSONArray("memory_suggestions")?.toString() ?: "[]",
            o.optString("history_status", "saved"), o.optString("history_error"))

        fun fromRunner(json: String, fallbackId: String, instruction: String, steps: Int,
            elapsed: Double, stopped: Boolean = false): TaskResult {
            val o = JSONObject(json)
            val interrupted = o.optString("status").equals("INTERRUPTED", true)
            val reason = if (interrupted) FailureReason.PROCESS_INTERRUPTED else if (stopped) FailureReason.USER_STOPPED else if (o.optBoolean("completed")) null
                else FailureReason.from(o.optString("reason_code"), o.optString("aborted_reason")) ?: FailureReason.classify(
                    o.optString("reason_code") + " " + o.optString("aborted_reason") + " " + o.optString("detail"))
            val tokens = o.optJSONObject("tokens")
            return TaskResult(o.optString("task_id").ifBlank { fallbackId }, instruction,
                if (interrupted) TaskStatus.INTERRUPTED
                else if (stopped || reason == FailureReason.USER_STOPPED || reason == FailureReason.USER_DENIED) TaskStatus.STOPPED
                else if (o.optBoolean("completed")) TaskStatus.COMPLETED else TaskStatus.ABORTED,
                reason, o.optInt("total_steps", steps), o.optDouble("elapsed_seconds", elapsed),
                tokens?.optLong("input") ?: o.optLong("total_input_tokens"),
                tokens?.optLong("output") ?: o.optLong("total_output_tokens"),
                o.optString("answer"), o.optInt("answer_source_step").takeIf { it > 0 },
                o.optString("answer_screenshot").takeIf { it.isNotBlank() && it != "null" },
                usedMemoryIds = memoryIds(o), learnedMemoryId = o.optString("learned_memory_id")
                    .takeIf { it.isNotBlank() && it != "null" }, learningStatus = o.optString("learning_status", "disabled"),
                memorySuggestions = o.optJSONArray("memory_suggestions")?.toString() ?: "[]",
                historyStatus = o.optString("history_status", "saved"), historyError = o.optString("history_error"))
        }
        private fun memoryIds(o: JSONObject): List<String> = o.optJSONArray("used_memory_ids")?.let { a ->
            (0 until a.length()).map { a.getString(it) }
        } ?: emptyList()
        private fun normalizeStatus(status: TaskStatus, reason: FailureReason?): TaskStatus =
            if (status != TaskStatus.COMPLETED && reason in setOf(FailureReason.USER_DENIED, FailureReason.USER_STOPPED))
                TaskStatus.STOPPED else status
    }
}
