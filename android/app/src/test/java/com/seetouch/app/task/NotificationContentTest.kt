package com.seetouch.app.task

import org.junit.Assert.*
import org.junit.Test

class NotificationContentTest {
    @Test fun actionsFromDismissedApprovalCannotAllowOrStopAnotherDecision() {
        val first = TaskUiState(status = TaskStatus.RUNNING, taskGeneration = 7,
            pendingConfirmation = PendingConfirmation("first", id = 41))
        val resumed = first.copy(pendingConfirmation = null)
        val second = first.copy(pendingConfirmation = PendingConfirmation("second", id = 42))
        assertTrue(notificationActionIsCurrent(first, 7, 41))
        assertFalse(notificationActionIsCurrent(resumed, 7, 41))
        assertFalse(notificationActionIsCurrent(second, 7, 41))
        assertTrue(notificationActionIsCurrent(second, 7, 42))
        assertFalse(notificationActionIsCurrent(second.copy(taskGeneration = 8), 7, 42))
        assertTrue(notificationActionIsCurrent(resumed, 7, -1))
    }

    @Test fun recoveryNotificationNamesTheConditionAndRepairWithoutExposingProviderDetails() {
        val content = NotificationContent.from(TaskUiState(status = TaskStatus.PAUSED,
            recoveryCategory = "model_auth", controlReason = "private provider diagnostic canary",
            instruction = "private user instruction"))
        assertTrue(content.text.contains("模型"))
        assertTrue(content.text.contains("设置"))
        assertFalse(content.text.contains("canary"))
        assertFalse(content.text.contains("private user"))
    }
    @Test fun modelTextQuestionsScreenshotsAndAnswersNeverAppearInNotificationText() {
        val privateText = "private-screen-secret"
        val base = TaskUiState(status = TaskStatus.RUNNING, instruction = "查询天气",
            progress = TaskProgress(3, TaskPhase.CHECKING, "CLICK", privateText))
        val states = listOf(base,
            base.copy(pendingConfirmation = PendingConfirmation(privateText, screenshotPath = privateText)),
            base.copy(status = TaskStatus.WAITING_USER, pendingQuestion = PendingQuestion(2, privateText, listOf(privateText))),
            base.copy(status = TaskStatus.TAKEOVER, controlReason = privateText),
            base.copy(status = TaskStatus.PAUSED, controlReason = privateText),
            base.copy(status = TaskStatus.ERROR, errorDetail = privateText),
            base.copy(result = TaskResult("task", "查询天气", TaskStatus.COMPLETED, null, 3, 4.0, 1, 1, privateText)))
        for (state in states) {
            val text = NotificationContent.from(state)
            assertFalse(text.title.contains(privateText))
            assertFalse(text.text.contains(privateText))
            assertEquals("查询天气", text.text)
        }
    }
    @Test fun progressShowsTheCurrentStepAndEventsAreImportant() {
        val running = NotificationContent.from(TaskUiState(status = TaskStatus.RUNNING,
            progress = TaskProgress(4, TaskPhase.THINKING)))
        assertTrue(running.title.contains("第 4 步"))
        assertFalse(running.important)
        for (status in listOf(TaskStatus.PAUSED, TaskStatus.TAKEOVER, TaskStatus.WAITING_USER, TaskStatus.STOPPED))
            assertTrue(NotificationContent.from(TaskUiState(status = status)).important)
    }

    @Test fun screenOffNotificationShowsOnlyTheFixedPauseReason() {
        val privateText = "private-screen-secret"
        val paused = TaskUiState(status = TaskStatus.PAUSED, instruction = "查询天气",
            controlReason = TaskScreenPolicy.PAUSE_REASON,
            progress = TaskProgress(2, TaskPhase.EXECUTING, "CLICK", privateText))
        val content = NotificationContent.from(paused)
        assertEquals(TaskScreenPolicy.PAUSE_REASON, content.text)
        assertEquals("SeeTouch · 已暂停", content.title)
        assertTrue(content.important)
        assertFalse(content.text.contains(privateText))

        // Similar or user-supplied reasons must retain the existing privacy boundary.
        val modifiedReason = paused.copy(controlReason = TaskScreenPolicy.PAUSE_REASON + privateText)
        assertEquals("查询天气", NotificationContent.from(modifiedReason).text)
        for (mode in listOf(TaskStatus.RUNNING, TaskStatus.WAITING_USER, TaskStatus.TAKEOVER, TaskStatus.STOPPED))
            assertEquals("查询天气", NotificationContent.from(paused.copy(status = mode)).text)
    }
}
