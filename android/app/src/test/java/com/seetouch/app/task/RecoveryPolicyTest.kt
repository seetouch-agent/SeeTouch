package com.seetouch.app.task

import org.junit.Assert.*
import org.junit.Test

class RecoveryPolicyTest {
    @Test fun multipleIndependentInterruptionsRemainVisibleUntilEachConditionClears() {
        val policy = RecoveryPolicy()
        val issues = policy.evaluate(RecoverySignals(locked = true, callActive = true,
            networkAvailable = false, batteryPercent = 15))
        assertEquals(setOf("screen_locked", "phone_call", "network_unavailable", "battery_low"), issues.map { it.category }.toSet())
        assertEquals(listOf("network_unavailable"), policy.evaluate(RecoverySignals(networkAvailable = false)).map { it.category })
        assertTrue(policy.evaluate(RecoverySignals()).isEmpty())
    }

    @Test fun inaccessibleServiceRequiresConsecutiveFailuresAndReconnectResetsTheCounter() {
        val policy = RecoveryPolicy()
        repeat(2) { assertTrue(policy.evaluate(RecoverySignals(accessibilityReady = false)).isEmpty()) }
        assertEquals("accessibility_unavailable", policy.evaluate(RecoverySignals(accessibilityReady = false)).single().category)
        assertTrue(policy.evaluate(RecoverySignals()).isEmpty())
        repeat(2) { assertTrue(policy.evaluate(RecoverySignals(accessibilityReady = false)).isEmpty()) }
        assertEquals("accessibility_unavailable", policy.evaluate(RecoverySignals(accessibilityReady = false)).single().category)
    }

    @Test fun lowBatteryBoundaryAndChargingPermitSafeExplicitRecovery() {
        val policy = RecoveryPolicy()
        assertTrue(policy.evaluate(RecoverySignals(batteryPercent = 16)).isEmpty())
        assertEquals("battery_low", policy.evaluate(RecoverySignals(batteryPercent = 15)).single().category)
        assertTrue(policy.evaluate(RecoverySignals(batteryPercent = 1, charging = true)).isEmpty())
        assertTrue(policy.evaluate(RecoverySignals(batteryPercent = -1)).isEmpty())
    }

    @Test fun noninteractiveDisplayBlocksEvenBeforeLockFlagArrives() {
        assertEquals("screen_locked", RecoveryPolicy().evaluate(RecoverySignals(interactive = false)).single().category)
    }

    @Test fun backgroundUserAndKnownInterruptingWindowsArePausedButNormalNavigationIsAllowed() {
        assertEquals("user_switched", RecoveryPolicy().evaluate(RecoverySignals(userForeground = false)).single().category)
        assertEquals("alarm", SystemWindowPolicy.issue("com.android.deskclock", "AlarmAlertFullScreen")?.category)
        assertEquals("phone_call", SystemWindowPolicy.issue("com.android.incallui", "InCallActivity")?.category)
        assertEquals("target_app_error", SystemWindowPolicy.issue("android", "android.app.AppErrorDialog")?.category)
        assertNull(SystemWindowPolicy.issue("com.android.deskclock", "AlarmEditActivity"))
        assertNull(SystemWindowPolicy.issue("com.android.settings", "SettingsActivity"))
    }
}
