package com.seetouch.app.task

import org.json.JSONObject

/**
 * 一个可恢复的中断任务。
 *
 * 字段直接对应 `runs/<task_id>/checkpoint.json` 经 `list_resume_checkpoints()` 暴露的
 * 子集（见 seetouch/core/recovery.py 的 ResumeCheckpoint.to_dict）。这里刻意只保留
 * 展示所需字段：动作参数、模型预测、授权与凭据从不进入 checkpoint，因此也无从恢复。
 */
data class RecoveryCandidate(
    val taskId: String,
    val instruction: String,
    val reason: String,
    val maxSteps: Int,
    val currentStep: Int = 0,
    val status: String = "",
    val updatedAt: Double = 0.0,
) {
    /**
     * 进度文案。`current_step` 是最后完成的步号，所以「已完成 N 步」就是它本身；
     * 0 表示中断发生在第一步之前（例如初始导航失败）。
     */
    val progressLabel: String
        get() = if (currentStep > 0) "已完成 $currentStep / $maxSteps 步" else "尚未执行任何步骤"

    /**
     * 中断原因的用户可读说明。
     *
     * 优先用 checkpoint 记录的 reason。没有 reason 时按 status 区分措辞：
     * 进程被系统回收时 status 往往仍是 RUNNING（来不及改写），
     * 一律说「中断」会让只是暂停过的用户困惑。
     */
    val interruptionLabel: String
        get() = reason.ifBlank {
            when (status) {
                "RUNNING" -> "上次运行被系统中断（可能内存不足）"
                "PAUSED" -> "上次在暂停状态结束"
                "WAITING_USER" -> "上次在等待回答时结束"
                "TAKEOVER" -> "上次在等待人工操作时结束"
                "ERROR" -> "上次因执行错误结束"
                "INTERRUPTED" -> "上次被显式中断"
                else -> "上次执行未正常结束"
            }
        }

    companion object {
        /** 解析 recovery_entry 返回的单个任务对象。字段缺失时退化为安全默认值。 */
        fun fromJson(task: JSONObject) = RecoveryCandidate(
            taskId = task.getString("task_id"),
            instruction = task.optString("instruction"),
            reason = task.optString("reason"),
            maxSteps = task.optInt("max_steps", DEFAULT_MAX_STEPS),
            currentStep = task.optInt("current_step", 0),
            status = task.optString("status"),
            updatedAt = task.optDouble("updated_at", 0.0),
        )

        /** 与 Task.max_steps 默认值一致（README：45）。 */
        const val DEFAULT_MAX_STEPS = 45
    }
}
