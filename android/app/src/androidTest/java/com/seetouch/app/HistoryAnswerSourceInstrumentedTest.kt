package com.seetouch.app

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.seetouch.app.history.HistoryDetail
import com.seetouch.app.history.HistoryImageFiles
import com.seetouch.app.task.TaskResult
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.nio.file.Files

/** F-06. Exercise the real result serializer, Chaquopy bridge and Android image resolver.
 * All data, including the SQLite index, lives in a fresh, isolated cache directory.
 */
@RunWith(AndroidJUnit4::class)
class HistoryAnswerSourceInstrumentedTest {
    @Test fun rejectsLinkedArtifactsWithoutDeletingTheirTargets() {
        // These cases are skipped on Windows hosts without symlink privileges.
        val cache = InstrumentationRegistry.getInstrumentation().targetContext.cacheDir
        val fixture = Files.createTempDirectory(cache.toPath(), "history-links-").toFile()
        val runs = File(fixture, "runs")
        val dir = File(runs, "example")
        val imageLink = File(dir, "step_001.png")
        val internalLink = File(dir, "alias.png")
        val runLink = File(runs, "linked")
        try {
            val py = Python.getInstance()
            val json = py.getModule("json")
            val store = py.getModule("seetouch.history").callAttr("HistoryStore", runs.absolutePath)
            store.callAttr("start_task", "example", "核对任务图片", json.callAttr("loads", "{}"), 1000)
            store.callAttr("finish_task", "example", json.callAttr("loads", """{"completed":true,"finished_at":1005}"""))
            check(dir.isDirectory || dir.mkdirs())
            val outside = File(fixture, "outside.png").apply { writeText("keep") }
            val inside = File(dir, "original.png").apply { writeText("fixture") }
            Files.createSymbolicLink(imageLink.toPath(), outside.toPath())
            Files.createSymbolicLink(internalLink.toPath(), inside.toPath())
            Files.createSymbolicLink(runLink.toPath(), dir.toPath())
            assertNull(HistoryImageFiles.resolve(fixture, "example", imageLink.absolutePath))
            assertNull(HistoryImageFiles.resolve(fixture, "example", internalLink.absolutePath))
            assertNull(HistoryImageFiles.resolve(fixture, "linked", File(runLink, "original.png").absolutePath))
            val failure = runCatching {
                store.callAttr("add_screenshot", "example", 1, 0, imageLink.absolutePath)
            }.exceptionOrNull()
            assertTrue(failure.toString(), failure is com.chaquo.python.PyException &&
                (failure.message.orEmpty().contains("Symbolic") || failure.message.orEmpty().contains("escapes")))
            val result = store.callAttr("delete_task", "example")
            assertFalse(result.callAttr("__getitem__", "ok").toBoolean())
            assertEquals("keep", outside.readText())
            val detail = store.callAttr("get_detail", "example")
            assertNotNull(detail.callAttr("__getitem__", "task"))
        } finally {
            for (link in listOf(runLink, internalLink, imageLink)) Files.deleteIfExists(link.toPath())
            fixture.deleteRecursively()
        }
    }

    @Test fun reopensExactWeatherImageButNotAnotherRetryAfterRemoval() {
        val cache = InstrumentationRegistry.getInstrumentation().targetContext.cacheDir
        val fixture = Files.createTempDirectory(cache.toPath(), "history-r27-").toFile()
        val alias = File(fixture, "context")
        try {
            val storage = File(fixture, "files").apply { check(mkdir()) }
            Files.createSymbolicLink(alias.toPath(), storage.toPath())
            val id = "weather"
            val run = File(alias, "runs/$id").apply { check(mkdirs()) }
            fun png(name: String, color: Int): File {
                val file = File(run, name)
                val bitmap = Bitmap.createBitmap(8, 8, Bitmap.Config.ARGB_8888)
                bitmap.eraseColor(color)
                file.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) }
                bitmap.recycle()
                return file
            }
            val first = png("step_003.png", Color.RED)
            val used = png("step_003_retry_1.png", Color.BLUE)
            val summary = JSONObject().put("task_id", id).put("completed", true)
                .put("answer", "上海阴").put("answer_source_step", 3)
                .put("answer_screenshot", used.absolutePath).toString()
            val instant = TaskResult.fromRunner(summary, id, "查看今天上海的天气", 3, 1.0)
            assertEquals(used.absolutePath, instant.sourceScreenshot)
            File(run, "summary.json").writeText(summary)
            File(run, "trace.jsonl").writeText(JSONObject().put("step", 3)
                .put("screenshot", used.absolutePath).toString() + "\n")
            val results = File(alias, "results").apply { check(mkdir()) }
            File(results, "$id.json").writeText(instant.toJson().toString())

            val bridge = Python.getInstance().getModule("seetouchapp.history_entry")
            fun detail(): HistoryDetail {
                val request = JSONObject().put("task_id", id).put("action", "detail")
                val reply = JSONObject(bridge.callAttr("handle", alias.absolutePath,
                    fixture.absolutePath, request.toString()).toString())
                assertTrue(reply.optBoolean("ok"))
                return HistoryDetail.fromJson(reply.getJSONObject("data"))
            }
            repeat(2) {
                val task = detail().task
                assertEquals(instant.answer, task.answer)
                assertEquals(instant.sourceStep, task.sourceStep)
                val image = checkNotNull(HistoryImageFiles.resolve(alias, id, task.sourceScreenshot))
                assertEquals(used.canonicalFile, image.canonicalFile)
                val bitmap = checkNotNull(BitmapFactory.decodeFile(image.absolutePath))
                assertEquals(Color.BLUE, bitmap.getPixel(0, 0))
                bitmap.recycle()
            }
            // Older results lack source fields. Reindexing must not replace
            // the already identified screenshot with a different attempt.
            val partial = instant.toJson().apply { remove("source_step"); remove("source_screenshot") }
            File(results, "$id.json").writeText(partial.toString())
            File(run, "summary.json").writeText(JSONObject(summary)
                .put("answer_screenshot", first.absolutePath).toString())
            val retained = checkNotNull(HistoryImageFiles.resolve(alias, id, detail().task.sourceScreenshot))
            assertEquals(used.canonicalFile, retained.canonicalFile)
            assertTrue(used.delete())
            assertTrue(first.isFile)
            assertNull(detail().task.sourceScreenshot)
        } finally {
            Files.deleteIfExists(alias.toPath())
            fixture.deleteRecursively()
        }
    }
}
