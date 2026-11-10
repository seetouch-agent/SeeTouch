package com.seetouch.app

import android.app.UiAutomation
import android.content.ComponentName
import android.content.Intent
import android.os.Build
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.telephony.TelephonyManager
import android.util.Log
import android.Manifest
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.seetouch.app.bridge.DeviceBridge
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.task.RecoveryIssue
import com.seetouch.app.task.SystemInterruptionMonitor
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskStatus
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.Executors
import java.util.concurrent.Future
import java.util.concurrent.TimeUnit

/** Emulator-only native control/lifecycle fixtures. They do not claim OEM/phone acceptance. */
@RunWith(AndroidJUnit4::class)
class SystemRecoveryInstrumentedTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private lateinit var automation: UiAutomation
    private val executor = Executors.newSingleThreadExecutor()
    private var worker: Future<*>? = null
    private var monitor: SystemInterruptionMonitor? = null
    private var globals: com.chaquo.python.PyObject? = null
    private var services = ""
    private var enabled = ""
    private var restoreWifi: String? = null
    private var restoreData: String? = null
    private var batteryOverridden = false

    private fun shell(command: String): String = automation.executeShellCommand(command).use {
        android.os.ParcelFileDescriptor.AutoCloseInputStream(it).bufferedReader().readText().trim()
    }
    private fun await(message: String, seconds: Long = 20, condition: () -> Boolean) {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
        while (System.nanoTime() < deadline) {
            if (condition()) return
            Thread.sleep(50)
        }
        fail(message)
    }

    @Before fun startControlledTask() {
        assumeTrue("These fault fixtures are restricted to ranchu/goldfish emulators",
            Build.HARDWARE.lowercase() in setOf("ranchu", "goldfish") &&
                (Build.FINGERPRINT.contains("sdk", ignoreCase = true) || Build.MODEL.contains("sdk", ignoreCase = true)))
        automation = instrumentation.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        shell("input keyevent 224"); shell("wm dismiss-keyguard")
        services = shell("settings get secure enabled_accessibility_services")
        enabled = shell("settings get secure accessibility_enabled")
        val serviceComponent = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"
        val list = services.takeUnless { it == "null" || it.isBlank() }?.split(':').orEmpty()
        shell("settings put secure enabled_accessibility_services ${(list + serviceComponent).distinct().joinToString(":")}")
        shell("settings put secure accessibility_enabled 1")
        await("accessibility not connected") { SeeTouchAccessibilityService.instance != null }
        instrumentation.context.startActivity(Intent().apply {
            component = ComponentName(instrumentation.context.packageName, "com.seetouch.fixture.PasswordFixtureActivity")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); putExtra("mode", "normal")
        })
        await("ordinary fixture not ready") { SeeTouchAccessibilityService.instance?.screenSafety()?.status == "clear" }
        TaskController.updateSystemIssues(emptyList())
        val python = Python.getInstance()
        val namespace = python.getModule("builtins").callAttr("dict")
        globals = namespace
        val code = instrumentation.context.assets.open("recovery_control_probe.py").bufferedReader().use { it.readText() }
        python.getModule("builtins").callAttr("exec", code, namespace)
        worker = executor.submit { TaskController.executeBlocking("恢复控制测试", "{}") }
        await("worker not running") { TaskController.state.value.status == TaskStatus.RUNNING && TaskController.isRunning }
    }

    @After fun restore() {
        if (!::automation.isInitialized) { executor.shutdownNow(); return }
        instrumentation.runOnMainSync { monitor?.close() }
        restoreNetwork()
        if (batteryOverridden) shell("dumpsys battery reset")
        TaskController.updateSystemIssues(emptyList())
        TaskController.stop()
        worker?.get(20, TimeUnit.SECONDS)
        globals?.let { Python.getInstance().getModule("builtins").callAttr("exec", "recovery_entry.run_task = original_recovery_entry", it) }
        shell("input keyevent 224"); shell("wm dismiss-keyguard")
        if (services == "null") shell("settings delete secure enabled_accessibility_services")
        else shell("settings put secure enabled_accessibility_services $services")
        if (enabled == "null") shell("settings delete secure accessibility_enabled")
        else shell("settings put secure accessibility_enabled $enabled")
        executor.shutdownNow()
    }

    @Test fun eachInterruptionBlocksNativeCaptureAndRequiresAnExplicitContinue() {
        for (category in listOf("phone_call", "network_unavailable", "battery_low", "accessibility_unavailable")) {
            TaskController.updateSystemIssues(listOf(RecoveryIssue(category, "fixture: $category")))
            assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
            assertTrue(runCatching { DeviceBridge.screenshotPng() }.isFailure)
            TaskController.resume()
            assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
            TaskController.updateSystemIssues(emptyList())
            assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
            TaskController.resume()
            assertEquals(TaskStatus.RUNNING, TaskController.state.value.status)
        }
    }

    @Test fun realScreenOffAndWakeDoNotAutomaticallyResume() {
        instrumentation.runOnMainSync {
            monitor = SystemInterruptionMonitor(instrumentation.targetContext, TaskController::updateSystemIssues).also { it.start() }
        }
        shell("input keyevent 223")
        await("screen-off did not pause") { TaskController.state.value.status == TaskStatus.PAUSED && TaskController.state.value.recoveryCategory == "screen_locked" }
        assertTrue(runCatching { DeviceBridge.screenshotPng() }.isFailure)
        shell("input keyevent 224"); shell("wm dismiss-keyguard")
        Thread.sleep(1200)
        assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
    }

    @Test fun configurationRestartIsInterruptedRatherThanUserStopped() {
        TaskController.pauseForRecovery("model_auth", "fixture authentication failure")
        TaskController.interruptForRestart()
        worker!!.get(20, TimeUnit.SECONDS)
        assertEquals(TaskStatus.INTERRUPTED, TaskController.state.value.result?.status)
        assertFalse(TaskController.isRunning)
    }

    private fun startMonitor() = instrumentation.runOnMainSync {
        monitor = SystemInterruptionMonitor(instrumentation.targetContext, TaskController::updateSystemIssues).also { it.start() }
    }

    private fun online(): Boolean {
        val manager = instrumentation.targetContext.getSystemService(ConnectivityManager::class.java)
        return manager.getNetworkCapabilities(manager.activeNetwork)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
    }

    private fun restoreNetwork() {
        restoreWifi?.let { shell("svc wifi ${if (it == "1" || it == "2") "enable" else "disable"}") }
        restoreData?.let { shell("svc data ${if (it == "1") "enable" else "disable"}") }
        restoreWifi = null; restoreData = null
    }

    @Test fun actualNetworkLossAndRestorationRequireExplicitContinue() {
        assumeTrue("Fixture needs an initially connected emulator network", online())
        restoreWifi = shell("settings get global wifi_on")
        restoreData = shell("settings get global mobile_data")
        startMonitor()
        shell("svc wifi disable"); shell("svc data disable")
        await("network loss did not pause") { TaskController.state.value.status == TaskStatus.PAUSED && TaskController.state.value.recoveryCategory == "network_unavailable" }
        assertTrue(runCatching { DeviceBridge.screenshotPng() }.isFailure)
        restoreNetwork()
        await("network did not restore") { online() }
        Thread.sleep(1200)
        assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
        TaskController.resume()
        assertEquals(TaskStatus.RUNNING, TaskController.state.value.status)
    }

    @Test fun actualLowBatteryBroadcastPausesUntilPowerIsRestoredAndUserContinues() {
        startMonitor()
        batteryOverridden = true
        shell("dumpsys battery unplug"); shell("dumpsys battery set level 10")
        await("low battery did not pause") { TaskController.state.value.status == TaskStatus.PAUSED && TaskController.state.value.recoveryCategory == "battery_low" }
        assertTrue(runCatching { DeviceBridge.screenshotPng() }.isFailure)
        shell("dumpsys battery reset"); batteryOverridden = false
        Thread.sleep(1200)
        assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
        TaskController.resume()
        assertEquals(TaskStatus.RUNNING, TaskController.state.value.status)
    }

    @Test fun actualAccessibilityUnbindAndReconnectDoNotResumeAutomatically() {
        val component = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"
        val current = shell("settings get secure enabled_accessibility_services")
        val other = current.split(':').filter { it != component }.joinToString(":")
        shell("settings put secure enabled_accessibility_services ${other.ifBlank { "null" }}")
        await("accessibility did not unbind") { SeeTouchAccessibilityService.instance == null }
        assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
        assertEquals("accessibility_unavailable", DeviceBridge.recoveryStatus())
        assertTrue(runCatching { DeviceBridge.screenshotPng() }.isFailure)
        shell("settings put secure enabled_accessibility_services $current")
        shell("settings put secure accessibility_enabled 1")
        await("accessibility did not reconnect") { SeeTouchAccessibilityService.instance != null }
        assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
        TaskController.resume()
        assertEquals(TaskStatus.RUNNING, TaskController.state.value.status)
    }

    @Test fun optInRealTelephonyCallbackPausesAndRequiresContinueAfterTheHostCancelsTheCall() {
        assumeTrue("Opt-in host-coordinated GSM fixture; set phone_fault=true",
            InstrumentationRegistry.getArguments().getString("phone_fault") == "true")
        assertEquals("Grant READ_PHONE_STATE on the isolated emulator before this opt-in probe",
            PackageManager.PERMISSION_GRANTED, ContextCompat.checkSelfPermission(instrumentation.targetContext, Manifest.permission.READ_PHONE_STATE))
        startMonitor()
        Log.i("SeeTouchEFixture", "PHONE_READY")
        await("host did not inject a GSM call / real TelephonyCallback did not report it", 60) {
            monitor?.lastCallbackCallState?.let { it != TelephonyManager.CALL_STATE_IDLE } == true &&
                TaskController.state.value.status == TaskStatus.PAUSED && TaskController.state.value.recoveryCategory == "phone_call"
        }
        assertTrue(runCatching { DeviceBridge.screenshotPng() }.isFailure)
        Log.i("SeeTouchEFixture", "PHONE_PAUSED")
        await("host did not cancel the simulated call", 60) { monitor?.lastCallbackCallState == TelephonyManager.CALL_STATE_IDLE }
        Thread.sleep(1200)
        assertEquals(TaskStatus.PAUSED, TaskController.state.value.status)
        instrumentation.context.startActivity(Intent().apply {
            component = ComponentName(instrumentation.context.packageName, "com.seetouch.fixture.PasswordFixtureActivity")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); putExtra("mode", "normal")
        })
        await("ordinary page not restored") { SeeTouchAccessibilityService.instance?.screenSafety()?.status == "clear" }
        TaskController.resume()
        assertEquals(TaskStatus.RUNNING, TaskController.state.value.status)
        Log.i("SeeTouchEFixture", "PHONE_CONTINUED")
    }
}
