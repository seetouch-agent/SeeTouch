package com.seetouch.app.task

/** Screen-off events belong to one active task; they must not replace a user's suspended state. */
internal object TaskScreenPolicy {
    const val PAUSE_REASON = "屏幕已关闭，任务已暂停；亮屏后请手动继续"

    fun shouldPause(state: TaskUiState, generation: Long): Boolean =
        state.workerActive && state.result == null &&
            state.taskGeneration == generation && state.status == TaskStatus.RUNNING

    fun shouldPauseWhileNonInteractive(state: TaskUiState, generation: Long, interactive: Boolean): Boolean =
        !interactive && shouldPause(state, generation)
}
