package com.seetouch.app

import android.app.UiAutomation
import android.content.ComponentName
import android.content.Intent
import android.os.Build
import android.os.Process
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.history.HistoryClient
import com.seetouch.app.settings.AppSettings
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.concurrent.TimeUnit

/** Host must seed -> force-stop target package -> reopen MainActivity -> verify. */
@RunWith(AndroidJUnit4::class)
class ProcessDeathRecoveryInstrumentedTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context get() = instrumentation.targetContext
    private val fixtureDirectory get() = File(context.filesDir, "member-e-test-fixtures").apply { mkdirs() }
    private val marker get() = File(fixtureDirectory, "process-recovery-seed.json")

    private fun requirePhase(phase: String) {
        assumeTrue("Host-coordinated process fixture requires process_phase=$phase",
            InstrumentationRegistry.getArguments().getString("process_phase") == phase)
        assumeTrue("Process fault fixture is restricted to ranchu/goldfish emulators",
            Build.HARDWARE.lowercase() in setOf("ranchu", "goldfish") &&
                (Build.FINGERPRINT.contains("sdk", true) || Build.MODEL.contains("sdk", true)))
    }

    private fun probe(phase: String, seed: String = "{}"): JSONObject {
        val python = Python.getInstance()
        val globals = python.getModule("builtins").callAttr("dict")
        globals.callAttr("__setitem__", "process_probe_phase", phase)
        globals.callAttr("__setitem__", "process_files_dir", context.filesDir.absolutePath)
        globals.callAttr("__setitem__", "process_seed_json", seed)
        val code = instrumentation.context.assets.open("process_recovery_probe.py").bufferedReader().use { it.readText() }
        python.getModule("builtins").callAttr("exec", code, globals)
        return JSONObject(globals.callAttr("__getitem__", "process_probe_result").toString())
    }

    @Test fun seedActiveCheckpointBeforeHostForceStop() {
        requirePhase("seed")
        val settings = AppSettings(context)
        val originalOnboarding = settings.onboardingComplete
        val result = probe("seed")
        assertTrue(result.getBoolean("seed_active"))
        assertEquals("RUNNING", result.getString("checkpoint_status"))
        result.put("seed_pid", Process.myPid()).put("original_onboarding", originalOnboarding)
        marker.writeText(result.toString(), Charsets.UTF_8)
        // Make the host's ordinary MainActivity restart run its passive startup
        // history reconciliation. No API/model configuration is provided.
        settings.onboardingComplete = true
        Log.i("SeeTouchEFixture", "PROCESS_SEED_READY")
        if (InstrumentationRegistry.getArguments().getString("hold_seed", "true") == "true") {
            // Keep the active Session in this exact Android process until the
            // host force-stops it. The seed instrumentation is expected to be
            // interrupted; only the later verify phase is a passing test.
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(60)
            while (System.nanoTime() < deadline) Thread.sleep(100)
            fail("Host did not force-stop the active seed process within 60 seconds")
        }
    }

    @Test fun verifyCheckpointAfterHostForceStopAndMainActivityRestart() {
        requirePhase("verify")
        assertTrue("Run seed phase before host force-stop/restart", marker.isFile)
        val seed = JSONObject(marker.readText(Charsets.UTF_8))
        assertNotEquals("A real Android process boundary is required", seed.getInt("seed_pid"), Process.myPid())
        val automation = instrumentation.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        fun shell(command: String): String = automation.executeShellCommand(command).use {
            android.os.ParcelFileDescriptor.AutoCloseInputStream(it).bufferedReader().readText().trim()
        }
        val originalServices = shell("settings get secure enabled_accessibility_services")
        val originalEnabled = shell("settings get secure accessibility_enabled")
        try {
            // The same protected D entry used by the startup hint marks orphaned
            // RUNNING as INTERRUPTED. It never starts a device action.
            runBlocking { HistoryClient(context).request("list", JSONObject().put("limit", 1)) }
            val component = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"
            val services = originalServices.takeUnless { it == "null" || it.isBlank() }?.split(':').orEmpty()
            shell("settings put secure enabled_accessibility_services ${(services + component).distinct().joinToString(":")}")
            shell("settings put secure accessibility_enabled 1")
            shell("input keyevent 224"); shell("wm dismiss-keyguard")
            instrumentation.context.startActivity(Intent().apply {
                this.component = ComponentName(instrumentation.context.packageName, "com.seetouch.fixture.PasswordFixtureActivity")
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); putExtra("mode", "normal")
            })
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20)
            while (System.nanoTime() < deadline && SeeTouchAccessibilityService.instance?.screenSafety()?.status != "clear") Thread.sleep(100)
            assertEquals("Ordinary fixture must be ready for real native fresh captures", "clear", SeeTouchAccessibilityService.instance?.screenSafety()?.status)
            val verified = probe("verify", seed.toString())
            assertTrue(verified.getBoolean("listed_by_recovery_entry"))
            assertTrue(verified.getBoolean("source_interrupted"))
            assertTrue(verified.getBoolean("history_and_screenshot_preserved"))
            assertTrue(verified.getBoolean("unknown_inflight_retained"))
            assertTrue(verified.getBoolean("old_approval_invalidated"))
            val counts = verified.getJSONObject("counts")
            assertEquals(2, counts.getInt("captures"))
            assertEquals(0, counts.getInt("actions"))
            assertEquals(1, counts.getInt("new_confirmations"))
            verified.put("seed_pid", seed.getInt("seed_pid")).put("verify_pid", Process.myPid())
            File(fixtureDirectory, "process-recovery-verified.json").writeText(verified.toString(), Charsets.UTF_8)
            Log.i("SeeTouchEFixture", "PROCESS_VERIFY_OK")
        } finally {
            AppSettings(context).onboardingComplete = seed.getBoolean("original_onboarding")
            if (originalServices == "null") shell("settings delete secure enabled_accessibility_services")
            else shell("settings put secure enabled_accessibility_services $originalServices")
            if (originalEnabled == "null") shell("settings delete secure accessibility_enabled")
            else shell("settings put secure accessibility_enabled $originalEnabled")
        }
    }
}
