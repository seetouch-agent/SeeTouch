package com.seetouch.app.history

import com.seetouch.app.task.FailureReason
import org.json.JSONArray
import org.json.JSONObject

/** The ordinary history UI uses summaries, never a dump of model/debug JSON. */
object HistoryPresentation {
    fun initialScreenshotIndex(sourcePath: String?, screenshots: List<HistoryScreenshot>): Int {
        if (sourcePath.isNullOrBlank()) return 0
        return screenshots.indexOfFirst { it.path == sourcePath }.coerceAtLeast(0)
    }

    fun action(value: String): String = when (value.uppercase()) {
        "CLICK" -> "点击"
        "TYPE" -> "输入文字"
        "SCROLL" -> "滑动"
        "LONG_PRESS" -> "长按"
        "OPEN" -> "打开应用"
        "BACK" -> "返回"
        "HOME" -> "返回桌面"
        "WAIT" -> "等待页面"
        "ASK_USER" -> "向你提问"
        "TAKE_OVER" -> "交由你操作"
        "COMPLETE", "ANSWER" -> "提交结果"
        "FAIL" -> "结束任务"
        else -> "操作记录"
    }

    fun eventLabel(value: String): String = when (value.lowercase()) {
        "pause", "paused" -> "暂停"
        "resume", "resumed", "running" -> "继续执行"
        "stop", "stopped", "user_stopped" -> "终止"
        "takeover", "take_over", "takeover_start", "takeover_requested", "sensitive_screen", "credential_instruction_blocked" -> "人工接管"
        "takeover_end" -> "接管结束"
        "confirmation", "confirmation_requested", "confirmation_resolved", "confirmation_decision" -> "敏感操作确认"
        "confirmation_invalidated" -> "确认已取消"
        "confirmation_interrupted" -> "确认被打断"
        "confirmation_reused" -> "复用上次批准"
        "interaction", "interaction_requested", "question", "ask_user", "waiting_user" -> "向你提问"
        "answer", "interaction_answer", "user_answer" -> "你的回答"
        "model_decision" -> "步骤判断"
        "model_retry" -> "重新请求"
        "app_switch" -> "切换应用"
        "popup" -> "处理弹窗"
        "task_timeout" -> "任务超时"
        "held_decision" -> "等待继续"
        "premature_completion" -> "继续核对结果"
        "memory_loaded" -> "读取已保存经验"
        "click_grounded" -> "调整操作位置"
        "confirmation_redirect" -> "已补充新指示"
        "unexpected_foreground" -> "前台应用意外变化"
        "takeover_unresolved" -> "多次接管后仍未解决"
        "recovery_pause" -> "异常暂停"
        "recovery_resumed" -> "恢复执行"
        "device_recovery_attempt" -> "检查设备连接"
        "target_app_reopen" -> "重新打开目标应用"
        "recovery_failed" -> "异常处理未完成"
        "interrupted" -> "执行已中断"
        else -> "运行记录"
    }

    fun reason(code: String, detail: String = ""): String {
        FailureReason.from(code)?.let { return it.title }
        return when {
            code == "completed" || detail == "completed" -> "任务已完成"
            code == "process_interrupted" || detail == "process_interrupted" -> "上次执行被中断"
            detail.any { it in '\u3400'..'\u9fff' } && !detail.contains('{') && !detail.contains("Traceback") -> detail.take(300)
            else -> "执行过程已结束，详情请结合步骤记录查看"
        }
    }

    fun eventSummary(o: JSONObject): String {
        // Only user-facing fields for known event types are allowed through.
        // In particular, arbitrary reason/summary/raw_output keys are not a fallback.
        fun text(key: String) = o.text(key).take(1000)
        if (o.text("type").lowercase() in setOf("confirmation", "confirmation_resolved", "confirmation_decision") &&
            o.text("choice") != "interrupted" && o.has("approved") &&
            !o.optBoolean("approved") && text("note").isNotBlank()) {
            return "你已拒绝本次操作并补充新指示，将重新观察页面"
        }
        return when (o.text("type").lowercase()) {
            "ask_user", "question", "interaction_requested" -> text("question").ifBlank { "正在等待你的补充信息" }
            "user_answer", "answer", "interaction_answer" -> listOf(
                text("question").takeIf(String::isNotBlank)?.let { "问题：$it" },
                text("answer").takeIf(String::isNotBlank)?.let { "回答：$it" },
            ).filterNotNull().joinToString("\n").ifBlank { "已收到你的回答" }
            "confirmation", "confirmation_resolved", "confirmation_decision" -> when {
                o.text("choice") == "interrupted" -> "确认被系统打断，未收到你的决定"
                o.text("choice") == "unavailable" -> "确认功能不可用，未执行该操作"
                o.text("choice") == "timeout" -> "等待确认超时，未执行该操作"
                o.has("approved") -> if (o.optBoolean("approved")) "你已允许本次操作" else "你未允许本次操作，任务已终止"
                else -> "等待你确认是否执行本次操作"
            }
            "confirmation_interrupted" -> "确认被系统打断，恢复后会重新观察当前页面"
            "confirmation_reused" -> "本次操作沿用同一操作的上次批准"
            "confirmation_invalidated" -> "原确认已失效，若继续执行该操作，需要重新确认"
            "paused", "pause" -> text("reason").takeIf { it.any { c -> c in '\u3400'..'\u9fff' } } ?: "执行已暂停"
            "running", "resume", "resumed" -> "执行已继续"
            "stopped", "stop", "user_stopped" -> "任务已终止，不再执行新操作"
            "waiting_user" -> "等待你回答后继续"
            "take_over", "takeover_start", "takeover", "sensitive_screen", "credential_instruction_blocked" -> "自动操作已暂停，由你手动完成当前步骤"
            "takeover_end" -> "手动操作结束，将重新观察页面"
            "confirmation_redirect" -> "已补充新指示，将重新观察页面" +
                text("note").takeIf(String::isNotBlank)?.let { "\n补充：$it" }.orEmpty()
            "unexpected_foreground" -> "观察到任务以外的应用，执行器已提示模型核对目标"
            "takeover_unresolved" -> "多次人工接管后界面仍未恢复，自动执行已停止"
            "model_decision" -> "已根据当前页面确定下一步操作"
            "held_decision" -> "操作尚未执行，等待继续后重新检查"
            "model_retry" -> "本次请求暂未成功，正在重新请求"
            "task_timeout" -> "任务用时达到限制，已停止执行"
            "app_switch" -> "已切换到任务所需的应用"
            "popup" -> "记录了一次弹窗处理"
            "recovery_pause" -> text("reason").takeIf { it.any { c -> c in '\u3400'..'\u9fff' } }
                ?: "异常导致任务暂停，请检查条件后显式继续"
            "recovery_resumed" -> "你已选择继续，将重新观察当前页面，不重放旧动作"
            "device_recovery_attempt" -> "正在检查设备或无障碍连接，未重复下发旧操作"
            "target_app_reopen" -> "已尝试重新打开目标应用，将重新检查当前页面"
            "recovery_failed" -> "自动处理异常未完成，请检查设备或目标应用后重试"
            "interrupted" -> "执行阶段已中断，历史和恢复点保留，可使用当前设置恢复"
            else -> "已保存此运行事件"
        }
    }
}

data class HistoryPoint(val x: Float, val y: Float)
data class HistoryActionMarks(val points: List<HistoryPoint> = emptyList(), val swipe: Boolean = false) {
    companion object {
        fun from(action: String, parameters: String): HistoryActionMarks = runCatching {
            val values = JSONObject(parameters)
            fun point(a: JSONArray?): HistoryPoint? {
                if (a == null || a.length() != 2) return null
                val x = a.getDouble(0); val y = a.getDouble(1)
                if (!x.isFinite() || !y.isFinite() || x !in 0.0..1000.0 || y !in 0.0..1000.0) return null
                return HistoryPoint((x / 1000).toFloat(), (y / 1000).toFloat())
            }
            when (action.uppercase()) {
                "CLICK", "LONG_PRESS" -> HistoryActionMarks(listOfNotNull(point(values.optJSONArray("point"))))
                "SCROLL" -> {
                    val start = point(values.optJSONArray("start_point"))
                    val end = point(values.optJSONArray("end_point"))
                    if (start == null || end == null) HistoryActionMarks() else HistoryActionMarks(listOf(start, end), true)
                }
                else -> HistoryActionMarks()
            }
        }.getOrDefault(HistoryActionMarks())
    }
}
