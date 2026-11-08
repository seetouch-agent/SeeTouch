package com.seetouch.app.task

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class CredentialPrivacyArtifactTest {
    @Test fun storageMaskingDoesNotPoisonLaterRuntimeContactInput() {
        val privacy = CredentialPrivacy()
        val command = """{"action":"TYPE","parameters":{"text":"13800138000 qa@example.com"}}"""
        val stored = JSONObject(privacy.redactArtifactJson(command))
        assertEquals("[已隐藏手机号] [已隐藏邮箱]",
            stored.getJSONObject("parameters").getString("text"))
        assertEquals("13800138000 qa@example.com", privacy.redact("13800138000 qa@example.com"))
        assertEquals("13800138000 qa@example.com",
            JSONObject(privacy.redactJson(command)).getJSONObject("parameters").getString("text"))
    }

    @Test fun storageMaskingPreservesReferencesAndMetricsWhileKeepingCredentialProtection() {
        val original = JSONObject("""{
            "task_id":"13800138000", "event_id":"13900139000",
            "source_screenshot":"/private/qa@example.com/13800138000/step_001.png",
            "used_memory_ids":["13800138000"], "learned_memory_id":"13900139000",
            "finished_at":13800138000, "input_usage":13900139000,
            "note":"13800138000 qa@example.com FieldSecret",
            "nested":{"password":"FieldSecret"},
            "items":["+86 13900139000",{"answer":"qa@example.com"}]
        }""")
        val safe = JSONObject(CredentialPrivacy().redactArtifactJson(original.toString()))
        listOf("task_id", "event_id", "source_screenshot", "learned_memory_id").forEach {
            assertEquals(original.getString(it), safe.getString(it))
        }
        assertEquals("13800138000", safe.getJSONArray("used_memory_ids").getString(0))
        assertEquals(13800138000L, safe.getLong("finished_at"))
        assertEquals(13900139000L, safe.getLong("input_usage"))
        assertEquals("[已隐藏手机号] [已隐藏邮箱] [已隐藏]", safe.getString("note"))
        assertEquals("[已隐藏]", safe.getJSONObject("nested").getString("password"))
        assertEquals("[已隐藏手机号]", safe.getJSONArray("items").getString(0))
        assertEquals("[已隐藏邮箱]", safe.getJSONArray("items").getJSONObject(1).getString("answer"))
        assertTrue(original.getString("note").contains("FieldSecret"))
    }
}
