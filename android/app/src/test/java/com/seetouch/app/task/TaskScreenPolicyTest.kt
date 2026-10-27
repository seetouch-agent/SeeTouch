package com.seetouch.app.task

import org.junit.Assert.*
import org.junit.Test

/** Policy and native-dispatch semantics; Android receiver delivery is verified separately. */
class TaskScreenPolicyTest {
    @Test fun screenOffPausesOnceAndExplicitContinueInvalidatesTheOldDecision() {
        val control = TaskControl().apply { start() }
        var state = runningState(4)
        val beforePause = control.revision

        assertTrue(TaskScreenPolicy.shouldPause(state, 4))
        assertTrue(control.transition(TaskStatus.PAUSED, TaskScreenPolicy.PAUSE_REASON))
        state = state.copy(status = TaskStatus.PAUSED, controlReason = TaskScreenPolicy.PAUSE_REASON)
        val pausedRevision = control.revision
        assertBlocked { control.dispatch(beforePause) { fail("gesture after screen-off pause") } }

        repeat(2) { assertFalse(TaskScreenPolicy.shouldPause(state, 4)) }
        assertFalse(TaskScreenPolicy.shouldPauseWhileNonInteractive(state, 4, interactive = true))
        assertEquals(TaskStatus.PAUSED, control.mode) // Lighting the screen is not a continue command.
        assertEquals(pausedRevision, control.revision)
        @Suppress("UNCHECKED_CAST")
        val events = control.snapshot()["events"] as List<Map<String, Any>>
        assertEquals(listOf("paused"), events.map { it["type"] })
        assertEquals(TaskScreenPolicy.PAUSE_REASON, events.single()["reason"])

        assertTrue(control.transition(TaskStatus.RUNNING)) // Existing explicit continue path.
        assertBlocked { control.dispatch(beforePause) { fail("stale prediction after continue") } }
        var actions = 0
        control.dispatch(control.revision) { actions++ }
        assertEquals(1, actions)
    }

    @Test fun screenOffEventInvalidatesAWaitingDecisionEvenAfterTheScreenLightsAgain() {
        val control = TaskControl().apply { start() }
        val state = runningState(4)
        val decisionRevision = control.revision

        // A current power-state sample cannot erase an already-delivered event from this task.
        assertFalse(TaskScreenPolicy.shouldPauseWhileNonInteractive(state, 4, interactive = true))
        assertTrue(TaskScreenPolicy.shouldPause(state, 4))
        assertTrue(control.transition(TaskStatus.PAUSED, TaskScreenPolicy.PAUSE_REASON))
        assertBlocked { control.dispatch(decisionRevision) { fail("model decision crossed screen-off event") } }
        assertTrue(control.transition(TaskStatus.RUNNING)) // Only an explicit continue releases the pause.
        assertBlocked { control.dispatch(decisionRevision) { fail("old model decision after continue") } }
    }

    @Test fun aLateEventFromThePreviousTaskCannotSuspendTheNextTask() {
        val control = TaskControl().apply { start() }
        control.finish()
        control.start()
        val next = runningState(8)
        val revision = control.revision

        assertFalse(TaskScreenPolicy.shouldPause(next, 7))
        assertEquals(revision, control.revision)
        var actions = 0
        control.dispatch(revision) { actions++ }
        assertEquals(1, actions)
        assertTrue(TaskScreenPolicy.shouldPause(next, 8))
    }

    @Test fun startupBeforeWorkerAndTheFinishedResultWindowAreNotActiveTasks() {
        val running = runningState(3)
        val result = TaskResult("finished", "查询天气", TaskStatus.COMPLETED, null,
            3, 4.0, 1, 1, "查询完成")
        val excluded = listOf(
            TaskUiState(taskGeneration = 3),
            running.copy(workerActive = false),
            // finishResult can publish a result before the worker's finally clears control.active.
            running.copy(result = result),
            running.copy(status = TaskStatus.COMPLETED, result = result),
        )
        for (state in excluded) {
            assertFalse(TaskScreenPolicy.shouldPause(state, 3))
            assertFalse(TaskScreenPolicy.shouldPauseWhileNonInteractive(state, 3, interactive = false))
        }
        assertTrue(TaskScreenPolicy.shouldPauseWhileNonInteractive(running, 3, interactive = false))
        assertFalse(TaskScreenPolicy.shouldPauseWhileNonInteractive(running, 3, interactive = true))
    }

    @Test fun screenOffDoesNotReplaceUserSuspensionOrQuestionState() {
        val question = PendingQuestion(5, "请选择城市", listOf("上海", "北京"))
        for (mode in listOf(TaskStatus.PAUSED, TaskStatus.WAITING_USER, TaskStatus.TAKEOVER, TaskStatus.STOPPED)) {
            val control = TaskControl().apply { start(); transition(mode, "用户已有状态") }
            val state = runningState(6).copy(status = mode, controlReason = "用户已有状态",
                pendingQuestion = if (mode == TaskStatus.WAITING_USER) question else null)
            val revision = control.revision
            control.snapshot() // Consume the existing transition, so any new event is observable.

            assertFalse(TaskScreenPolicy.shouldPause(state, 6))
            assertEquals(mode, control.mode)
            assertEquals(revision, control.revision)
            assertEquals("用户已有状态", state.controlReason)
            if (mode == TaskStatus.WAITING_USER) assertSame(question, state.pendingQuestion)
            assertEquals(emptyList<Any>(), control.snapshot()["events"])
            assertBlocked { control.dispatch(revision) { fail("operation while suspended") } }
        }
    }

    private fun runningState(generation: Long) = TaskUiState(
        status = TaskStatus.RUNNING, workerActive = true, taskGeneration = generation,
    )

    private fun assertBlocked(operation: () -> Unit) {
        try { operation(); fail("dispatch should be blocked") } catch (_: IllegalStateException) { }
    }
}
