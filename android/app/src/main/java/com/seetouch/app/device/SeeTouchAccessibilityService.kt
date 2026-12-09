package com.seetouch.app.device

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Bitmap
import android.graphics.Path
import android.content.res.Configuration
import android.content.Intent
import android.hardware.display.DisplayManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.DisplayMetrics
import android.util.Log
import android.view.Display
import android.view.Surface
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import com.seetouch.app.overlay.TaskProgressOverlay
import com.seetouch.app.overlay.FloatingTaskEntry
import com.seetouch.app.overlay.OverlayOperationGate
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.SystemWindowPolicy
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.TimeUnit

/**
 * SeeTouch 设备层核心:手势注入 / 截图 / 前台 app 跟踪 / 全局导航。
 *
 * 所有阻塞式方法(截图、手势)必须在后台线程调用(Python Runner 线程),
 * 回调本身跑在主线程,内部用 CountDownLatch 桥接。
 */
class SeeTouchAccessibilityService : AccessibilityService() {
    private val overlayScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var overlayJob: Job? = null
    private var sensitiveScanJob: Job? = null
    @Volatile private var progressOverlay: TaskProgressOverlay? = null
    @Volatile private var floatingEntry: FloatingTaskEntry? = null
    private val overlayHandler = Handler(Looper.getMainLooper())
    private val overlayGate = OverlayOperationGate(
        post = { overlayHandler.post(it) },
        settle = { overlayHandler.postDelayed(it, 80) },
        isUiThread = { Looper.myLooper() == Looper.getMainLooper() },
    )

    @Volatile
    private var foregroundPackage: String? = null
    @Volatile private var foregroundClass: String = ""
    @Volatile private var launchWait: LaunchSafetyWait? = null

    override fun onCreate() {
        super.onCreate()
        // 某些 OEM（荣耀/Android 17）会在 UI 进程重建后延迟回调 onServiceConnected；
        // 先在 onCreate 里占位，避免主界面把“已授权”误判成“未开启”。
        instance = this
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        overlayJob?.cancel()
        sensitiveScanJob?.cancel()
        progressOverlay?.close()
        floatingEntry?.close()
        try {
            val overlay = TaskProgressOverlay(this)
            progressOverlay = overlay
            val entry = FloatingTaskEntry(this)
            floatingEntry = entry
            overlayJob = overlayScope.launch { TaskController.state.collect { overlay.render(it); entry.render(it) } }
        } catch (exc: Throwable) {
            // 悬浮层失败不能拖垮无障碍主能力（点击/截图/输入仍可用）。
            Log.e(TAG, "overlay init failed", exc)
        }
        Log.i(TAG, "accessibility service connected")
    }

    override fun onDestroy() {
        TaskController.pauseForRecovery("accessibility_unavailable",
            "无障碍服务已断开，已暂停。请到权限中心重新开启服务，返回目标应用后显式继续。")
        overlayScope.cancel()
        progressOverlay?.close()
        progressOverlay = null
        floatingEntry?.close(); floatingEntry = null
        if (instance === this) instance = null
        super.onDestroy()
    }

    override fun onUnbind(intent: Intent?): Boolean {
        TaskController.pauseForRecovery("accessibility_unavailable",
            "无障碍服务已断开。请重新开启服务，返回目标应用后显式继续。")
        if (instance === this) instance = null
        return super.onUnbind(intent)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        event ?: return
        if (windows.any { it.id == event.windowId &&
                it.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY }) return
        val pkg = event.packageName?.toString() ?: return
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            foregroundClass = event.className?.toString().orEmpty()
            SystemWindowPolicy.issue(pkg, foregroundClass)?.let {
                TaskController.pauseForRecovery(it.category, it.reason)
            }
        }
        val state = TaskController.state.value
        if (state.status == com.seetouch.app.task.TaskStatus.RUNNING && state.pendingConfirmation == null &&
            pkg != packageName && sensitiveScanJob?.isActive != true) {
            // Node reads can involve hundreds of remote calls. Never block overlay removal/callbacks on main.
            val generation = state.taskGeneration
            val revision = TaskController.scanRevision()
            sensitiveScanJob = overlayScope.launch(Dispatchers.IO) {
                // A target event can precede focus moving to our confirmation
                // overlay. Our own UI is not a target-screen safety finding.
                // Native dispatch still performs its mandatory safety check.
                if (rootInActiveWindow?.packageName?.toString() == packageName) return@launch
                var result = screenInspection()
                val current = activeSafetyWindow()
                // An event from a disappearing window can finish after the destination is ready.
                if (result.safety.status == "unknown" && result.window != current) result = screenInspection()
                val live = activeSafetyWindow()
                if (live?.owner != packageName && result.safety.reason.isNotEmpty() &&
                    (result.safety.status != "unknown" || result.window == live))
                    TaskController.takeoverFromScan(result.safety.reason, generation, revision)
            }
        }
        if (event.eventType != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) return
        // 输入法窗口不代表前台 app 切换
        if (pkg.contains("inputmethod") || pkg.contains(".ime")) return
        foregroundPackage = pkg
    }

    override fun onInterrupt() {}

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        progressOverlay?.onConfigurationChanged()
        refreshFloatingEntry()
    }

    // ------------------------- 查询 -------------------------

    fun currentPackage(): String? {
        // Overlay window-state events can arrive after their window was removed.
        // Bind approval to the live active window, keeping the IME out of app identity.
        val root = rootInActiveWindow ?: return foregroundPackage
        val pkg = root.packageName?.toString() ?: return foregroundPackage
        if (pkg.contains("inputmethod") || pkg.contains(".ime")) return foregroundPackage
        return pkg
    }

    /** Compact active-window tree for model grounding (text/desc/id/bounds/flags). */
    fun uiNodes(limit: Int = 120): Array<String> {
        val root = rootInActiveWindow ?: return emptyArray()
        val out = mutableListOf<String>()
        val seen = HashSet<String>()
        var visited = 0
        fun clean(value: CharSequence?): String =
            (value?.toString() ?: "").replace('\t', ' ').replace('\n', ' ')
                .replace('"', '\'').trim().take(80)
        fun walk(node: AccessibilityNodeInfo?, depth: Int) {
            if (node == null || depth > 30 || visited >= 400 || out.size >= limit) return
            visited++
            val pkg = node.packageName?.toString() ?: ""
            if (pkg != "com.android.systemui" && pkg != packageName && node.isVisibleToUser) {
                val password = PasswordFields.matches(node.isPassword, node.inputType)
                val showingHint = !password && node.isEditable && node.isShowingHintText
                val text = when {
                    password -> ""
                    showingHint -> clean(node.hintText ?: node.text)
                    else -> clean(node.text)
                }
                val desc = if (password) "" else clean(node.contentDescription)
                val id = node.viewIdResourceName?.substringAfterLast('/') ?: ""
                val clickable = node.isClickable
                val scrollable = node.isScrollable
                val editable = node.isEditable
                if (text.isNotEmpty() || desc.isNotEmpty() || clickable || scrollable || editable || password) {
                    val rect = android.graphics.Rect()
                    node.getBoundsInScreen(rect)
                    if (rect.width() > 0 && rect.height() > 0) {
                        val flags = UiNodeFlags.encode(clickable, scrollable, editable,
                            node.isFocused, password, showingHint)
                        val line = listOf(
                            text, desc, id, node.className?.toString()?.substringAfterLast('.') ?: "",
                            rect.left, rect.top, rect.right, rect.bottom, flags,
                        ).joinToString("\t")
                        if (seen.add(line)) out.add(line)
                    }
                }
            }
            for (i in 0 until node.childCount) {
                if (out.size >= limit || visited >= 400) break
                walk(node.getChild(i), depth + 1)
            }
        }
        walk(root, 0)
        return out.toTypedArray()
    }

    internal fun launchApprovedApp(target: String, start: () -> Unit) = controlled {
        // Install the deadline under the final dispatch lock, before Android emits launch events.
        launchWait = LaunchSafetyWait(target, activeSafetyWindow(), TaskController.state.value.taskGeneration,
            TaskController.scanRevision(), SystemClock.elapsedRealtime() + 6000L)
        try {
            start()
        } catch (failure: Exception) {
            launchWait = null
            throw failure
        }
    }

    fun screenSafety(): ScreenSafety = screenInspection().safety

    private fun activeSafetyWindow(): SafetyWindow? = try {
        rootInActiveWindow?.let { root -> root.packageName?.let { SafetyWindow(it.toString(), root.windowId) } }
    } catch (_: Exception) { null }

    private fun screenInspection(): WindowScan {
        val began = SystemClock.elapsedRealtime()
        var firstUnknown: String? = null
        fun observe(): WindowScan {
            val scan = inspectActiveWindow().verified(activeSafetyWindow())
            if (firstUnknown == null && scan.safety.status == "unknown") firstUnknown = scan.safety.unknownCause
            return scan
        }
        val result = if (Looper.myLooper() == Looper.getMainLooper()) observe() else
            ScreenSafetyScanner.settled(::observe, Thread::sleep, SystemClock::elapsedRealtime) {
                launchWait?.takeIf { it.generation == TaskController.state.value.taskGeneration &&
                    it.revision == TaskController.scanRevision() }
            }
        if (firstUnknown != null) Log.i(TAG, "screen scan first=$firstUnknown final=${result.safety.status}" +
            " cause=${result.safety.unknownCause} window=${result.window?.id} ms=${SystemClock.elapsedRealtime() - began}")
        return result
    }

    private fun inspectActiveWindow(): WindowScan {
        var window: SafetyWindow? = null
        val check = try {
            val root = rootInActiveWindow ?: return WindowScan(null, ScreenSafety.unknown("no_root"))
            val pkg = root.packageName?.toString() ?: return WindowScan(null, ScreenSafety.unknown("no_owner"))
            window = SafetyWindow(pkg, root.windowId)
            SystemWindowPolicy.issue(pkg, foregroundClass)?.let {
                return WindowScan(window, ScreenSafety("sensitive", it.reason))
            }
            if (pkg == packageName || pkg == "com.android.systemui")
                return WindowScan(window, ScreenSafety("sensitive", "请离开 SeeTouch 或通知栏，回到目标应用后继续"))
            ScreenSafetyScanner.inspect(root, read = { node ->
                val visible = node.isVisibleToUser
                val password = visible && PasswordFields.matches(node.isPassword, node.inputType)
                fun label(value: CharSequence?) = value?.take(512)?.toString()
                SensitiveScreenDetector.Node(
                    text = if (visible && !password) label(node.text).orEmpty() else "",
                    password = password,
                    editable = visible && node.isEditable,
                    description = if (visible && !password) label(node.contentDescription) else null,
                    hint = if (visible && !password) label(node.hintText) else null,
                )
            }, children = { node -> (0 until node.childCount).map { node.getChild(it) } })
        } catch (_: Exception) { ScreenSafety.unknown("window_read_failed") }
        return WindowScan(window, check)
    }

    fun takeoverReason(): String? = screenSafety().reason.takeIf { it.isNotEmpty() }

    /**
     * 默认显示屏的真实尺寸。不能用 [resources] 的 displayMetrics:
     * 分屏时它可能是本应用窗口的大小,而截图是整屏,两者不一致。
     */
    fun displayWidth(): Int = displayMetrics().widthPixels

    fun displayHeight(): Int = displayMetrics().heightPixels

    /** 0/1/2/3 对应 0°/90°/180°/270°;尺寸不变但旋转 180° 时靠它发现。 */
    fun displayRotation(): Int = defaultDisplay()?.rotation ?: Surface.ROTATION_0

    private fun defaultDisplay(): Display? =
        getSystemService(DisplayManager::class.java)?.getDisplay(Display.DEFAULT_DISPLAY)

    private fun displayMetrics(): DisplayMetrics {
        val metrics = DisplayMetrics()
        defaultDisplay()?.let {
            @Suppress("DEPRECATION")
            it.getRealMetrics(metrics)
        }
        if (metrics.widthPixels <= 0 || metrics.heightPixels <= 0) {
            metrics.setTo(resources.displayMetrics)
        }
        return metrics
    }

    internal fun <T> controlled(blockOwnUi: Boolean = false, leaveOwnUi: Boolean = false, operation: () -> T): T {
        // Node traversal can make many Binder calls; do not hold the dispatch
        // monitor while scanning, otherwise the user's pause can be delayed.
        val leavingOwnWindow = leaveOwnUi && rootInActiveWindow?.packageName?.toString() == packageName
        if (TaskController.isRunning && !leavingOwnWindow) takeoverReason()?.let {
            TaskController.requestTakeover(it)
            error("Sensitive screen requires human takeover")
        }
        return TaskController.withDeviceAction {
            if (leavingOwnWindow && rootInActiveWindow?.packageName?.toString() != packageName)
                error("Initial HOME target changed; reobserve before navigation")
            if (TaskController.isRunning && blockOwnUi && com.seetouch.app.task.AutomationSurfacePolicy.blocked(
                rootInActiveWindow?.packageName?.toString(), packageName)) {
                TaskController.requestTakeover("请离开 SeeTouch 或通知栏，回到目标应用后继续")
                error("Automated access to SeeTouch controls is blocked")
            }
            operation()
        }
    }

    // ------------------------- 截图 -------------------------

    /** 截取默认显示屏,返回软件位图;失败返回 null。 */
    fun takeScreenshotBitmap(): Bitmap? = withoutProgressOverlay { takeUnobstructedScreenshot() }

    private fun takeUnobstructedScreenshot(): Bitmap? {
        val latch = CountDownLatch(1)
        var bitmap: Bitmap? = null
        var accepting = true
        val resultLock = Any()
        val mainExecutor: Executor = mainExecutor
        controlled(blockOwnUi = true) { takeScreenshot(
            Display.DEFAULT_DISPLAY,
            mainExecutor,
            object : TakeScreenshotCallback {
                override fun onSuccess(result: ScreenshotResult) {
                    try {
                        synchronized(resultLock) {
                            if (accepting) {
                                val hw = Bitmap.wrapHardwareBuffer(result.hardwareBuffer, result.colorSpace)
                                try { bitmap = hw?.copy(Bitmap.Config.ARGB_8888, false) }
                                finally { hw?.recycle() }
                            }
                        }
                    } catch (_: Exception) {
                        Log.e(TAG, "convert screenshot failed")
                    } finally {
                        result.hardwareBuffer.close()
                        latch.countDown()
                    }
                }

                override fun onFailure(errorCode: Int) {
                    Log.e(TAG, "takeScreenshot failed: errorCode=$errorCode")
                    latch.countDown()
                }
            }
        ) }
        latch.await(SCREENSHOT_TIMEOUT_S, TimeUnit.SECONDS)
        val captured = synchronized(resultLock) { accepting = false; bitmap }
        return try {
            // On the original worker: use its expected revision, not a callback's.
            controlled(blockOwnUi = true) { captured }
        } catch (failure: Exception) {
            captured?.recycle()
            throw failure
        }
    }

    // ------------------------- 手势 -------------------------

    fun tap(x: Float, y: Float): Boolean = withoutProgressOverlay {
        val pkg = rootInActiveWindow?.packageName?.toString()
        val item = if (pkg == "com.android.documentsui" || pkg == "com.google.android.documentsui")
            controlled(blockOwnUi = true) { documentItemAt(x.toInt(), y.toInt()) } else null
        if (item != null) {
            // DocumentsUI exposes row activation directly. A completed touch
            // gesture is not proof that its selection handler opened the row.
            return@withoutProgressOverlay controlled(blockOwnUi = true) {
                val root = rootInActiveWindow
                check(root != null && root.windowId == item.windowId && root.packageName == item.packageName &&
                    item.refresh() && item.isEnabled && item.isVisibleToUser && item.isClickable &&
                    covers(item, x.toInt(), y.toInt())) { "Document item changed before dispatch" }
                item.performAction(AccessibilityNodeInfo.ACTION_CLICK).also {
                    Log.d(TAG, "DocumentsUI item activation acknowledged=$it")
                }
            }
        }
        val path = Path().apply { moveTo(x, y) }
        dispatchUnobstructedGesture(
            GestureDescription.Builder()
                .addStroke(GestureDescription.StrokeDescription(path, 0, TAP_DURATION_MS))
                .build()
        )
    }

    private fun covers(node: AccessibilityNodeInfo, x: Int, y: Int): Boolean =
        android.graphics.Rect().also { node.getBoundsInScreen(it) }.contains(x, y)

    private fun documentItemAt(x: Int, y: Int): AccessibilityNodeInfo? {
        val root = rootInActiveWindow ?: return null
        val pkg = root.packageName?.toString()
        if (pkg != "com.android.documentsui" && pkg != "com.google.android.documentsui") return null
        val row = root.findAccessibilityNodeInfosByViewId("com.android.documentsui:id/item_root")
            .singleOrNull { it.isEnabled && it.isVisibleToUser && it.isClickable && covers(it, x, y) }
            ?: return null
        // A nested control (e.g. a checkbox) owns its own hit area. Leave its
        // coordinate tap intact instead of activating the entire item.
        fun hasControlAt(parent: AccessibilityNodeInfo, depth: Int): Boolean {
            if (depth > 16) return true
            for (i in 0 until parent.childCount) {
                val child = parent.getChild(i) ?: return true
                if (child.isVisibleToUser && covers(child, x, y) &&
                    (child.isClickable || child.isEditable || child.isCheckable || hasControlAt(child, depth + 1))) return true
            }
            return false
        }
        return row.takeUnless { hasControlAt(it, 0) }
    }

    /** 长按:在原地保持按压 LONG_PRESS_DURATION_MS,触发系统长按。 */
    fun longPress(x: Float, y: Float): Boolean {
        val path = Path().apply { moveTo(x, y) }
        return dispatchGestureBlocking(
            GestureDescription.Builder()
                .addStroke(GestureDescription.StrokeDescription(path, 0, LONG_PRESS_DURATION_MS))
                .build()
        )
    }

    fun swipe(x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long): Boolean {
        val path = Path().apply {
            moveTo(x1, y1)
            lineTo(x2, y2)
        }
        return dispatchGestureBlocking(
            GestureDescription.Builder()
                .addStroke(GestureDescription.StrokeDescription(path, 0, durationMs))
                .build()
        )
    }

    private fun dispatchGestureBlocking(gesture: GestureDescription): Boolean =
        withoutProgressOverlay { dispatchUnobstructedGesture(gesture) }

    private fun dispatchUnobstructedGesture(gesture: GestureDescription): Boolean {
        val latch = CountDownLatch(1)
        var ok = false
        val dispatched = controlled(blockOwnUi = true) { dispatchGesture(
            gesture,
            object : GestureResultCallback() {
                override fun onCompleted(g: GestureDescription?) {
                    ok = true
                    latch.countDown()
                }

                override fun onCancelled(g: GestureDescription?) {
                    latch.countDown()
                }
            },
            null,
        ) }
        if (!dispatched) return false
        latch.await(GESTURE_TIMEOUT_S, TimeUnit.SECONDS)
        return ok
    }

    // ------------------------- 文本输入 -------------------------

    /** 向当前焦点输入框写入文本(替换原内容),支持中文。 */
    fun setTextOnFocused(text: String): Boolean = textDispatchStatus(text) == "completed"

    fun textDispatchStatus(text: String): String = withoutProgressOverlay { setUnobstructedText(text) }

    /** 读取当前焦点输入框的文本,供 Python 端校验 TYPE 是否生效。 */
    fun focusedText(): String? = controlled(blockOwnUi = true) {
        val node = findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return@controlled null
        if (!node.refresh() || !node.isFocused) return@controlled null
        when {
            PasswordFields.matches(node.isPassword, node.inputType) -> null
            node.isEditable && node.isShowingHintText -> ""
            else -> node.text?.toString()
        }
    }

    private fun setUnobstructedText(text: String): String {
        return controlled(blockOwnUi = true) {
            // Resolve focus at dispatch time. Never reuse a node captured before
            // the safety scan or fall back to a different editable field.
            val node = findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return@controlled "no_focused_input"
            if (!node.refresh() || !node.isEditable || !node.isFocused) return@controlled "no_focused_input"
            if (PasswordFields.matches(node.isPassword, node.inputType)) {
                if (TaskController.isRunning) TaskController.requestTakeover(ScreenSafety.PASSWORD_REASON)
                error("Sensitive focused field requires human takeover")
            }
            val args = Bundle().apply {
                putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
            }
            if (node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) "completed" else "unknown"
        }
    }

    // ------------------------- 全局导航 -------------------------

    fun pressBack(): Boolean = withoutProgressOverlay { controlled { performGlobalAction(GLOBAL_ACTION_BACK) } }

    // The app's task entry uses HOME to leave its own window before observing.
    // This narrow navigation exception never permits screenshots or text input.
    fun pressHome(): Boolean = withoutProgressOverlay { controlled(leaveOwnUi = true) { performGlobalAction(GLOBAL_ACTION_HOME) } }

    /** Explicit notification-control navigation, outside automated task actions. */
    fun dismissNotificationShade() {
        if (android.os.Build.VERSION.SDK_INT >= 31) performGlobalAction(GLOBAL_ACTION_DISMISS_NOTIFICATION_SHADE)
        else if (rootInActiveWindow?.packageName?.toString()?.contains(".systemui") == true)
            performGlobalAction(GLOBAL_ACTION_BACK)
    }

    private fun <T> withoutProgressOverlay(operation: () -> T): T {
        val overlay = progressOverlay
        val entry = floatingEntry
        return overlayGate.run(hide = {
            // Always begin suppression on both windows, even when one removal fails.
            val progressHidden = overlay?.suppressForOperation() ?: true
            val entryHidden = entry?.suppressForOperation() ?: true
            check(progressHidden && entryHidden) { "Could not remove SeeTouch overlay windows" }
        }, restore = {
            overlay?.restoreAfterOperation()
            entry?.restoreAfterOperation()
        }, operation = operation)
    }

    fun refreshFloatingEntry() { floatingEntry?.render(TaskController.state.value) }
    fun acceptsEntryVoice(id: Long): Boolean = floatingEntry?.acceptsVoice(id) == true
    fun setEntryVoiceDraft(id: Long, text: String?) { floatingEntry?.voiceDraft(id, text) }

    companion object {
        private const val TAG = "SeeTouchA11y"
        private const val TAP_DURATION_MS = 80L
        private const val LONG_PRESS_DURATION_MS = 800L
        private const val SCREENSHOT_TIMEOUT_S = 5L
        private const val GESTURE_TIMEOUT_S = 5L

        @Volatile
        var instance: SeeTouchAccessibilityService? = null
            private set
    }
}
