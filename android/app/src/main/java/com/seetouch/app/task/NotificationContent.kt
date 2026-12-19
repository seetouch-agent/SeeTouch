package com.seetouch.app.task

/** A progress control belongs to its task; an action on an approval also belongs to its card. */
internal fun notificationActionIsCurrent(state: TaskUiState, generation: Long, confirmationId: Long) =
    generation == state.taskGeneration && (confirmationId == -1L || state.pendingConfirmation?.id == confirmationId)

/** Never derive notification text from screenshots, model summaries, answers or questions. */
data class NotificationContent(val title: String, val text: String, val important: Boolean) {
    companion object {
        fun from(state: TaskUiState): NotificationContent {
            val title = when {
                state.result != null -> "SeeTouch · ${state.result.statusLabel}"
                state.pendingConfirmation != null -> "SeeTouch · 待确认敏感操作"
                state.status == TaskStatus.WAITING_USER -> "SeeTouch · 需要你的回答"
                state.status == TaskStatus.TAKEOVER -> "SeeTouch · 请手动操作，完成后继续"
                state.status == TaskStatus.PAUSED -> "SeeTouch · 已暂停"
                state.status == TaskStatus.STOPPED -> "SeeTouch · 已终止"
                else -> "SeeTouch · 第 ${state.progress.step.coerceAtLeast(1)} 步 · ${state.progress.phase.label}"
            }
            val safeInstruction = CredentialPrivacy().redact(state.instruction)
                .replace(Regex("\\s+"), " ").take(60)
            val text = if (state.pendingConfirmation?.repeatWarning?.isNotBlank() == true)
                "此前已执行过类似操作，请打开确认卡片核对后再决定"
            else if (state.status == TaskStatus.PAUSED && state.recoveryCategory.isNotBlank())
                recoveryText(state.recoveryCategory)
            else if (state.status == TaskStatus.PAUSED && state.controlReason == TaskScreenPolicy.PAUSE_REASON)
                TaskScreenPolicy.PAUSE_REASON else safeInstruction.ifBlank { "打开 SeeTouch 查看任务详情" }
            return NotificationContent(title, text,
                state.pendingConfirmation != null || state.status != TaskStatus.RUNNING)
        }

        private fun recoveryText(category: String): String = when (category) {
            "screen_locked", "user_switched" -> "屏幕或当前用户已锁定，请解锁后回到目标应用并点继续"
            "phone_call" -> "通话中，任务已暂停；通话结束后请回到目标应用并点继续"
            "alarm" -> "闹钟打断任务；处理闹钟后请回到目标应用并点继续"
            "network_unavailable", "network_error" -> "网络异常，任务已暂停；检查网络后请点继续"
            "battery_low" -> "电量过低，任务已暂停；连接电源后请点继续"
            "accessibility_unavailable", "device_disconnected" -> "无法连接无障碍服务；请重新开启服务后点继续"
            "model_auth", "model_quota" -> "模型认证或额度异常；请打开 SeeTouch 检查设置与恢复点"
            "target_app_error" -> "目标应用异常；请检查目标应用后点继续"
            else -> "执行已安全暂停，请打开 SeeTouch 查看原因和恢复方法"
        }
    }
}
