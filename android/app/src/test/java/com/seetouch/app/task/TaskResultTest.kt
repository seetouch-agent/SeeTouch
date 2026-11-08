package com.seetouch.app.task

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class TaskResultTest {
    @Test fun persistentTargetPageLoadFailureHasAnExplicitActionableResult() {
        val result = TaskResult.fromRunner("{\"completed\":false,\"reason_code\":\"target_app_load_failed\"}",
            "task_load_failure", "打开页面", 2, 3.0)
        assertEquals(FailureReason.TARGET_APP_LOAD_FAILED, result.reason)
        assertEquals("目标页面加载失败", result.reason!!.title)
        assertTrue(result.reason!!.suggestion.contains("检查网络"))
        assertEquals(FailureReason.TARGET_APP_LOAD_FAILED, TaskResult.fromJson(result.toJson()).reason)
    }
    @Test fun interruptedConfigurationRestartRemainsRecoverableThroughResultSerialization() {
        val result = TaskResult.fromRunner("{\"status\":\"INTERRUPTED\",\"reason_code\":\"process_interrupted\"}",
            "task_restart", "任务", 2, 1.0)
        assertEquals(TaskStatus.INTERRUPTED, result.status)
        assertEquals(FailureReason.PROCESS_INTERRUPTED, result.reason)
        assertEquals(TaskStatus.INTERRUPTED, TaskResult.fromJson(result.toJson()).status)
        assertEquals("已中断，可恢复", result.statusLabel)
    @Test fun safetyPolicyFailuresAreNotReportedAsDeviceErrors() {
        assertEquals(FailureReason.TASK_PROHIBITED, FailureReason.classify("policy_prohibited_task"))
        assertEquals(FailureReason.BLACKLISTED_APP, FailureReason.classify("policy_blocked_app"))
        val result = TaskResult.fromRunner("""{"completed":false,"reason_code":"task_prohibited"}""",
            "policy", "测试", 0, 0.0)
        assertEquals(FailureReason.TASK_PROHIBITED, result.reason)
    }
    @Test fun deniedAndExpiredConfirmationAreTerminationsAndOldResultsRemainReadable() {
        for (code in listOf("user_denied", "confirmation_timeout")) {
            val result = TaskResult.fromRunner(JSONObject().put("completed", false)
                .put("reason_code", code).toString(), "task_denied", "发送测试", 1, 1.0)
            assertEquals(TaskStatus.STOPPED, result.status)
            assertEquals(FailureReason.USER_DENIED, result.reason)
            val old = result.toJson().put("status", "ABORTED")
            assertEquals(TaskStatus.STOPPED, TaskResult.fromJson(old).status)
        }
        assertEquals(FailureReason.USER_DENIED, FailureReason.classify("confirmation_timeout"))
        assertEquals(FailureReason.TIMEOUT, FailureReason.classify("request_timeout"))
    }
    @Test fun incompleteHistoryDoesNotChangeTheTaskOutcome() {
        val result = TaskResult.fromRunner("""{"completed":true,"history_status":"partial",
            "history_error":"history_database_write_failed"}""", "task_history", "任务", 1, 1.0)
        assertEquals(TaskStatus.COMPLETED, result.status)
        assertEquals("partial", result.historyStatus)
        assertEquals(result, TaskResult.fromJson(result.toJson()))
    }
    @Test fun eachRequiredFailureReasonProducesAReadableCauseAndSuggestion() {
        for (reason in FailureReason.entries) {
            val result = TaskResult.fromRunner(JSONObject().put("completed", false)
                .put("reason_code", reason.name.lowercase()).toString(), "task_test", "任务", 2, 4.0)
            assertEquals(reason, result.reason)
            assertTrue(result.reason!!.title.isNotBlank())
            assertTrue(result.reason!!.suggestion.isNotBlank())
            assertNotEquals(TaskStatus.COMPLETED, result.status)
        }
    }
    @Test fun answerUsageAndSourceSurvivePersistenceRoundTrip() {
        val result = TaskResult.fromRunner("""{"task_id":"task_answer","completed":true,
            "total_steps":3,"elapsed_seconds":4.5,"tokens":{"input":100,"output":40},
            "answer":"明天晴","answer_source_step":2,"answer_screenshot":"/private/runs/task/step_002.png",
            "used_memory_ids":["memory_1"],"learned_memory_id":"learned_1","learning_status":"saved",
            "memory_suggestions":[{"category":"preference","name":"天气","content":"显示温度"}]}""",
            "fallback", "查天气", 0, 0.0)
        assertEquals(result, TaskResult.fromJson(result.toJson()))
        assertEquals("明天晴", result.answer)
        assertEquals(2, result.sourceStep)
        assertEquals(100L, result.inputUsage)
        assertTrue(result.speechText.contains("明天晴"))
        assertEquals(listOf("memory_1"), result.usedMemoryIds)
        assertEquals("learned_1", result.learnedMemoryId)
        assertEquals("saved", result.learningStatus)
    }
    @Test fun userStopCannotBeOverwrittenByALateModelSuccess() {
        val result = TaskResult.fromRunner("""{"completed":true}""", "task_stop", "任务", 3, 1.0, true)
        assertEquals(TaskStatus.STOPPED, result.status)
        assertEquals(FailureReason.USER_STOPPED, result.reason)
    }
    @Test fun rawExceptionsAreNotShownAsResultMessages() {
        val result = TaskResult.fromRunner("""{"status":"error","detail":"reasoning_failed quota private-key-secret"}""",
            "task_error", "任务", 0, 1.0)
        assertEquals(FailureReason.QUOTA, result.reason)
        assertFalse(result.toJson().toString().contains("private-key-secret"))
    }
}
