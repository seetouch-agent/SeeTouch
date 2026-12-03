package com.seetouch.app.task

import org.junit.Assert.*
import org.junit.Test
import org.json.JSONObject

class MemberCSafetyTest {
    @Test fun structuredRepeatWarningReachesTheActualCardAndOverlayDisplayText() {
        val warning = "此前已执行过类似操作，请先检查是否已经发送"
        val pending = PendingConfirmation.fromRequest(JSONObject()
            .put("description", "发送消息").put("repeat_warning", warning)
            .put("repeated_sensitive_action", true).toString())
        val state = TaskUiState(status = TaskStatus.RUNNING, workerActive = true, pendingConfirmation = pending)
        // Compose renders pending.message; the native overlay renders this
        // shared display.detail. Both must retain the structured Guard warning.
        assertTrue(pending.message.contains(warning))
        assertTrue(TaskProgressDisplay.from(state).detail.contains(warning))
        assertTrue(TaskProgressDisplay.from(state).confirmation!!.message.contains(warning))
        assertTrue(NotificationContent.from(state).text.contains("此前"))
    }

    @Test fun duplicateFlagWithoutTextStillWarnsButNullWarningDoesNotLeakAsText() {
        val duplicate = PendingConfirmation.fromRequest("""{"description":"提交订单","repeated_sensitive_action":true,"repeat_warning":null}""")
        assertTrue(duplicate.message.contains("此前已执行过类似操作"))
        val ordinary = PendingConfirmation.fromRequest("""{"description":"发送一次","repeated_sensitive_action":false,"repeat_warning":null}""")
        assertEquals("发送一次", ordinary.message)
        assertFalse(ordinary.message.contains("null"))
    }
    @Test fun timeoutConfigurationUsesSrsBounds() {
        assertEquals(60, ConfirmationPolicy.DEFAULT_SECONDS)
        assertEquals(30, ConfirmationPolicy.normalize(10))
        assertEquals(300, ConfirmationPolicy.normalize(600))
        assertEquals(120, ConfirmationPolicy.normalize(120))
    }
    @Test fun oldOrSuspendedConfirmationCannotApprove() {
        assertTrue(ConfirmationPolicy.accepts(7, 7, true))
        assertFalse(ConfirmationPolicy.accepts(6, 7, true))
        assertFalse(ConfirmationPolicy.accepts(7, 7, false))
    }
    @Test fun ownAppAndNotificationControlsCannotBeAutomated() {
        assertTrue(AutomationSurfacePolicy.blocked("com.seetouch.app", "com.seetouch.app"))
        assertTrue(AutomationSurfacePolicy.blocked("com.android.systemui", "com.seetouch.app"))
        assertFalse(AutomationSurfacePolicy.blocked("com.android.settings", "com.seetouch.app"))
    }
    @Test fun approvalHandoffWaitsForAnExternalActiveWindow() {
        val own = "com.seetouch.app"
        for (unready in listOf(null, "", own, "com.android.systemui")) {
            assertFalse(AutomationSurfacePolicy.targetWindowReady(unready, own))
        }
        assertTrue(AutomationSurfacePolicy.targetWindowReady("org.example.calendar", own))
    }
    @Test fun textAndJsonRedactionPreserveStructureAndNumericMetrics() {
        val privacy = CredentialPrivacy("验证码=123456，密码=MySecret")
        val safe = privacy.redactJson("""{"question":"验证码=123456","step":123456,"nested":["MySecret"]}""")
        val parsed = JSONObject(safe)
        assertEquals(123456, parsed.getInt("step"))
        assertFalse(parsed.getString("question").contains("123456"))
        assertFalse(parsed.getJSONArray("nested").getString(0).contains("MySecret"))
    }
    @Test fun notificationDoesNotDiscloseOriginalTaskOrCredential() {
        val content = NotificationContent.from(TaskUiState(instruction = "私密任务，密码=abc123"))
        assertTrue(content.text.contains("私密任务")) // IR-05 permits the redacted instruction summary.
        assertFalse(content.text.contains("abc123"))
    }
    @Test fun structuredCredentialsAreMaskedBeforeEarlierEchoes() {
        val privacy = CredentialPrivacy()
        val safe = JSONObject(privacy.redactJson("""{"echo":"FieldSecret 654321","step":654321,"nested":{"password":"FieldSecret","otp":654321,"is_password":true}}"""))
        assertEquals("[已隐藏] [已隐藏]", safe.getString("echo"))
        assertEquals(654321, safe.getInt("step"))
        assertEquals("[已隐藏]", safe.getJSONObject("nested").getString("password"))
        assertEquals("[已隐藏]", safe.getJSONObject("nested").getString("otp"))
        assertTrue(safe.getJSONObject("nested").getBoolean("is_password"))
    }
}
