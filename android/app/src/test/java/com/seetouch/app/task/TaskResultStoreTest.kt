package com.seetouch.app.task

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class TaskResultStoreTest {
    @get:Rule val temporary = TemporaryFolder()
    private fun result() = TaskResult("task_local", "查询当前页面", TaskStatus.COMPLETED,
        null, 2, 3.0, 100, 30, "查询答案", 2, "/private/runs/task_local/step_002.png")
    @Test fun resultCanBeReopenedAfterTheControllerHasBeenRecreated() {
        val directory = temporary.newFolder("results")
        val original = result()
        TaskResultStore(directory).save(original)
        val reopened = TaskResultStore(directory)
        assertEquals(original, reopened.latest())
        assertEquals("查询答案", reopened.load("task_local")!!.answer)
    }
    @Test fun feedbackIsEditableAndDoesNotChangeTheOriginalResult() {
        val store = TaskResultStore(temporary.newFolder("feedback"))
        val original = result()
        store.save(original)
        store.saveFeedback(original.taskId, true, "第一次评价")
        store.saveFeedback(original.taskId, false, "修改后的评价")
        assertFalse(store.feedback(original.taskId)!!.getBoolean("positive"))
        assertEquals("修改后的评价", store.feedback(original.taskId)!!.getString("comment"))
        assertEquals(original, store.load(original.taskId))
    }
    @Test fun untrustedResultIdentifierCannotEscapePrivateStorage() {
        val store = TaskResultStore(temporary.newFolder("safe"))
        assertNull(store.load("../elsewhere"))
        try { store.saveFeedback("../elsewhere", true, "text"); fail("invalid id") }
        catch (_: IllegalArgumentException) { }
    }
    @Test fun contactTextIsMaskedOnDiskAndAfterReopenWithoutChangingTheLiveResult() {
        val directory = temporary.newFolder("contacts")
        val original = result().copy(taskId = "13800138000",
            instruction = "给13800138000发送邮箱qa@example.com",
            answer = "联系电话+86 13800138000，邮箱qa@example.com",
            sourceScreenshot = "/private/qa@example.com/runs/13800138000/step_002.png",
            usedMemoryIds = listOf("13800138000"), learnedMemoryId = "13900139000")
        TaskResultStore(directory).save(original)
        val raw = org.json.JSONObject(java.io.File(directory, "${original.taskId}.json").readText())
        assertFalse(raw.getString("instruction").contains("13800138000"))
        assertFalse(raw.getString("answer").contains("qa@example.com"))
        assertTrue(raw.getString("answer").contains("[已隐藏手机号]"))
        assertEquals(original.taskId, raw.getString("task_id"))
        assertEquals(original.sourceScreenshot, raw.getString("source_screenshot"))
        val reopened = TaskResultStore(directory)
        val loaded = reopened.latest()!!
        assertEquals(original.taskId, loaded.taskId)
        assertEquals(original.sourceScreenshot, loaded.sourceScreenshot)
        assertEquals(original.usedMemoryIds, loaded.usedMemoryIds)
        assertEquals(original.learnedMemoryId, loaded.learnedMemoryId)
        assertFalse(loaded.instruction.contains("qa@example.com"))
        assertFalse(loaded.answer.contains("13800138000"))
        assertEquals("给13800138000发送邮箱qa@example.com", original.instruction)
        assertEquals("联系电话+86 13800138000，邮箱qa@example.com", original.answer)
    }
    @Test fun feedbackUsesTheSameStorageOnlyContactPolicy() {
        val directory = temporary.newFolder("contact-feedback")
        val store = TaskResultStore(directory)
        val original = result().copy(taskId = "13800138000")
        store.save(original)
        store.saveFeedback(original.taskId, true, "联系13800138000或qa@example.com")
        val text = java.io.File(directory, "${original.taskId}_feedback.json").readText()
        val feedback = TaskResultStore(directory).feedback(original.taskId)!!
        assertEquals(original.taskId, feedback.getString("task_id"))
        assertTrue(feedback.getBoolean("positive"))
        assertEquals("联系[已隐藏手机号]或[已隐藏邮箱]", feedback.getString("comment"))
        assertFalse(text.contains("qa@example.com"))
    }
}
