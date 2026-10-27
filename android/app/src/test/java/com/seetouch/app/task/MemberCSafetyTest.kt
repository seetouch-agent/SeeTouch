package com.seetouch.app.task

import org.junit.Assert.*
import org.junit.Test
import org.json.JSONObject

class MemberCSafetyTest {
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
