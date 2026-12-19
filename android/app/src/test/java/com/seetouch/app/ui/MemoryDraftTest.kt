package com.seetouch.app.ui

import com.seetouch.app.task.AgentMemory
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class MemoryDraftTest {
    @Test fun rejectedSavesOnlyDisplayKnownMessagesAndNeverEchoUserData() {
        val reply = JSONObject().put("ok", false).put("error", "不应显示的输入")
        for ((code, expected) in mapOf("MEMORY_EDIT_CONFLICT" to "已有相同",
            "MEMORY_KEYWORD_LIMIT" to "12", "MEMORY_CAPACITY" to "空间不足")) {
            val ex = assertThrows(AgentMemory.SaveError::class.java) { AgentMemory.checked(reply.put("code", code)) }
            assertTrue(ex.message.orEmpty().contains(expected))
            assertFalse(ex.message.orEmpty().contains("不应显示"))
        }
        val unknown = assertThrows(IllegalStateException::class.java) { AgentMemory.checked(reply.put("code", "OTHER")) }
        assertEquals("记忆操作失败", unknown.message)
        assertSame(reply, AgentMemory.checked(reply.put("ok", true)))
    }

    @Test fun displayedCountAndSavedKeywordsUseTheSameSeparators() {
        val draft = MemoryDraft(" 回家 ", " 步行 ", " 回家、导航,  ，公交\r\n地铁， 骑行\n", emptyList())
        val payload = draft.payload("preference", JSONObject())
        val array = payload.getJSONArray("keywords")
        assertEquals(listOf("回家", "导航", "公交", "地铁", "骑行"), draft.keywords)
        assertEquals(draft.keywords, (0 until array.length()).map { array.getString(it) })
        assertEquals("回家", payload.getString("name"))
        assertFalse(payload.has("id"))
    }

    @Test fun thirteenthKeywordBlocksSaveUntilRemovedWithoutTruncatingLongInput() {
        val words = (1..12).map { "词".repeat(38) + it }
        val input = words.joinToString("，")
        assertTrue(input.length > 400)
        val edited = JSONObject().put("id", "original")
        val invalid = MemoryDraft("地点", "附近", input + "、第十三", words)
        assertFalse(invalid.canSave)
        assertEquals(13, invalid.keywords.size)
        assertTrue(invalid.keywordError.orEmpty().contains("13"))
        assertThrows(IllegalStateException::class.java) { invalid.payload("address", edited) }
        val valid = MemoryDraft("地点", "附近", input, emptyList()).payload("address", edited)
        assertEquals("original", valid.getString("id"))
        assertEquals(words.last(), valid.getJSONArray("keywords").getString(11))
    }

    @Test fun editingOnlyContentPreservesLegacyKeywordsContainingSeparators() {
        val old = listOf("回家、导航", "甲，乙", "phone, plan")
        val draft = MemoryDraft("出行", "新内容", old.joinToString("，"), old)
        assertEquals(old, draft.keywords)
    }

    @Test fun limitsCountUnicodeCodePointsAndNeverSilentlyShortenAField() {
        val name = "家".repeat(79) + "🏡"
        val content = "路".repeat(1799) + "🚲"
        val word = "🚲".repeat(40)
        val valid = MemoryDraft(name, content, word, emptyList()).payload("address", JSONObject())
        assertEquals(name, valid.getString("name"))
        assertEquals(content, valid.getString("content"))
        assertEquals(word, valid.getJSONArray("keywords").getString(0))
        assertFalse(MemoryDraft(name + "甲", content, word, emptyList()).canSave)
        assertFalse(MemoryDraft(name, content + "乙", word, emptyList()).canSave)
        assertFalse(MemoryDraft(name, content, word + "丙", emptyList()).canSave)
    }
}
