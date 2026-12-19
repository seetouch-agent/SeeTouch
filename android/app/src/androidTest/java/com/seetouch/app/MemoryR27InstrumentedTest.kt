package com.seetouch.app

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.seetouch.app.task.AgentMemory
import com.seetouch.app.ui.MemoryDraft
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/** Opt in only on a disposable fixture. Never clear or replace an existing store. */
@RunWith(AndroidJUnit4::class)
class MemoryR27InstrumentedTest {
    @Test fun reloadsCollidingNamesAndRejectsTheThirteenthKeyword() {
        assumeTrue(InstrumentationRegistry.getArguments().getString("r27Fixture") == "empty")
        val dir = InstrumentationRegistry.getInstrumentation().targetContext.filesDir
        assumeTrue(!File(dir, "agent_memory.json").exists() && !File(dir, "agent_memory.tmp").exists())
        runBlocking {
            val keywords = (1..12).map { it.toString().padStart(2, '0') }
            val fields = (141..143).flatMap { listOf("QA$it|11" to "22", "QA$it" to "11|22") }
            for ((name, content) in fields) {
                val draft = MemoryDraft(name, content, keywords.joinToString(","), emptyList())
                AgentMemory.command("save", draft.payload("preference", JSONObject()))
            }
            fun entries(result: JSONObject): List<JSONObject> {
                val array = result.getJSONArray("entries")
                return (0 until array.length()).map { array.getJSONObject(it) }
            }
            val stored = entries(AgentMemory.command("list"))
            assertEquals(fields.sortedBy { it.first }, stored.map {
                it.getString("name") to it.getString("content")
            }.sortedBy { it.first })
            val more = keywords + "13"
            for ((i, saved) in stored.withIndex()) {
                val name = saved.getString("name")
                val content = saved.getString("content")
                val invalid = MemoryDraft(name, content, more.joinToString(listOf(",", "、", "\n")[i % 3]), keywords)
                assertFalse(invalid.canSave)
                assertEquals(13, invalid.keywords.size)
                val payload = JSONObject().put("id", saved.getString("id")).put("name", name)
                    .put("content", content).put("category", "preference").put("keywords", JSONArray(more))
                val failure = runCatching { AgentMemory.command("save", payload) }.exceptionOrNull()
                assertTrue(failure is IllegalStateException)
                // Repeating Add with a blank keyword field is not an explicit edit.
                val duplicate = MemoryDraft(name, content, "", emptyList())
                AgentMemory.command("save", duplicate.payload("preference", JSONObject()))
                AgentMemory.command("confirm_suggestion", JSONObject().put("name", name)
                    .put("content", content).put("category", "preference").put("task_id", "qa-$i"))
            }
            val after = entries(AgentMemory.command("list"))
            assertEquals(stored.map { it.getString("id") }.toSet(), after.map { it.getString("id") }.toSet())
            assertEquals(6, after.size)
            for (entry in after) {
                assertEquals(JSONArray(keywords).toString(), entry.getJSONArray("keywords").toString())
                assertEquals("manual", entry.getString("source"))
            }
            val target = after.first()
            val another = after[1]
            val duplicate = MemoryDraft(target.getString("name"), target.getString("content"), "13", emptyList())
            val collision = runCatching {
                AgentMemory.command("save", duplicate.payload("preference", another))
            }.exceptionOrNull()
            assertTrue(collision is AgentMemory.SaveError && collision.message.orEmpty().contains("已有相同"))
            val overflow = runCatching {
                AgentMemory.command("save", duplicate.payload("preference", JSONObject()))
            }.exceptionOrNull()
            assertTrue(overflow is AgentMemory.SaveError && overflow.message.orEmpty().contains("12"))
            val unchanged = entries(AgentMemory.command("list"))
            assertEquals(after.map { it.toString() }, unchanged.map { it.toString() })
            val edit = MemoryDraft(target.getString("name"), target.getString("content"), "", keywords)
            val edited = entries(AgentMemory.command("save", edit.payload("preference", target)))
            assertEquals(6, edited.size)
            for (entry in edited) {
                val expected = if (entry.getString("id") == target.getString("id")) 0 else 12
                assertEquals(expected, entry.getJSONArray("keywords").length())
            }
        }
    }
}
