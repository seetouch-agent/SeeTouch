package com.seetouch.app

import android.app.UiAutomation
import android.content.ComponentName
import android.content.Intent
import android.util.Log
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.chaquo.python.Python
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.task.TaskController
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import org.junit.runner.RunWith
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Actual AccessibilityService + DeviceBridge + Python Runner; model is a stub. */
@RunWith(AndroidJUnit4::class)
class PasswordProtectionInstrumentedTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private fun shell(command: String): String = automation.executeShellCommand(command)
        .use { descriptor -> android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor)
            .bufferedReader().readText().trim() }

    private fun await(message: String, predicate: () -> Boolean) {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20)
        while (System.nanoTime() < deadline) {
            if (predicate()) return
            Thread.sleep(100)
        }
        fail(message)
    }

    private fun show(mode: String) {
        instrumentation.context.startActivity(Intent().apply {
            component = ComponentName(instrumentation.context.packageName, "com.seetouch.fixture.PasswordFixtureActivity")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            putExtra("mode", mode)
        })
        await("fixture window not ready: $mode") {
            val service = SeeTouchAccessibilityService.instance
            service?.currentPackage() == instrumentation.context.packageName &&
                when (mode) {
                    "biometric-menu" -> service.uiNodes().any { it.contains("生物识别和密码") }
                    "biometric-prompt" -> service.uiNodes().any { it.contains("请使用指纹验证身份") }
                    else -> service.screenSafety().status == if (mode == "normal") "clear" else "sensitive"
                }
        }
    }

    @Before fun normalPage() { show("normal") }

    @Test fun genuineTextPasswordMetadataIsMasked() {
        show("password")
        val service = SeeTouchAccessibilityService.instance!!
        assertEquals("sensitive", service.screenSafety().status)
        val rows = service.uiNodes()
        assertTrue(rows.any { it.substringAfterLast('\t').contains("password") })
        assertFalse(rows.joinToString().contains("fixture-canary"))
        assertTrue(runCatching { service.setTextOnFocused("should-not-be-entered") }.isFailure)
    }

    @Test fun numericAndVisiblePasswordAreProtected() {
        for (mode in listOf("numeric", "visible")) {
            show(mode)
            assertEquals("sensitive", SeeTouchAccessibilityService.instance!!.screenSafety().status)
            assertFalse(SeeTouchAccessibilityService.instance!!.uiNodes().joinToString().contains("fixture-canary"))
        }
    }

    @Test fun biometricMenuProceedsButExplicitChallengeBlocksRunner() {
        show("biometric-menu")
        assertEquals("clear", SeeTouchAccessibilityService.instance!!.screenSafety().status)
        val menu = probe("remain")
        assertTrue(menu.getBoolean("completed"))
        assertEquals(0, menu.getInt("takeovers"))
        assertEquals(1, menu.getInt("predictions"))

        show("biometric-prompt")
        assertEquals("需要用户完成生物识别", SeeTouchAccessibilityService.instance!!.screenSafety().reason)
        val prompt = probe("remain")
        assertEquals("user_stopped", prompt.getString("aborted"))
        assertEquals(2, prompt.getInt("takeovers"))
        assertEquals(0, prompt.getInt("captures"))
        assertEquals(0, prompt.getInt("predictions"))
    }

    @Test fun ordinarySearchRemainsUsableAndMeasuresInspectionLatency() {
        val service = SeeTouchAccessibilityService.instance!!
        val timings = (1..10).map {
            val start = System.nanoTime()
            assertEquals("clear", service.screenSafety().status)
            (System.nanoTime() - start) / 1_000_000.0
        }.sorted()
        assertTrue(service.setTextOnFocused("ordinary search"))
        assertEquals("ordinary search", service.focusedText())
        Log.i("SEETOUCH_PASSWORD_TEST", "scan_ms_n=10 p50=${timings[4]} max=${timings.last()}")
    }

    @Test fun visibleSearchHintIsNotInputAndTypeReplacesValue() {
        val service = SeeTouchAccessibilityService.instance!!
        fun field() = service.uiNodes().map { it.split('\t') }.singleOrNull {
            it.size == 9 && it[3] == "EditText" && "focus" in it[8].split(',')
        }
        assertTrue(service.setTextOnFocused(""))
        await("empty field should expose Search as a hint") {
            val row = field()
            row != null && row[0] == "Search" && "hint" in row[8].split(',') && service.focusedText() == ""
        }
        assertTrue(service.setTextOnFocused("Search"))
        await("actual text identical to the hint must remain readable") {
            val row = field()
            row != null && row[0] == "Search" && "hint" !in row[8].split(',') && service.focusedText() == "Search"
        }
        assertTrue(service.setTextOnFocused("英伟达"))
        await("the replacement should be the entire field value") { service.focusedText() == "英伟达" }
    }

    private fun probe(mode: String): JSONObject {
        val root = File(instrumentation.targetContext.cacheDir, "password-probe-${System.nanoTime()}")
        root.mkdirs()
        val python = Python.getInstance()
        val globals = python.getModule("builtins").callAttr("dict")
        globals.callAttr("__setitem__", "probe_root", root.absolutePath)
        globals.callAttr("__setitem__", "probe_mode", mode)
        val code = instrumentation.context.assets.open("password_safety_probe.py").bufferedReader().use { it.readText() }
        val executor = Executors.newSingleThreadExecutor()
        val future = executor.submit<JSONObject> {
            python.getModule("builtins").callAttr("exec", code, globals)
            JSONObject(globals.callAttr("__getitem__", "probe_result").toString())
        }
        try {
            if (mode == "recover") {
                await("takeover was not requested") { File(root, "waiting").exists() }
                assertFalse(File(root, "runs").walkTopDown().any { it.extension == "png" })
                show("normal")
                File(root, "continue").writeText("continue")
            }
            return future.get(35, TimeUnit.SECONDS)
        } finally { executor.shutdownNow() }
    }

    @Test fun runnerRemainsBlockedWhenResumedOnPasswordPage() {
        show("password")
        val result = probe("remain")
        assertEquals("user_stopped", result.getString("aborted"))
        assertEquals(2, result.getInt("takeovers"))
        assertEquals(0, result.getInt("captures"))
        assertEquals(0, result.getInt("predictions"))
    }

    @Test fun runnerReobservesAfterManualReturnToOrdinaryPage() {
        show("password")
        val result = probe("recover")
        assertTrue(result.getBoolean("completed"))
        assertEquals(1, result.getInt("takeovers"))
        assertEquals(1, result.getInt("captures"))
        assertEquals(1, result.getInt("predictions"))
        assertTrue(result.getBoolean("trace_safe"))
    }

    @Test fun activeTaskCannotBypassNativeDeviceGates() {
        val result = nativeProbe(false)
        assertEquals(8, result.getInt("blocked"))
        assertEquals(0, result.getInt("allowed"))
    }

    @Test fun initialHomeCanLeaveSeeTouchWithoutPermittingCaptureOrInput() {
        val result = nativeProbe(true)
        assertEquals(0, result.getInt("blocked"))
        assertEquals(1, result.getInt("allowed"))
    }

    private fun nativeProbe(home: Boolean): JSONObject {
        if (home) {
            instrumentation.targetContext.startActivity(Intent().apply {
                component = ComponentName(instrumentation.targetContext.packageName, "com.seetouch.app.ui.MainActivity")
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            })
            await("SeeTouch window not ready") {
                SeeTouchAccessibilityService.instance?.currentPackage() == instrumentation.targetContext.packageName
            }
        } else show("password")
        val python = Python.getInstance()
        val globals = python.getModule("builtins").callAttr("dict")
        globals.callAttr("__setitem__", "native_probe_mode", if (home) "home" else "blocked")
        val code = instrumentation.context.assets.open("password_native_gate_probe.py")
            .bufferedReader().use { it.readText() }
        python.getModule("builtins").callAttr("exec", code, globals)
        val executor = Executors.newSingleThreadExecutor()
        try {
            executor.submit { TaskController.executeBlocking("安全入口测试", "{\"max_steps\":1}") }
                .get(30, TimeUnit.SECONDS)
            return JSONObject(globals.callAttr("__getitem__", "gate_result").toString())
        } finally {
            python.getModule("builtins").callAttr("exec", "entry.run_task = original_entry", globals)
            executor.shutdownNow()
        }
    }

    companion object {
        private lateinit var automation: UiAutomation
        private var originalServices = ""
        private var originalEnabled = ""
        private fun command(value: String): String = automation.executeShellCommand(value)
            .use { descriptor -> android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor)
                .bufferedReader().readText().trim() }
        @BeforeClass @JvmStatic fun enableService() {
            automation = InstrumentationRegistry.getInstrumentation().getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
            originalServices = command("settings get secure enabled_accessibility_services")
            originalEnabled = command("settings get secure accessibility_enabled")
            val component = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"
            val services = originalServices.takeUnless { it == "null" || it.isBlank() }
                ?.split(':')?.plus(component)?.distinct()?.joinToString(":") ?: component
            command("settings put secure enabled_accessibility_services $services")
            command("settings put secure accessibility_enabled 1")
        }
        @AfterClass @JvmStatic fun restoreSettings() {
            if (originalServices == "null") command("settings delete secure enabled_accessibility_services")
            else command("settings put secure enabled_accessibility_services $originalServices")
            if (originalEnabled == "null") command("settings delete secure accessibility_enabled")
            else command("settings put secure accessibility_enabled $originalEnabled")
        }
    }
}
