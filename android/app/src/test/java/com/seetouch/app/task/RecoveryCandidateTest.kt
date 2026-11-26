package com.seetouch.app.task

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test

class RecoveryCandidateTest {

    @Test fun progressLabelReportsCompletedStepsAndLimit() {
        assertEquals("已完成 5 / 45 步",
            RecoveryCandidate("t", "i", "", 45, currentStep = 5).progressLabel)
        assertEquals("已完成 44 / 45 步",
            RecoveryCandidate("t", "i", "", 45, currentStep = 44).progressLabel)
    }

    @Test fun zeroProgressSaysNothingHasRun() {
        // current_step=0 表示中断发生在第一步之前（例如初始导航失败）。
        assertEquals("尚未执行任何步骤",
            RecoveryCandidate("t", "i", "", 45, currentStep = 0).progressLabel)
    }

    @Test fun recordedReasonWinsOverStatusWording() {
        val candidate = RecoveryCandidate("t", "i", "无障碍服务已断开", 45,
            currentStep = 3, status = "PAUSED")
        assertEquals("无障碍服务已断开", candidate.interruptionLabel)
    }

    @Test fun blankReasonFallsBackToStatusSpecificWording() {
        val cases = mapOf(
            "RUNNING" to "上次运行被系统中断（可能内存不足）",
            "PAUSED" to "上次在暂停状态结束",
            "WAITING_USER" to "上次在等待回答时结束",
            "TAKEOVER" to "上次在等待人工操作时结束",
            "ERROR" to "上次因执行错误结束",
            "INTERRUPTED" to "上次被显式中断",
        )
        for ((status, expected) in cases) {
            assertEquals(status, expected,
                RecoveryCandidate("t", "i", "", 45, status = status).interruptionLabel)
        }
    }

    @Test fun unknownStatusStillProducesReadableText() {
        assertEquals("上次执行未正常结束",
            RecoveryCandidate("t", "i", "", 45, status = "WHATEVER").interruptionLabel)
        assertEquals("上次执行未正常结束",
            RecoveryCandidate("t", "i", "", 45, status = "").interruptionLabel)
    }

    @Test fun pausedTaskIsNotDescribedAsSystemKill() {
        // 暂停过的用户主动结束，不该看到「被系统中断」这种吓人的措辞。
        val paused = RecoveryCandidate("t", "i", "", 45, status = "PAUSED")
        assertEquals("上次在暂停状态结束", paused.interruptionLabel)
    }

    @Test fun fromJsonReadsEveryCheckpointField() {
        val json = JSONObject(
            """{"task_id":"task_1","instruction":"打开设置","reason":"","max_steps":30,
               "current_step":7,"status":"RUNNING","updated_at":1761234567.5}""")
        val candidate = RecoveryCandidate.fromJson(json)
        assertEquals("task_1", candidate.taskId)
        assertEquals("打开设置", candidate.instruction)
        assertEquals(30, candidate.maxSteps)
        assertEquals(7, candidate.currentStep)
        assertEquals("RUNNING", candidate.status)
        assertEquals(1761234567.5, candidate.updatedAt, 0.001)
    }

    @Test fun fromJsonUsesSafeDefaultsForMissingFields() {
        val candidate = RecoveryCandidate.fromJson(JSONObject("""{"task_id":"task_2"}"""))
        assertEquals("task_2", candidate.taskId)
        assertEquals(RecoveryCandidate.DEFAULT_MAX_STEPS, candidate.maxSteps)
        assertEquals(0, candidate.currentStep)
        assertEquals("", candidate.status)
        // 缺 reason 与 status 时仍要给出可读说明，不能是空串。
        assertEquals("上次执行未正常结束", candidate.interruptionLabel)
    }
}
