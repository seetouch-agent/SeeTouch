package com.seetouch.app

import android.app.UiAutomation
import android.content.ComponentName
import android.content.Intent
import android.graphics.Rect
import android.os.Build
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.seetouch.app.bridge.DeviceBridge
import com.seetouch.app.device.SeeTouchAccessibilityService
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

/**
 * Uses scripted model predictions and injects one sensitive-screen result after approval
 * and before dispatch. Counts real confirmation requests and successful native OPEN calls.
 * Android windows, button taps, approval storage, task control and app launch run normally.
 */
@RunWith(AndroidJUnit4::class)
class ApprovalReuseAfterTakeoverTest {
    private val inst = InstrumentationRegistry.getInstrumentation()
    private lateinit var automation: UiAutomation
    private var services: String? = null
    private var enabled: String? = null
    private var namespace: PyObject? = null
    private val executor = Executors.newSingleThreadExecutor()
    private var worker: Future<*>? = null
    private val fixture = "com.seetouch.fixture.PendingConfirmationFixtureActivity"
    private val target = "com.android.settings"
    private val state get() = TaskController.state.value
    private fun rootPackage() = SeeTouchAccessibilityService.instance?.rootInActiveWindow?.packageName?.toString()
    private fun shell(command: String): String =
        ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand(command)).bufferedReader().use { it.readText().trim() }
    private fun await(what: String, condition: () -> Boolean) {
        val until = SystemClock.elapsedRealtime() + 18000
        while (SystemClock.elapsedRealtime() < until) {
            if (condition()) return
            Thread.sleep(55)
        }
        fail("$what: status=${state.status} reason=${state.controlReason} root=${rootPackage()} steps=${state.steps.map { it.action }}")
    }

    @Before fun prepare() {
        assumeTrue("Isolated emulator only", Build.HARDWARE.lowercase() in setOf("ranchu", "goldfish"))
        automation = inst.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        services = shell("settings get secure enabled_accessibility_services")
        enabled = shell("settings get secure accessibility_enabled")
        val prior = services.orEmpty().takeUnless { it == "null" || it.isBlank() }?.split(':').orEmpty()
        val component = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"
        shell("settings put secure enabled_accessibility_services ${(prior + component).distinct().joinToString(":")}")
        shell("settings put secure accessibility_enabled 1")
        shell("input keyevent 224")
        shell("wm dismiss-keyguard")
        shell("cmd statusbar collapse")
        inst.context.startActivity(Intent().setComponent(ComponentName(inst.context.packageName, fixture))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP))
        await("fixture must be foreground") { rootPackage() == inst.context.packageName }
        await("fixture screen must be clear") { DeviceBridge.screenSafety().first() == "clear" }
    }

    private fun restore(key: String, value: String?) {
        if (value != null) {
            if (value == "null") shell("settings delete secure $key") else shell("settings put secure $key $value")
        }
    }

    @After fun finish() {
        try {
            if (worker != null) {
                TaskController.stop()
                worker?.get(15, TimeUnit.SECONDS)
            }
        } finally {
            try {
                namespace?.let {
                    Python.getInstance().getModule("builtins").callAttr("exec", "restore_probe()", it)
                }
            } finally {
                executor.shutdownNow()
                if (::automation.isInitialized) {
                    shell("cmd statusbar collapse")
                    restore("enabled_accessibility_services", services)
                    restore("accessibility_enabled", enabled)
                }
            }
        }
    }

    private fun tapVisible(label: String) {
        var point: Rect? = null
        await("visible button " + label) {
            val nodes = SeeTouchAccessibilityService.instance?.windows.orEmpty()
                .mapNotNull { it.root }
                .filter { it.packageName?.toString() == inst.targetContext.packageName }
                .flatMap { it.findAccessibilityNodeInfosByText(label).orEmpty() }
                .filter { it.text?.toString() == label && it.isVisibleToUser && it.isClickable }
            if (nodes.size != 1) return@await false
            point = Rect().also { nodes.single().getBoundsInScreen(it) }
            !point!!.isEmpty
        }
        val bounds = point!!
        shell("input tap ${bounds.centerX()} ${bounds.centerY()}")
    }

    @Test fun missingFieldReplansWithoutPause() = verifyDispatch(false)
    @Test fun lostAcknowledgementDoesNotRepeatClickOrPause() = verifyDispatch(true)

    private fun verifyDispatch(loseAck: Boolean) {
        fun fixtureRoot() = SeeTouchAccessibilityService.instance?.rootInActiveWindow
            ?.takeIf { it.packageName?.toString() == inst.context.packageName }
        val bounds = Rect()
        await("fixture button has bounds") {
            fixtureRoot()?.findAccessibilityNodeInfosByText("Fixture action")?.singleOrNull()?.getBoundsInScreen(bounds)
            !bounds.isEmpty
        }
        val ns = Python.getInstance().getModule("builtins").callAttr("dict")
        namespace = ns
        ns.callAttr("__setitem__", "x", bounds.centerX() * 1000 / DeviceBridge.screenWidth())
        ns.callAttr("__setitem__", "y", bounds.centerY() * 1000 / DeviceBridge.screenHeight())
        ns.callAttr("__setitem__", "lose_ack", loseAck)
        Python.getInstance().getModule("builtins").callAttr("exec", """
import seetouchapp.task_entry as entry
from seetouch.core.action import Action, ActionOutput
from seetouch.core.exceptions import DeviceError
from seetouch.device.android_native.controller import NativeAndroidController as Device
original_model, original_click = entry._create_reasoner, Device.click
predictions = clicks = 0
def observed_click(self, *args):
    global clicks
    original_click(self, *args)
    clicks += 1
    if lose_ack:
        raise DeviceError("fixture lost acknowledgement", code="gesture_failed")
class Model:
    def predict(self, *args):
        global predictions
        predictions += 1
        if predictions == 1 and not lose_ack:
            a = Action("TYPE", {"text":"demo"})
        elif predictions <= 2:
            a = Action("CLICK", {"point":[x,y]})
        else:
            a = Action("COMPLETE", {})
        return ActionOutput(a, action_summary="检查测试页面",risk="low")
def restore_probe():
    entry._create_reasoner, Device.click = original_model, original_click
entry._create_reasoner, Device.click = lambda cfg: Model(), observed_click
""".trimIndent(), ns)
        worker = executor.submit {
            TaskController.executeBlocking("检查测试页面", """{"max_steps":6,"start_from_current":true}""")
        }
        if (loseAck) {
            await("one unknown dispatch pause") { state.status == TaskStatus.PAUSED && state.controlReason.contains("操作结果尚未确认") }
            tapVisible("继续")
        }
        worker!!.get(25, TimeUnit.SECONDS)
        assertEquals(TaskStatus.COMPLETED, state.status)
        assertEquals(3, ns.callAttr("__getitem__", "predictions").toInt())
        assertEquals(1, ns.callAttr("__getitem__", "clicks").toInt())
        await("exactly one native button click") {
            fixtureRoot()?.findAccessibilityNodeInfosByText("Native click count: 1")?.isNotEmpty() == true
        }
        if (!loseAck) assertTrue(state.steps.any { it.action == "TYPE" && it.success == false && it.notes.any { n -> n.contains("输入框") } })
    }

    @Test fun rewordedOpenAfterActualTakeoverUsesTheSingleApproval() {
        val ns = Python.getInstance().getModule("builtins").callAttr("dict")
        val reason = "QA99 一次性派发前中断"
        ns.callAttr("__setitem__", "reason", reason)
        val resumed = java.util.concurrent.Callable<String> {
            val activities = shell("dumpsys activity activities")
            val record = activities.lineSequence().firstOrNull { it.trimStart().startsWith("topResumedActivity=ActivityRecord{") }
            requireNotNull(record) { "Android topResumedActivity was not available" }
            val component = Regex("""\bu\d+\s+([^\s/]+)/([^\s}]+)""").find(record)
            requireNotNull(component) { "Android topResumedActivity had no component" }
            component.groupValues[1] + "/" + component.groupValues[2]
        }
        ns.callAttr("__setitem__", "actual_activity", resumed)
        Python.getInstance().getModule("builtins").callAttr("exec", """
import seetouchapp.task_entry as entry
from com.seetouch.app.bridge import DeviceBridge
from seetouch.core.action import Action, ActionOutput
from seetouch.device.android_native.controller import NativeAndroidController as Device
from seetouch.safety.guard import Guard
from seetouch.safety.screen import ScreenSafety
original_model, original_ask, original_safety, original_open = entry._create_reasoner, Guard.ask, Device.screen_safety, Device.open_resolved_app
armed = False
asks = predictions = injections = opens = 0
source_packages = []
source_activities = []
def ask(self, *args, **kwargs):
    global armed, asks
    asks += 1
    result = original_ask(self, *args, **kwargs)
    if asks == 1 and result:
        armed = True
    return result
def inspect(self):
    global armed, injections
    result = original_safety(self)
    if armed and result.status == "clear":
        armed = False
        injections += 1
        return ScreenSafety("sensitive", reason)
    return result
def dispatch_open(self, *args, **kwargs):
    global opens
    result = original_open(self, *args, **kwargs)
    opens += 1
    return result
class Model:
    def predict(self, *args, **kwargs):
        global predictions
        pkg = str(DeviceBridge.currentPackage())
        if pkg == "com.android.settings":
            return ActionOutput(Action("COMPLETE", {}), action_summary="已打开系统设置")
        source_packages.append(pkg)
        source_activities.append(str(actual_activity.call()))
        description = "打开系统设置" if predictions == 0 else "现在打开系统设置"
        predictions += 1
        return ActionOutput(Action("OPEN", {"app_name":"com.android.settings"}), action_summary=description)
def restore_probe():
    entry._create_reasoner, Guard.ask, Device.screen_safety, Device.open_resolved_app = original_model, original_ask, original_safety, original_open
entry._create_reasoner, Guard.ask, Device.screen_safety, Device.open_resolved_app = lambda cfg: Model(), ask, inspect, dispatch_open
""".trimIndent(), ns)
        namespace = ns
        worker = executor.submit {
            TaskController.executeBlocking("打开系统设置", """{"max_steps":4,"confirmation_timeout":60,"start_from_current":true}""")
        }
        await("initial OPEN confirmation") { state.pendingConfirmation?.action == "OPEN" }
        val id = state.pendingConfirmation!!.id
        tapVisible("允许本次")
        await("injected pre-dispatch takeover") {
            if (state.status == TaskStatus.TAKEOVER && state.controlReason != reason) fail("unexpected takeover: ${state.controlReason}")
            state.status == TaskStatus.TAKEOVER && state.controlReason == reason
        }
        fun count(name: String) = ns.callAttr("__getitem__", name).toInt()
        assertEquals(0, count("opens"))
        assertTrue("target should not open before continuation", rootPackage() != target)
        tapVisible("我已完成，继续")
        await("reused confirmation must dispatch OPEN") {
            val pending = state.pendingConfirmation
            if (pending != null && pending.id != id) fail("re-prompted with second confirmation ${pending.id}, asks=${count("asks")}, source=${ns.callAttr("__getitem__", "source_packages")}")
            rootPackage() == target
        }
        worker!!.get(15, TimeUnit.SECONDS)
        assertEquals(TaskStatus.COMPLETED, state.status)
        assertEquals(1, state.steps.count { it.action == "OPEN" && it.success == true })
        assertEquals(1, count("asks"))
        assertEquals(2, count("predictions"))
        assertEquals(1, count("injections"))
        assertEquals(1, count("opens"))
        val sources = ns.callAttr("__getitem__", "source_packages").asList().map { it.toString() }
        val activities = ns.callAttr("__getitem__", "source_activities").asList().map { it.toString() }
        assertEquals(listOf("${inst.context.packageName}/$fixture", "${inst.context.packageName}/$fixture"), activities)
        assertEquals("Runner-visible package must stay stable across the re-observation", 1, sources.distinct().size)
        Log.i("SeeTouchQA99", "activitySources=$activities runnerSources=$sources asks=1 injections=1 OPEN-predictions=2 dispatches=1 terminal=${state.status}")
    }
}
