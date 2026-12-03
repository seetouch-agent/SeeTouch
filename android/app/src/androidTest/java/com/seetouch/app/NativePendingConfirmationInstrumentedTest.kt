package com.seetouch.app

import android.app.UiAutomation
import android.content.ComponentName
import android.content.Intent
import android.graphics.Rect
import android.os.Build
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.seetouch.app.bridge.DeviceBridge
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.task.FailureReason
import com.seetouch.app.task.PendingConfirmation
import com.seetouch.app.task.TaskController
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.Executors
import java.util.concurrent.Future
import java.util.concurrent.TimeUnit

/** Actual awaitConfirmation owner + actual native gesture; no fake ExecutionControl. */
@RunWith(AndroidJUnit4::class)
class NativePendingConfirmationInstrumentedTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private lateinit var automation: UiAutomation
    private val executor = Executors.newSingleThreadExecutor()
    private var worker: Future<*>? = null
    private var globals: com.chaquo.python.PyObject? = null
    private var services = ""
    private var enabled = ""
    private var targetX = 0
    private var targetY = 0
    private fun ownerLock(): Any = TaskController::class.java.getDeclaredField("control").apply { isAccessible = true }.get(null)
    private fun liveDetails(): String {
        val state = TaskController.state.value
        val kind = when {
            state.controlReason.contains("离开 SeeTouch") -> "own_surface"
            state.recoveryCategory.isNotBlank() -> state.recoveryCategory
            state.controlReason.isBlank() -> "none"
            else -> "other"
        }
        return "active=${TaskController.isRunning} worker=${state.workerActive} status=${state.status} generation=${state.taskGeneration} pending=${state.pendingConfirmation?.id} reason=$kind"
    }
    private fun shell(command: String): String = automation.executeShellCommand(command).use {
        android.os.ParcelFileDescriptor.AutoCloseInputStream(it).bufferedReader().readText().trim()
    }
    private fun await(message: String, condition: () -> Boolean) {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15)
        while (System.nanoTime() < deadline) { if (condition()) return; Thread.sleep(50) }
        fail(message)
    }
    private fun fixtureNodes(): List<AccessibilityNodeInfo> {
        val found = mutableListOf<AccessibilityNodeInfo>()
        fun walk(node: AccessibilityNodeInfo?, depth: Int) {
            if (node == null || depth > 20 || found.size > 100) return
            found.add(node)
            for (index in 0 until node.childCount) walk(node.getChild(index), depth + 1)
        }
        SeeTouchAccessibilityService.instance?.windows.orEmpty().mapNotNull { it.root }
            .filter { it.packageName?.toString() == instrumentation.context.packageName }
            .forEach { walk(it, 0) }
        return found
    }
    private fun clicks(): Int = fixtureNodes().firstOrNull { it.text?.startsWith("Native click count:") == true }
        ?.text?.toString()?.substringAfter(':')?.trim()?.toIntOrNull() ?: -1

    @Before fun prepareNativeTarget() {
        assumeTrue("Native fault fixture requires an isolated emulator", Build.HARDWARE.lowercase() in setOf("ranchu", "goldfish"))
        automation = instrumentation.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        services = shell("settings get secure enabled_accessibility_services")
        enabled = shell("settings get secure accessibility_enabled")
        val component = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"
        val prior = services.takeUnless { it == "null" || it.isBlank() }?.split(':').orEmpty()
        shell("settings put secure enabled_accessibility_services ${(prior + component).distinct().joinToString(":")}")
        shell("settings put secure accessibility_enabled 1")
        shell("input keyevent 224"); shell("wm dismiss-keyguard")
        instrumentation.context.startActivity(Intent().apply {
            this.component = ComponentName(instrumentation.context.packageName, "com.seetouch.fixture.PendingConfirmationFixtureActivity")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        })
        await("native target not ready") { clicks() == 0 }
        val button = fixtureNodes().first { it.contentDescription?.toString() == "Native pending fixture target" }
        val bounds = Rect(); button.getBoundsInScreen(bounds)
        targetX = bounds.centerX(); targetY = bounds.centerY()
        TaskController.updateSystemIssues(emptyList())
    }

    private fun start(mode: String = "one") {
        val python = Python.getInstance()
        val namespace = python.getModule("builtins").callAttr("dict"); globals = namespace
        namespace.callAttr("__setitem__", "probe_mode", mode)
        namespace.callAttr("__setitem__", "probe_x", targetX)
        namespace.callAttr("__setitem__", "probe_y", targetY)
        val code = """
import json
import seetouchapp.task_entry as entry
from com.seetouch.app.bridge import DeviceBridge
original_entry = entry.run_task
probe_result = '{}'
def native_confirm_probe(instruction, config, step_callback, confirm_callback, progress_callback, control_callback, interaction_callback):
    global probe_result
    DeviceBridge.expectRevision(int(json.loads(str(control_callback.invoke('{}')))['revision']))
    request = json.dumps({'description':'发送消息确认测试','action':'CLICK','parameters':{},'consequences':'合成测试操作',
                          'repeat_warning':'此前已执行过类似操作，请先检查是否已经发送','repeated_sensitive_action':True})
    replies = [json.loads(str(confirm_callback.invoke(request)))]
    if replies[0]['approved']:
        assert DeviceBridge.click(probe_x, probe_y)
        if probe_mode == 'two':
            replies.append(json.loads(str(confirm_callback.invoke(request))))
            if replies[-1]['approved']:
                assert DeviceBridge.click(probe_x, probe_y)
    probe_result = json.dumps({'replies':replies})
    return json.dumps({'completed':bool(replies[-1]['approved']), 'reason_code':None if replies[-1]['approved'] else 'user_denied', 'total_steps':len(replies)})
entry.run_task = native_confirm_probe
""".trimIndent()
        python.getModule("builtins").callAttr("exec", code, namespace)
        val previousGeneration = TaskController.state.value.taskGeneration
        worker = executor.submit { TaskController.executeBlocking("原生确认测试", "{\"confirmation_timeout\":30}") }
        await("real awaitConfirmation did not publish live pending state") {
            val state = TaskController.state.value
            TaskController.isRunning && state.workerActive && state.taskGeneration > previousGeneration && state.pendingConfirmation != null
        }
    }

    private fun pending(): PendingConfirmation = TaskController.state.value.pendingConfirmation
        ?: throw AssertionError("Expected a live confirmation: ${liveDetails()}")
    private fun assertNativeBlockedWhilePending() = synchronized(ownerLock()) {
        // Hold the actual owner monitor, so an asynchronous takeover cannot
        // finish this task and turn this call into a non-active diagnostic.
        val id = pending().id
        assertTrue("Live worker required: ${liveDetails()}", TaskController.isRunning && TaskController.state.value.workerActive)
        val state = JSONObject(TaskController.controlJson())
        assertEquals("running", state.getString("mode"))
        DeviceBridge.expectRevision(state.getLong("revision"))
        val attempt = runCatching { DeviceBridge.click(targetX, targetY) }
        Thread.sleep(150)
        Log.i("SeeTouchEFixture", "PENDING_NATIVE_CHECK dispatched=${attempt.getOrNull()} blocked=${attempt.isFailure} clicks=${clicks()} ${liveDetails()}")
        assertTrue("Owner must still be active at native dispatch: ${liveDetails()}", TaskController.isRunning)
        assertEquals("Same pending must exist at native dispatch: ${liveDetails()}", id, pending().id)
        assertTrue("Actual DeviceBridge.click must fail while real TaskController confirmation is pending", attempt.isFailure)
    }

    @Test fun pendingConfirmationBlocksRealNativeClickThenCurrentApprovalExecutesOnce() {
        start()
        assertNativeBlockedWhilePending()
        assertEquals(0, clicks())
        TaskController.respondToConfirmation(true, pending().id)
        worker!!.get(10, TimeUnit.SECONDS)
        await("approved current native action did not execute") { clicks() == 1 }
        assertTrue(TaskController.state.value.result?.status == com.seetouch.app.task.TaskStatus.COMPLETED)
    }

    @Test fun overlayApprovalReturnsToTheFixtureAndDispatchesExactlyOnce() {
        start()
        val buttonBounds = Rect()
        await("visible overlay approval button not found") {
            val service = SeeTouchAccessibilityService.instance ?: return@await false
            service.windows.asSequence().mapNotNull { it.root }
                .filter { it.packageName?.toString() == "com.seetouch.app" }
                .flatMap { it.findAccessibilityNodeInfosByText("允许本次").orEmpty().asSequence() }
                .firstOrNull { it.isVisibleToUser && it.isClickable && it.text?.toString() == "允许本次" }
                ?.getBoundsInScreen(buttonBounds)
            !buttonBounds.isEmpty
        }
        assertEquals(0, clicks())
        shell("input tap ${buttonBounds.centerX()} ${buttonBounds.centerY()}")
        worker!!.get(10, TimeUnit.SECONDS)
        await("overlay approval did not dispatch to the fixture") { clicks() == 1 }
        assertEquals(com.seetouch.app.task.TaskStatus.COMPLETED, TaskController.state.value.result?.status)
    }

    @Test fun anOldApprovalCannotReleaseTheNextRealPendingConfirmation() {
        start("two")
        val first = pending().id
        TaskController.respondToConfirmation(true, first)
        await("second real confirmation not pending") { TaskController.state.value.pendingConfirmation?.id?.let { it != first } == true }
        await("first approved gesture not observed") { clicks() == 1 }
        val second = pending().id
        TaskController.respondToConfirmation(true, first)
        assertEquals(second, pending().id)
        assertNativeBlockedWhilePending()
        assertEquals(1, clicks())
        TaskController.respondToConfirmation(false, second)
        worker!!.get(10, TimeUnit.SECONDS)
        assertEquals(1, clicks())
    }

    @Test fun realThirtySecondTimeoutRejectsLateApprovalAndNeverClicks() {
        start()
        val expired = pending().id
        assertNativeBlockedWhilePending()
        worker!!.get(40, TimeUnit.SECONDS)
        val result = JSONObject(globals!!.callAttr("__getitem__", "probe_result").toString())
        assertEquals("timeout", result.getJSONArray("replies").getJSONObject(0).getString("choice"))
        assertEquals(FailureReason.USER_DENIED, TaskController.state.value.result?.reason)
        TaskController.respondToConfirmation(true, expired)
        assertNull(TaskController.state.value.pendingConfirmation)
        assertEquals(0, clicks())
    }

    @After fun restore() {
        if (::automation.isInitialized) {
            TaskController.stop()
            worker?.get(10, TimeUnit.SECONDS)
            globals?.let { Python.getInstance().getModule("builtins").callAttr("exec", "entry.run_task = original_entry", it) }
            if (services == "null") shell("settings delete secure enabled_accessibility_services")
            else shell("settings put secure enabled_accessibility_services $services")
            if (enabled == "null") shell("settings delete secure accessibility_enabled")
            else shell("settings put secure accessibility_enabled $enabled")
        }
        executor.shutdownNow()
    }
}
