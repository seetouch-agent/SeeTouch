package com.seetouch.app

import android.app.UiAutomation
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.accessibilityservice.AccessibilityServiceInfo
import android.content.ComponentName
import android.content.Intent
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.seetouch.app.bridge.DeviceBridge
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.task.FailureReason
import com.seetouch.app.task.PendingConfirmation
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskExecutionService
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
import java.util.concurrent.atomic.AtomicReference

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
    private var foregroundProbe = false
    private val probeStage = AtomicReference("not_injected")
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
        fail("$message; probe=${probeStage.get()} ${liveDetails()} clicks=${clicks()}")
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
        namespace.callAttr("__setitem__", "stage", probeStage)
        namespace.callAttr("__setitem__", "probe_x", targetX)
        namespace.callAttr("__setitem__", "probe_y", targetY)
        val code = """
import json
import seetouchapp.task_entry as entry
from com.seetouch.app.bridge import DeviceBridge
original_entry = entry.run_task
probe_result = '{}'
frame_changed_fraction = None

def top_of_fixture():
    import io
    from PIL import Image
    image = Image.open(io.BytesIO(bytes(DeviceBridge.screenshotPng()))).convert('RGB')
    w, h = image.size
    return image.crop((w//6, h//20, w*5//6, h//6)).resize((80, 36))

def native_confirm_probe(instruction, config, step_callback, confirm_callback, progress_callback, control_callback, interaction_callback):
    global probe_result, frame_changed_fraction
    DeviceBridge.expectRevision(int(json.loads(str(control_callback.invoke('{}')))['revision']))
    request = json.dumps({'description':'发送消息确认测试','action':'CLICK','parameters':{},'consequences':'合成测试操作',
                          'repeat_warning':'此前已执行过类似操作，请先检查是否已经发送','repeated_sensitive_action':True})
    baseline = top_of_fixture() if probe_mode == 'foreground' else None
    stage.set('first_requested')
    replies = [json.loads(str(confirm_callback.invoke(request)))]
    stage.set('first_approved' if replies[0]['approved'] else 'first_denied')
    if replies[0]['approved']:
        if baseline is not None:
            # First production screenshot after approval, before any gesture or second card.
            observed = top_of_fixture()
            pixels = list(zip(baseline.getdata(), observed.getdata()))
            frame_changed_fraction = sum(max(abs(a-b) for a,b in zip(first, second)) > 24
                                         for first, second in pixels) / len(pixels)
            stage.set('first_frame_measured')
        assert DeviceBridge.click(probe_x, probe_y)
        stage.set('first_gesture_returned')
        if probe_mode in ('two', 'foreground'):
            stage.set('second_requested')
            replies.append(json.loads(str(confirm_callback.invoke(request))))
            stage.set('second_approved' if replies[-1]['approved'] else 'second_denied')
            if replies[-1]['approved']:
                assert DeviceBridge.click(probe_x, probe_y)
    probe_result = json.dumps({'replies':replies})
    return json.dumps({'completed':bool(replies[-1]['approved']), 'reason_code':None if replies[-1]['approved'] else 'user_denied', 'total_steps':len(replies)})
entry.run_task = native_confirm_probe
""".trimIndent()
        python.getModule("builtins").callAttr("exec", code, namespace)
        val previousGeneration = TaskController.state.value.taskGeneration
        if (mode == "foreground") {
            foregroundProbe = true
            automation.adoptShellPermissionIdentity("android.permission.START_FOREGROUND_SERVICES_FROM_BACKGROUND")
            try {
                TaskExecutionService.start(instrumentation.targetContext, "原生横幅验收", """{"confirmation_timeout":60}""")
            } finally {
                automation.dropShellPermissionIdentity()
            }
        } else worker = executor.submit { TaskController.executeBlocking("原生确认测试", "{\"confirmation_timeout\":30}") }
        await("real awaitConfirmation did not publish live pending state") {
            val state = TaskController.state.value
            TaskController.isRunning && state.workerActive && state.taskGeneration > previousGeneration && state.pendingConfirmation != null
        }
    }

    private fun pending(): PendingConfirmation = TaskController.state.value.pendingConfirmation
        ?: throw AssertionError("Expected a live confirmation: ${liveDetails()}")

    @Test fun approvalDoesNotCoverNextFrameAndShadeActionsStayBoundToTheirRequest() {
        assertEquals("seetouch_bili_wechat_r8", shell("getprop ro.boot.qemu.avd_name"))
        val manager = instrumentation.targetContext.getSystemService(NotificationManager::class.java)
        assertTrue("notification fallback must be enabled for this test", manager.areNotificationsEnabled())
        assertFalse("another real task is active", TaskController.isRunning)
        val title = "SeeTouch · 待确认敏感操作"
        fun publications() = manager.activeNotifications.map { it.notification }
            .filter { it.extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() == title }
        fun windowsOwnedBy(owner: String) = SeeTouchAccessibilityService.instance?.windows.orEmpty()
            .mapNotNull { it.root }.filter { it.packageName?.toString() == owner }
        fun visible(owner: String, label: String) = windowsOwnedBy(owner).flatMap { it.findAccessibilityNodeInfosByText(label) }
            .filter { it.isVisibleToUser && it.text?.toString() == label }
        fun appButton() = visible(instrumentation.targetContext.packageName, "允许本次").singleOrNull { it.isClickable }
        fun action(notification: Notification, label: String) =
            requireNotNull(notification.actions.orEmpty().single { it.title.toString() == label }.actionIntent)
        start("foreground")
        val first = pending().id
        assertEquals("real foreground worker did not enter the injected confirmation request", "first_requested", probeStage.get())
        await("visible confirmation and real notification actions") {
            appButton() != null && publications().any { n -> n.actions.orEmpty().any { it.title.toString() == "允许本次" } }
        }
        // The ongoing and event notifications are published separately; let
        // SystemUI present the initial post before sampling all active copies.
        Thread.sleep(300)
        val notes = publications()
        // Existing channel settings survive upgrades. Each copy capable of alerting
        // must suppress its first HUN as well as subsequent countdown updates.
        for (n in notes) {
            val importance = requireNotNull(manager.getNotificationChannel(n.channelId)).importance
            if (importance >= NotificationManager.IMPORTANCE_HIGH) {
                val summary = n.flags and Notification.FLAG_GROUP_SUMMARY != 0
                val silent = if (summary) Notification.GROUP_ALERT_CHILDREN else Notification.GROUP_ALERT_SUMMARY
                assertTrue("pending notification can still alert above the fixture", n.group != null && n.groupAlertBehavior == silent)
            }
        }
        val old = notes.first { n -> n.actions.orEmpty().any { it.title.toString() == "允许本次" } }
        val oldAllow = action(old, "允许本次")
        val oldStop = action(old, "终止")
        val button = Rect().also { requireNotNull(appButton()).getBoundsInScreen(it) }
        DeviceBridge.expectRevision(JSONObject(TaskController.controlJson()).getLong("revision"))
        assertTrue("automation reached its own approval", runCatching {
            DeviceBridge.click(button.centerX(), button.centerY())
        }.isFailure)
        assertEquals(first, pending().id)
        assertEquals(0, clicks())
        // DeviceBridge's negative test hides/removes both overlays and restores
        // them afterward. The bounds acquired before it may refer to a detached
        // window. Invoke the real Android button on its current node and never
        // retry a click after Android has accepted it.
        var currentButton: AccessibilityNodeInfo? = null
        await("first real overlay button was not actionable after the blocked automation attempt") {
            val live = appButton()
            if (TaskController.state.value.pendingConfirmation?.id == first && live != null &&
                live.refresh() && live.isEnabled && live.isVisibleToUser && live.isClickable) currentButton = live
            currentButton != null
        }
        assertTrue("real first allow button rejected ACTION_CLICK",
            requireNotNull(currentButton).performAction(AccessibilityNodeInfo.ACTION_CLICK))
        await("first overlay approval did not release its original confirmation") {
            TaskController.state.value.pendingConfirmation?.id != first
        }
        await("real worker did not publish its distinct second confirmation") {
            probeStage.get() == "second_requested" &&
                TaskController.state.value.pendingConfirmation?.id?.let { it != first } == true
        }
        await("first native gesture did not increment the fixture control exactly once") { clicks() == 1 }
        val changed = globals!!.callAttr("__getitem__", "frame_changed_fraction").toString().toDouble()
        assertTrue("first frame still covered: changed fraction=$changed", changed in 0.0..0.04)
        instrumentation.addResults(Bundle().apply { putString("qa_first_frame_changed_fraction", changed.toString()) })
        val second = pending().id
        await("fresh notification actions not published") {
            publications().any { n -> n.actions.orEmpty().any { it.title.toString() == "允许本次" && it.actionIntent != oldAllow } }
        }
        for (stale in listOf(oldAllow, oldStop)) {
            try { stale.send() } catch (_: PendingIntent.CanceledException) { /* Already invalidated. */ }
        }
        Thread.sleep(650) // returnToTarget enqueues approval after dismissing the shade.
        assertEquals(second, pending().id)
        assertEquals(1, clicks())
        // Capture a physical reference to the deliberately stable test fixture.
        // The left side of this reference is outside the QA approval overlay.
        fun panelSamples(image: android.graphics.Bitmap): IntArray {
            val pixels = if (image.config == android.graphics.Bitmap.Config.HARDWARE)
                requireNotNull(image.copy(android.graphics.Bitmap.Config.ARGB_8888, false)) else image
            return try {
                IntArray(18 * 14) { i ->
                    val x = (pixels.width * (0.02 + 0.18 * (i % 18 + 0.5) / 18)).toInt()
                    val y = (pixels.height * (0.06 + 0.16 * (i / 18 + 0.5) / 14)).toInt()
                    pixels.getPixel(x, y)
                }
            } finally { if (pixels !== image) pixels.recycle() }
        }
        val preShade = requireNotNull(automation.takeScreenshot())
        val reference = try { panelSamples(preShade) } finally { preShade.recycle() }
        shell("cmd statusbar expand-notifications")
        // SystemUI can combine a title, separator and countdown into one logical
        // node. The app overlay also keeps focus while the shade is physically
        // open. Let the independent test observer read the actual exposed
        // SystemUI windows, without changing any production service flags.
        val observerInfo = automation.serviceInfo
        observerInfo.flags = observerInfo.flags or AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS or
            AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS or AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS
        automation.serviceInfo = observerInfo
        val shadePkg = "com.android.systemui"
        var systemWindows = 0
        var matches = 0
        val until = android.os.SystemClock.elapsedRealtime() + 12_000
        while (android.os.SystemClock.elapsedRealtime() < until && matches == 0) {
            val roots = automation.windows.filter { it.type == AccessibilityWindowInfo.TYPE_SYSTEM }
                .mapNotNull { it.root }.filter { it.packageName?.toString() == shadePkg }
            systemWindows = roots.size
            matches = roots.flatMap { it.findAccessibilityNodeInfosByText("待确认敏感操作") }.count { node ->
                val label = listOf(node.text, node.contentDescription).joinToString(" ")
                node.isVisibleToUser && label.contains("待确认敏感操作") && label.contains("SeeTouch")
            }
            if (matches == 0) Thread.sleep(100)
        }
        // SystemUI may expose accessible notification nodes before its expansion
        // animation draws. Only keep a frame with an actually drawn shade.
        var drawn: android.graphics.Bitmap? = null
        var panelFraction = 0.0
        var consecutive = 0
        val drawUntil = android.os.SystemClock.elapsedRealtime() + 4_000
        while (drawn == null && android.os.SystemClock.elapsedRealtime() < drawUntil) {
            val frame = requireNotNull(automation.takeScreenshot())
            val actual = panelSamples(frame)
            val changed = actual.indices.count { i ->
                val a = actual[i]; val b = reference[i]
                maxOf(kotlin.math.abs(android.graphics.Color.red(a) - android.graphics.Color.red(b)),
                    kotlin.math.abs(android.graphics.Color.green(a) - android.graphics.Color.green(b)),
                    kotlin.math.abs(android.graphics.Color.blue(a) - android.graphics.Color.blue(b))) > 32
            }
            panelFraction = changed.toDouble() / actual.size
            consecutive = if (panelFraction >= 0.35) consecutive + 1 else 0
            if (consecutive >= 2) drawn = frame else { frame.recycle(); Thread.sleep(150) }
        }
        val image = requireNotNull(drawn) { "SystemUI exposed titles before its panel rendered (changed=$panelFraction)" }
        val witness = java.io.File(instrumentation.targetContext.cacheDir,
            "qa-notification-shade-" + java.util.UUID.randomUUID() + ".png")
        try {
            witness.outputStream().use { check(image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it)) }
        } finally { image.recycle() }
        instrumentation.addResults(Bundle().apply {
            putString("qa_systemui_windows", systemWindows.toString())
            putString("qa_shade_title_matches", matches.toString())
            putString("qa_shade_capture", witness.name)
            putString("qa_shade_panel_changed_fraction", panelFraction.toString())
        })
        val current = publications().first { n ->
            n.actions.orEmpty().any { it.title.toString() == "允许本次" && it.actionIntent != oldAllow }
        }
        action(current, "拒绝").send()
        await("notification denial did not finish second request") {
            !TaskController.isRunning && TaskController.state.value.result?.reason == FailureReason.USER_DENIED
        }
        shell("cmd statusbar collapse")
        await("stale controls or denial dispatched extra gestures") { clicks() == 1 }
        assertEquals("second_denied", probeStage.get())
        instrumentation.addResults(Bundle().apply {
            putString("qa_distinct_requests", (first != second).toString())
            putString("qa_native_clicks", clicks().toString())
            putString("qa_worker_stage", probeStage.get())
        })
        assertTrue("actual SystemUI pending title missing (windows=$systemWindows matches=$matches)", matches > 0)
    }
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
            if (foregroundProbe) instrumentation.addResults(Bundle().apply {
                putString("qa_stage_before_cleanup", probeStage.get())
                putString("qa_control_before_cleanup", liveDetails())
            })
            TaskController.stop()
            worker?.get(10, TimeUnit.SECONDS)
            if (foregroundProbe) {
                await("test foreground worker did not stop") { !TaskController.isRunning }
                shell("cmd statusbar collapse")
            }
            globals?.let { Python.getInstance().getModule("builtins").callAttr("exec", "entry.run_task = original_entry", it) }
            if (services == "null") shell("settings delete secure enabled_accessibility_services")
            else shell("settings put secure enabled_accessibility_services $services")
            if (enabled == "null") shell("settings delete secure accessibility_enabled")
            else shell("settings put secure accessibility_enabled $enabled")
        }
        executor.shutdownNow()
    }
}
