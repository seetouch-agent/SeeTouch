package com.seetouch.app.history

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeNoException
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.nio.file.Files

class HistoryModelsTest {
    @Test fun redirectConfirmationDoesNotClaimTheTaskEnded() {
        val decision = HistoryEvent.fromJson(JSONObject("""{
            "type":"confirmation","approved":false,"choice":"deny","note":"改为保存草稿"
        }"""))
        assertTrue(decision.body.contains("补充新指示"))
        assertFalse(decision.body.contains("任务已终止"))
        val redirect = HistoryEvent.fromJson(JSONObject("""{
            "type":"confirmation_redirect","note":"改为保存草稿","raw_output":"private-canary"
        }"""))
        assertEquals("已补充新指示", HistoryPresentation.eventLabel(redirect.type))
        assertTrue(redirect.body.contains("改为保存草稿"))
        assertFalse(redirect.body.contains("canary"))
        val interrupted = HistoryPresentation.eventSummary(JSONObject("""{
            "type":"confirmation","approved":false,"choice":"interrupted","note":"尚未发送的草稿"
        }"""))
        assertFalse(interrupted.contains("补充新指示"))
    }

    @Test fun unexpectedForegroundAndUnresolvedTakeoverHaveSpecificSummaries() {
        val unexpected = HistoryEvent.fromJson(JSONObject("""{
            "type":"unexpected_foreground","from":"test.source","to":"test.other","reason":"private-canary"
        }"""))
        val unresolved = HistoryEvent.fromJson(JSONObject("""{
            "type":"takeover_unresolved","count":4,"status":"sensitive","reason":"private-canary"
        }"""))
        assertEquals("前台应用意外变化", HistoryPresentation.eventLabel(unexpected.type))
        assertTrue(unexpected.body.contains("核对目标"))
        assertEquals("多次接管后仍未解决", HistoryPresentation.eventLabel(unresolved.type))
        assertTrue(unresolved.body.contains("自动执行已停止"))
        assertFalse((unexpected.body + unresolved.body).contains("canary"))
    }

    @Test fun legacyHistoryKeepsTheSpecificTakeoverFailure() {
        val task = HistoryTask.fromJson(JSONObject("""{
            "task_id":"old","reason_code":"device_error","terminal_reason":"screen_safety_unresolved"
        }"""))
        assertEquals("screen_safety_unresolved", task.reasonCode)
        assertEquals("多次接管后界面仍未恢复", HistoryPresentation.reason(task.reasonCode))
        val precise = HistoryTask.fromJson(JSONObject("""{
            "task_id":"specific","reason_code":"network_error","terminal_reason":"screen_safety_unresolved"
        }"""))
        assertEquals("network_error", precise.reasonCode)
    }
    @Test fun replayStartsWithTheScreenshotUsedByTheExecutedRetry() {
        val detail = HistoryDetail.fromJson(JSONObject("""{
            "task":{"task_id":"retry_task"},
            "steps":[{"step":1,"action_type":"CLICK","screenshot":"step_001_retry_2.png"}],
            "screenshots":[
                {"step":1,"attempt":0,"path":"step_001.png"},
                {"step":1,"attempt":1,"path":"step_001_retry_1.png"},
                {"step":1,"attempt":2,"path":"step_001_retry_2.png"}
            ]
        }"""))
        assertEquals(2, HistoryPresentation.initialScreenshotIndex(
            detail.steps.single().screenshot, detail.screenshots))
    }

    @Test fun replayKeepsTheReferencedMissingImageInsteadOfShowingAnOlderAttempt() {
        val images = listOf(
            HistoryScreenshot(1, 0, "step_001.png", false),
            HistoryScreenshot(1, 1, "step_001_retry_1.png", true, expired = true),
        )
        assertEquals(1, HistoryPresentation.initialScreenshotIndex("step_001_retry_1.png", images))
        assertEquals(0, HistoryPresentation.initialScreenshotIndex("step_001.png", images))
        assertEquals(0, HistoryPresentation.initialScreenshotIndex(null, images))
        assertEquals(0, HistoryPresentation.initialScreenshotIndex("missing.png", images))
        assertEquals(0, HistoryPresentation.initialScreenshotIndex("step_001.png", emptyList()))
    }

    @Test fun recoveryEventsExplainFreshObservationWithoutDumpingDebugPayload() {
        val restored = HistoryEvent.fromJson(JSONObject("""{"type":"recovery_resumed","raw_output":"private-provider-canary","reason":"raw-debug-canary"}"""))
        assertEquals("恢复执行", HistoryPresentation.eventLabel(restored.type))
        assertTrue(restored.body.contains("重新观察"))
        assertFalse(restored.body.contains("canary"))
        val interrupted = HistoryEvent.fromJson(JSONObject("""{"type":"interrupted","reason":"restart_requested"}"""))
        assertTrue(interrupted.body.contains("恢复点保留"))
        val paused = HistoryEvent.fromJson(JSONObject("""{"type":"recovery_pause","reason":"网络中断，请检查网络后继续","raw_output":"private-provider-canary"}"""))
        assertTrue(paused.body.contains("检查网络"))
        assertFalse(paused.body.contains("canary"))
    }
    @Test fun confirmationHistoryDistinguishesInterruptionFromRejection() {
        val event = HistoryEvent.fromJson(JSONObject("""{
            "type":"confirmation","choice":"interrupted","approved":false,"step":1
        }"""))
        assertTrue(event.body.contains("被系统打断"))
        assertFalse(event.body.contains("任务已终止"))
        val rejected = HistoryEvent.fromJson(JSONObject("""{
            "type":"confirmation","choice":"deny","approved":false
        }"""))
        assertTrue(rejected.body.contains("你未允许"))
        val unavailable = HistoryEvent.fromJson(JSONObject("""{
            "type":"confirmation","choice":"unavailable","approved":false
        }"""))
        assertTrue(unavailable.body.contains("确认功能不可用"))
        assertFalse(unavailable.body.contains("你未允许"))
    }

    @Test fun confirmationFollowUpEventsExplainWhatHappened() {
        val interrupted = HistoryEvent.fromJson(JSONObject("""{"type":"confirmation_interrupted"}"""))
        val reused = HistoryEvent.fromJson(JSONObject("""{"type":"confirmation_reused"}"""))
        val cancelled = HistoryEvent.fromJson(JSONObject("""{"type":"confirmation_invalidated"}"""))
        assertEquals("确认被打断", HistoryPresentation.eventLabel(interrupted.type))
        assertTrue(interrupted.body.contains("被系统打断"))
        assertEquals("复用上次批准", HistoryPresentation.eventLabel(reused.type))
        assertTrue(reused.body.contains("上次批准"))
        assertTrue(cancelled.body.contains("需要重新确认"))
    }

    @get:Rule val temporary = TemporaryFolder()

    @Test fun detailKeepsRetryImagesAndControlEventsWhenAScreenshotIsMissing() {
        val detail = HistoryDetail.fromJson(JSONObject("""{
            "task":{"task_id":"task_1","instruction":"查询","status":"INTERRUPTED","started_at":100,
                "source_screenshot":null,"history_status":"partial","feedback":{"positive":false,"comment":"需要调整"}},
            "steps":[{"step":1,"action_type":"click","execution":{"status":"blocked","dispatched":false,
                "error":"已暂停"},"screenshot":null}],
            "events":[{"sequence":2,"type":"pause","timestamp":103,"step":1,"reason":"用户暂停"}],
            "screenshots":[{"step":1,"attempt":0,"path":"step_001.png","missing":true,"expired":true},
                {"step":1,"attempt":1,"path":"step_001_retry_1.png","missing":false}],
            "warnings":["部分截图已缺失"]} """))
        assertEquals("执行已中断", detail.task.statusLabel)
        assertEquals("partial", detail.task.historyStatus)
        assertNull(detail.task.sourceScreenshot)
        assertEquals(false, detail.task.feedback!!.positive)
        assertEquals(2, detail.screenshots.size)
        assertTrue(detail.screenshots.first().missing)
        assertTrue(detail.screenshots.first().expired)
        assertEquals(1, detail.screenshots.last().attempt)
        assertTrue(detail.steps.single().execution.contains("本步遇到问题"))
        assertTrue(detail.events.single().body.contains("用户暂停"))
        assertEquals("部分截图已缺失", detail.warnings.single())
    }

    @Test fun ordinaryEventSummariesKeepAnswersButNeverDumpModelOutput() {
        val model = HistoryEvent.fromJson(JSONObject("""{"type":"model_decision","raw_output":"secret-model-text",
            "prompt":"private-prompt","reasoning":"private-reasoning","summary":"fake-fallback"}"""))
        assertEquals("已根据当前页面确定下一步操作", model.body)
        assertFalse(model.body.contains("secret"))
        val answer = HistoryEvent.fromJson(JSONObject("""{"type":"user_answer","question":"选哪家？","answer":"最近的一家",
            "raw_output":"must-not-appear"}"""))
        assertTrue(answer.body.contains("最近的一家"))
        assertFalse(answer.body.contains("must-not-appear"))
        val unknown = HistoryEvent.fromJson(JSONObject("""{"type":"unknown_event","reason":"private-debug-text"}"""))
        assertEquals("已保存此运行事件", unknown.body)
        val refused = HistoryPresentation.eventSummary(JSONObject("""{"type":"confirmation","approved":false}"""))
        assertTrue(refused.contains("任务已终止"))
    }

    @Test fun actionMarksAcceptOnlyFiniteNormalizedCoordinates() {
        val click = HistoryActionMarks.from("CLICK", """{"point":[250,750]}""")
        assertEquals(HistoryPoint(0.25f, 0.75f), click.points.single())
        assertFalse(click.swipe)
        val swipe = HistoryActionMarks.from("SCROLL", """{"start_point":[500,800],"end_point":[500,200]}""")
        assertTrue(swipe.swipe)
        assertEquals(2, swipe.points.size)
        assertTrue(HistoryActionMarks.from("CLICK", """{"point":[1001,0]}""").points.isEmpty())
        assertTrue(HistoryActionMarks.from("CLICK", """{"point":["NaN",0]}""").points.isEmpty())
        assertTrue(HistoryActionMarks.from("TYPE", """{"point":[500,500]}""").points.isEmpty())
    }

    @Test fun deletingTheOnlyRecordOnTheLastPageReturnsToThePreviousPage() {
        val page = HistoryPage(emptyList(), total = 41, offset = 40, limit = 20, warnings = emptyList())
        assertEquals(40, page.validOffset)
        assertEquals(20, page.copy(total = 40).validOffset)
        assertEquals(0, page.copy(total = 0).validOffset)
    }

    @Test fun deletingARecordKeepsThePageWhenItStillExists() {
        val page = HistoryPage(emptyList(), total = 42, offset = 20, limit = 20, warnings = emptyList())
        assertEquals(20, page.copy(total = 41).validOffset)
        assertEquals(20, page.copy(total = 21).validOffset)
        assertEquals(0, page.copy(total = 20).validOffset)
        assertEquals(0, page.copy(total = 0, offset = 0).validOffset)
    }

    @Test fun applicationNamesAreOptionalForLegacyHistory() {
        val old = HistoryTask.fromJson(JSONObject("""{"task_id":"old"}"""))
        val current = HistoryTask.fromJson(JSONObject("""{"task_id":"new","apps":["时钟","设置"]}"""))
        assertTrue(old.apps.isEmpty())
        assertEquals(listOf("时钟", "设置"), current.apps)
    }

    @Test fun imageResolverAllowsOnlyRegularImagesFromTheSelectedTask() {
        val files = temporary.newFolder("files")
        val run = File(files, "runs/task_1").apply { mkdirs() }
        val image = File(run, "step_001.png").apply { writeBytes(byteArrayOf(1, 2, 3)) }
        val other = File(files, "runs/task_2/step_001.png").apply { parentFile.mkdirs(); writeBytes(byteArrayOf(1)) }
        assertEquals(image, HistoryImageFiles.resolve(files, "task_1", image.absolutePath))
        assertEquals(image, HistoryImageFiles.resolve(files, "task_1", "step_001.png"))
        assertNull(HistoryImageFiles.resolve(files, "task_1", other.absolutePath))
        assertNull(HistoryImageFiles.resolve(files, "task_1", "../task_2/step_001.png"))
        assertNull(HistoryImageFiles.resolve(files, "../task_1", image.absolutePath))
        assertNull(HistoryImageFiles.resolve(files, "task_1", run.absolutePath))
        assertNull(HistoryImageFiles.resolve(files, "task_1", File(run, "missing.png").absolutePath))
        assertNull(HistoryImageFiles.resolve(files, "task_1", File(run, "config.json").apply { writeText("{}") }.absolutePath))
    }

    @Test fun imageResolverRejectsSymlinksForImagesAndRunDirectories() {
        val files = temporary.newFolder("linked-files")
        val run = File(files, "runs/task_1").apply { mkdirs() }
        val outside = temporary.newFile("outside.png").apply { writeBytes(byteArrayOf(1)) }
        val linkedImage = File(run, "linked.png")
        try { Files.createSymbolicLink(linkedImage.toPath(), outside.toPath()) }
        catch (e: Exception) { assumeNoException("Host cannot create symlinks", e); return }
        assertNull(HistoryImageFiles.resolve(files, "task_1", linkedImage.absolutePath))
        val inside = File(run, "real.png").apply { writeBytes(byteArrayOf(1)) }
        val internalLink = File(run, "internal.png")
        Files.createSymbolicLink(internalLink.toPath(), inside.toPath())
        assertNull(HistoryImageFiles.resolve(files, "task_1", internalLink.absolutePath))
        val linkedRun = File(files, "runs/task_2")
        Files.createSymbolicLink(linkedRun.toPath(), run.toPath())
        assertNull(HistoryImageFiles.resolve(files, "task_2", File(linkedRun, "real.png").absolutePath))
    }
}
