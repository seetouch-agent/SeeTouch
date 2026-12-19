package com.seetouch.app.task

import org.junit.Assert.assertEquals
import org.junit.Test

class SettingsLabelPrivacyTest {
    @Test fun menuDoesNotPoisonLaterTextAndExplicitValuesAreStillMasked() {
        val redactor = CredentialPrivacy()
        assertEquals("Passwords & accounts", redactor.redact("Passwords & accounts"))
        assertEquals("task_settings", redactor.redact("task_settings"))
        redactor.redact("password=s")
        assertEquals("[已隐藏]", redactor.redact("s"))
    }
}
