package com.seetouch.app.device

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Bitmap
import android.graphics.Path
import android.content.res.Configuration
import android.content.Intent
import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.content.pm.LauncherApps
import android.content.pm.PackageManager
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
import com.seetouch.app.task.TaskStatus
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
    private val launchReads = LaunchReadOrder()
    // Updated and sampled only on the accessibility service main thread.
    private val biliTrail = BiliWindowTrail()

    override fun onCreate() {
        super.onCreate()
        // 某些 OEM（荣耀/Android 17）会在 UI 进程重建后延迟回调 onServiceConnected；
        // 先在 onCreate 里占位，避免主界面把“已授权”误判成“未开启”。
        instance = this
        // #98：服务真正启动即证明授权成功，持久化“曾授权”标记供撤销检测。
        AccessibilityStatus.recordGranted(this)
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        biliTrail.rebind()
        instance = this
        AccessibilityStatus.recordGranted(this)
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
        biliTrail.rebind()
        TaskController.pauseForRecovery("accessibility_unavailable",
            "无障碍服务已断开。请重新开启服务，返回目标应用后显式继续。")
        if (instance === this) instance = null
        return super.onUnbind(intent)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        event ?: return
        val eventWindow = windows.firstOrNull { it.id == event.windowId }
        if (eventWindow?.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) return
        if (event.eventType == AccessibilityEvent.TYPE_WINDOWS_CHANGED ||
            event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            runCatching { observeBiliWindow(event, eventWindow) }.onFailure { biliTrail.leave() }
        }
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
                if (result.safety.status == "unknown" &&
                    (result.window != current || result.safety.unknownCause == "launch_scope_changed")) result = screenInspection()
                val live = activeSafetyWindow()
                if (live?.owner != packageName && result.safety.reason.isNotEmpty() &&
                    (result.safety.status != "unknown" || result.window == live)) {
                    launchReads.report(result, live, activeLaunch()) {
                        TaskController.takeoverFromScan(result.safety.reason, generation, revision)
                    }
                }
            }
        }
        if (event.eventType != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) return
        // 输入法窗口不代表前台 app 切换
        if (pkg.contains("inputmethod") || pkg.contains(".ime")) return
        foregroundPackage = pkg
    }

    override fun onInterrupt() { biliTrail.leave() }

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

    /** Launch verification uses only the live application window, never an earlier foreground event. */
    internal fun activeApplicationPackage(): String? {
        val root = rootInActiveWindow ?: return null
        val window = root.window ?: return null
        if (window.id != root.windowId || !window.isActive || window.type != AccessibilityWindowInfo.TYPE_APPLICATION ||
            window.displayId != Display.DEFAULT_DISPLAY) return null
        return root.packageName?.toString()
    }

    private fun declaredActivity(owner: String, name: String): String? {
        if (name.isBlank() || name.startsWith("android.") || name.startsWith("androidx.")) return null
        return runCatching { packageManager.getActivityInfo(ComponentName(owner, name), 0).name }.getOrNull()
    }

    private fun observeBiliWindow(event: AccessibilityEvent, window: AccessibilityWindowInfo?) {
        if (window?.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD ||
            (window != null && window.displayId != Display.DEFAULT_DISPLAY)) return
        if (event.eventType == AccessibilityEvent.TYPE_WINDOWS_CHANGED) {
            if (event.windowChanges and AccessibilityEvent.WINDOWS_CHANGE_ACTIVE == 0 || window?.isActive != true) return
            val owner = window.root?.packageName?.toString()
            if (window.type == AccessibilityWindowInfo.TYPE_APPLICATION && owner == BiliResultCards.PACKAGE)
                biliTrail.observe(window.id)
            else biliTrail.leave()
            return
        }
        val owner = event.packageName?.toString() ?: return
        val className = event.className?.toString().orEmpty()
        if (window == null) {
            // A disappearing overlay can report a late state event. A declared Activity is
            // still evidence of navigation even if it disappeared before this callback.
            val activity = if (owner == BiliResultCards.PACKAGE || owner == packageName)
                declaredActivity(owner, className) else null
            if (owner == BiliResultCards.PACKAGE && activity != null) biliTrail.observe(event.windowId, activity)
            else if (owner != packageName || activity != null) biliTrail.leave()
            return
        }
        if (window.type == AccessibilityWindowInfo.TYPE_APPLICATION) {
            if (owner == BiliResultCards.PACKAGE) biliTrail.observe(window.id, declaredActivity(owner, className))
            else biliTrail.leave()
        } else if (window.isActive) biliTrail.leave()
    }

    private fun <T> sampleBili(read: () -> T?): T? {
        if (Looper.myLooper() == Looper.getMainLooper()) return runCatching(read).getOrNull()
        val future = java.util.concurrent.FutureTask<T?> { read() }
        if (!overlayHandler.post(future)) return null
        return try { future.get(1200, TimeUnit.MILLISECONDS) } catch (_: Exception) { future.cancel(false); null }
    }

    private fun biliRoot(): AccessibilityNodeInfo? {
        val root = rootInActiveWindow ?: return null
        val window = root.window ?: return null
        if (window.id < 0 || !window.isActive || window.id != root.windowId ||
            window.displayId != Display.DEFAULT_DISPLAY || window.type != AccessibilityWindowInfo.TYPE_APPLICATION) return null
        if (root.packageName?.toString() == BiliResultCards.PACKAGE) return root
        biliTrail.leave()
        return null
    }

    private fun biliMarker(window: Int) =
        biliTrail.marker(window, TaskController.state.value.taskGeneration, TaskController.scanRevision())

    internal fun biliWindowMarker(): Array<String>? = sampleBili { biliRoot()?.let { biliMarker(it.windowId) } }

    internal fun biliIntroTab(expected: String): IntArray? = sampleBili {
        val root = biliRoot() ?: return@sampleBili null
        val window = root.windowId
        val detail = "com.bilibili.ship.theseus.detail.UnitedBizDetailsActivity"
        if (biliMarker(window).joinToString("|") != expected || !biliTrail.isActivity(window, detail)) return@sampleBili null
        val tabs = root.findAccessibilityNodeInfosByViewId(BiliResultCards.PACKAGE + ":id/tab_title")
            .filter { node -> node.windowId == window && node.packageName?.toString() == BiliResultCards.PACKAGE &&
                node.isVisibleToUser && node.isEnabled && !node.isEditable && !node.isPassword &&
                (android.os.Build.VERSION.SDK_INT < 34 || !node.isAccessibilityDataSensitive) &&
                node.className?.toString() == "android.widget.TextView" }
        val tab = tabs.singleOrNull { it.text?.toString() == "简介" } ?: return@sampleBili null
        fun tabPath(node: AccessibilityNodeInfo) = generateSequence(node) { it.parent }.take(3)
            .takeWhile { it.windowId == window && it.packageName?.toString() == BiliResultCards.PACKAGE }.toList()
        val path = tabPath(tab)
        if (path.any { it.isSelected } || tabs.none { other -> other != tab && tabPath(other).any { it.isSelected } })
            return@sampleBili null
        val clickable = path.firstOrNull { it.isClickable } ?: return@sampleBili null
        val rect = android.graphics.Rect().also { tab.getBoundsInScreen(it) }
        val hit = android.graphics.Rect().also { clickable.getBoundsInScreen(it) }
        if (clickable.windowId != window || clickable.packageName?.toString() != BiliResultCards.PACKAGE ||
            !clickable.isVisibleToUser || !clickable.isEnabled || rect.isEmpty || !hit.contains(rect) ||
            biliRoot()?.windowId != window || biliMarker(window).joinToString("|") != expected) return@sampleBili null
        intArrayOf(rect.centerX(), rect.centerY())
    }

    /** Compact active-window tree for model grounding (text/desc/id/bounds/flags/hint). */
    fun uiNodes(limit: Int = 120): Array<String> {
        val root = rootInActiveWindow ?: return emptyArray()
        val out = mutableListOf<String>()
        val seen = HashSet<String>()
        val bili = root.packageName?.toString() == BiliResultCards.PACKAGE
        var biliRoot: BiliResultNode? = null
        var groupingValid = bili
        var visited = 0
        fun clean(value: CharSequence?): String =
            (value?.toString() ?: "").replace('\t', ' ').replace('\n', ' ')
                .replace('"', '\'').trim().take(80)
        fun walk(node: AccessibilityNodeInfo?, depth: Int, parent: BiliResultNode?, index: Int, inResults: Boolean) {
            if (node == null || depth > 30 || visited >= 400 || out.size >= limit) return
            visited++
            val pkg = node.packageName?.toString() ?: ""
            val qualified = if (groupingValid) runCatching { node.viewIdResourceName.orEmpty() }
                .getOrElse { groupingValid = false; "" } else ""
            val biliId = qualified.takeIf { it.startsWith(BiliResultCards.PACKAGE + ":id/") }?.substringAfter('/') ?: ""
            val inResultTree = inResults || biliId == "result_container" || biliId == "search_nested_container"
            val childCount = node.childCount
            val resultNode = if (groupingValid) runCatching {
                val protected = PasswordFields.matches(node.isPassword, node.inputType) ||
                    (android.os.Build.VERSION.SDK_INT >= 34 && node.isAccessibilityDataSensitive)
                val visible = node.isVisibleToUser
                val trusted = pkg == BiliResultCards.PACKAGE && !protected
                val label = if (inResultTree && visible && trusted && !node.isEditable && !node.isShowingHintText) {
                    val raw = node.text
                    if (biliId == "title" && node.className?.toString() == "android.widget.TextView" &&
                        raw != null && raw.length in 1..4096) raw.toString()
                    else if (biliId != "title") listOf(raw, node.contentDescription).firstOrNull {
                        it != null && it.length in 1..12 && it.toString() in BiliResultCards.externalCta
                    }?.toString().orEmpty() else ""
                } else ""
                val scroll = if (biliId in setOf("recycler_view", "search_nested_container", "search_result_layout"))
                    node.actionList.map { it.id } else emptyList()
                val collectionRow = if (parent?.id == "recycler_view") node.collectionItemInfo?.rowIndex else null
                val spokenTitle = if (!inResultTree && visible && trusted && !node.isEditable && !node.isShowingHintText &&
                    node.isClickable && qualified.isEmpty() && node.className?.toString() == "android.view.ViewGroup") {
                    BiliResultCards.spokenTitle(node.contentDescription)
                } else ""
                BiliResultNode(biliId, childCount, index, visible, node.isClickable, trusted, label,
                    AccessibilityNodeInfo.ACTION_SCROLL_FORWARD in scroll,
                    AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD in scroll, collectionRow, spokenTitle).also {
                    if (parent == null) biliRoot = it else parent.children.add(it)
                }
            }.getOrElse { groupingValid = false; null } else null
            if (pkg != "com.android.systemui" && pkg != packageName && node.isVisibleToUser) {
                val password = PasswordFields.matches(node.isPassword, node.inputType)
                val showingHint = !password && node.isEditable && node.isShowingHintText
                val text = if (password || showingHint) "" else clean(node.text)
                val desc = if (password) "" else clean(node.contentDescription)
                val hint = when {
                    password -> ""
                    showingHint -> clean(node.hintText ?: node.text)
                    else -> clean(node.hintText)
                }
                val id = node.viewIdResourceName?.substringAfterLast('/') ?: ""
                val clickable = node.isClickable
                val scrollable = node.isScrollable
                val editable = node.isEditable
                val klass = node.className?.toString()?.substringAfterLast('.') ?: ""
                val dialogContainer = klass.endsWith("Dialog") || id == "parentPanel"
                // Include checkbox state even when the enclosing row owns the click.
                val checked = if (password) null else node.isChecked.takeIf { it || node.isCheckable }
                val selected = !password && node.isSelected
                if (text.isNotEmpty() || desc.isNotEmpty() || hint.isNotEmpty() || clickable ||
                    scrollable || editable || password || checked != null || selected || dialogContainer) {
                    val rect = android.graphics.Rect()
                    node.getBoundsInScreen(rect)
                    if (rect.width() > 0 && rect.height() > 0) {
                        val flags = UiNodeFlags.encode(clickable, scrollable, editable,
                            node.isFocused, password, showingHint = showingHint, checked = checked,
                            selected = selected, enabled = node.isEnabled)
                        // Bili result metadata follows the tenth (hint) column.
                        val line = listOf(
                            text, desc, id, klass,
                            rect.left, rect.top, rect.right, rect.bottom, flags, hint,
                        ).joinToString("\t")
                        if (seen.add(line)) {
                            resultNode?.outputRow = out.size
                            out.add(line)
                        }
                    }
                }
            }
            for (i in 0 until childCount) {
                if (out.size >= limit || visited >= 400) break
                walk(node.getChild(i), depth + 1, resultNode, i, inResultTree)
            }
        }
        walk(root, 0, null, 0, false)
        if (groupingValid && activeSafetyWindow() == SafetyWindow(BiliResultCards.PACKAGE, root.windowId)) {
            biliRoot?.let(BiliResultCards::labels)?.forEach { (row, label) ->
                out[row] += "\t" + label.role + "\t" + org.json.JSONObject.quote(label.title) + "\t" + label.listStart
            }
        }
        return out.toTypedArray()
    }

    internal fun launchApprovedApp(target: String, start: () -> Unit) = controlled {
        startTracked(target, activeSafetyWindow(), start)
    }

    private fun startTracked(target: String, source: SafetyWindow?, start: () -> Unit): Boolean {
        // Install the deadline under the final dispatch lock, before Android emits launch events.
        observeLaunch(target, source)
        try {
            start()
            return true
        } catch (failure: Exception) {
            launchWait = null
            if (failure is ActivityNotFoundException || failure is SecurityException) return false
            throw failure
        }
    }

    private fun observeLaunch(target: String?, source: SafetyWindow?): LaunchSafetyWait =
        LaunchSafetyWait(target, source, TaskController.state.value.taskGeneration,
            TaskController.scanRevision(), SystemClock.elapsedRealtime() + LaunchSafetyWait.windowMs(target)).also { launchWait = it }

    private fun activeLaunch(): LaunchSafetyWait? = launchWait?.takeIf {
        it.generation == TaskController.state.value.taskGeneration && it.revision == TaskController.scanRevision()
    }

    /** Only the resolved default HOME, on the display we observe. Never use cached foreground events. */
    private fun readHomeBinding(source: String, scanned: SafetyWindow?, expected: String? = null): String {
        val state = TaskController.state.value
        if (!TaskController.isRunning || state.status != TaskStatus.RUNNING) return "changed"
        val rotation = displayRotation()
        val revision = TaskController.scanRevision()
        val prior = expected?.split('|')
        if (prior != null && (prior.size != 6 || prior[0] != source || prior[3] != rotation.toString() ||
                prior[4] != state.taskGeneration.toString() || prior[5] != revision.toString())) return "changed"
        val home = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
        val pm = packageManager
        val resolved = pm.resolveActivity(home, PackageManager.MATCH_DEFAULT_ONLY)?.activityInfo ?: return "changed"
        if (resolved.packageName != source || (prior != null && prior[1] != resolved.name)) return "changed"
        // A resolver UI is not a default home activity.
        if (pm.queryIntentActivities(home.setPackage(source), PackageManager.MATCH_DEFAULT_ONLY)
                .none { it.activityInfo.name == resolved.name }) return "changed"
        if (scanned != null && scanned.owner != source && scanned.owner != packageName) return "changed"
        if (scanned?.owner == source && scanned.id >= 0 && prior != null && scanned.id.toString() != prior[2]) return "changed"
        val root = rootInActiveWindow ?: return "unavailable"
        val owner = root.packageName?.toString() ?: return "unavailable"
        if (owner != source && owner != packageName) return "changed"
        if (owner == source && prior != null && root.windowId >= 0 && root.windowId.toString() != prior[2]) return "changed"
        val window = root.window ?: return "unavailable"
        if (window.displayId != Display.DEFAULT_DISPLAY) return "changed"
        if (owner == packageName) {
            return if (window.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) "overlay" else "changed"
        }
        if (window.type != AccessibilityWindowInfo.TYPE_APPLICATION ||
            (prior != null && window.id >= 0 && window.id.toString() != prior[2])) return "changed"
        if (!window.isActive || scanned == null || scanned.owner != source || scanned.id < 0 ||
            root.windowId != scanned.id || window.id != scanned.id) return "unavailable"
        return listOf(source, resolved.name, window.id, rotation, state.taskGeneration, revision).joinToString("|")
    }

    // HOME icon CLICK callers require the original nullable token contract.
    private fun liveHomeToken(source: String, scanned: SafetyWindow?): String? =
        readHomeBinding(source, scanned).takeIf { '|' in it }

    internal fun homeWindowToken(source: String): String? = runCatching {
        liveHomeToken(source, activeSafetyWindow())
    }.getOrNull()

    internal fun checkHomeWindow(source: String, expected: String): String = runCatching {
        if ('|' !in expected) return@runCatching "changed"
        when (val observed = readHomeBinding(source, activeSafetyWindow(), expected)) {
            expected -> "same"
            "unavailable", "overlay" -> observed
            else -> "changed"
        }
    }.getOrDefault("unavailable")

    private fun packageLaunchIntent(target: String): Intent? =
        packageManager.getLaunchIntentForPackage(target)?.takeIf { intent ->
            intent.action == Intent.ACTION_MAIN && intent.categories == setOf(Intent.CATEGORY_LAUNCHER) &&
                intent.component?.packageName == target && intent.data == null && intent.type == null &&
                intent.selector == null && intent.clipData == null && intent.extras?.isEmpty != false
        }

    internal fun homeLaunchComponent(target: String): String? = runCatching {
        packageLaunchIntent(target)?.component?.flattenToString()
    }.getOrNull()

    internal fun startHomeApp(source: String, token: String, target: String, component: String): String {
        if ('|' !in token) return "changed"
        // A fresh, complete inspection of the bound window. Keep traversal outside the task control lock.
        val scan = screenInspection(requireCompleteTree = true)
        if (scan.safety.status != "clear") return scan.safety.status
        return TaskController.withDeviceAction {
            val intent = packageLaunchIntent(target)
            if (intent == null || intent.component?.flattenToString() != component ||
                readHomeBinding(source, scan.window, token) != token) return@withDeviceAction "changed"
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
            if (startTracked(target, scan.window) { startActivity(intent) }) "started" else "unavailable"
        }
    }

    fun screenSafety(): ScreenSafety = screenInspection().safety

    private fun activeSafetyWindow(): SafetyWindow? = try {
        rootInActiveWindow?.let { root -> root.packageName?.let { SafetyWindow(it.toString(), root.windowId) } }
    } catch (_: Exception) { null }

    private fun screenInspection(requireCompleteTree: Boolean = false): WindowScan {
        val began = SystemClock.elapsedRealtime()
        var firstUnknown: String? = null
        fun observe(): WindowScan {
            val ticket = activeLaunch()?.takeIf { began < it.deadlineMs }?.let(launchReads::begin)
            val scan = inspectActiveWindow(allowIncompleteWebTree = !requireCompleteTree && ticket == null)
                .verified(activeSafetyWindow()).copy(read = ticket)
            if (firstUnknown == null && scan.safety.status == "unknown") firstUnknown = scan.safety.unknownCause
            return scan
        }
        val result = if (Looper.myLooper() == Looper.getMainLooper()) observe() else
            ScreenSafetyScanner.settled(::observe, Thread::sleep, SystemClock::elapsedRealtime, launch = ::activeLaunch,
                onLateWindow = { inspected, destination ->
                Log.i(TAG, "launch window recheck inspected=${inspected?.id} destination=${destination.id}")
            })
        launchReads.completed(result, activeLaunch())
        if (firstUnknown != null) Log.i(TAG, "screen scan first=$firstUnknown final=${result.safety.status}" +
            " cause=${result.safety.unknownCause} window=${result.window?.id} ms=${SystemClock.elapsedRealtime() - began}")
        return result
    }

    private fun inspectActiveWindow(allowIncompleteWebTree: Boolean): WindowScan {
        var window: SafetyWindow? = null
        var firstMissingParent = true
        val check = try {
            val root = rootInActiveWindow ?: return WindowScan(null, ScreenSafety.unknown("no_root"))
            val pkg = root.packageName?.toString() ?: return WindowScan(null, ScreenSafety.unknown("no_owner"))
            window = SafetyWindow(pkg, root.windowId)
            SystemWindowPolicy.issue(pkg, foregroundClass)?.let {
                return WindowScan(window, ScreenSafety("sensitive", it.reason))
            }
            // Wait for the overlay to release focus before classifying the target window.
            if (pkg == packageName && root.window?.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY)
                return WindowScan(window, ScreenSafety.unknown("own_overlay"))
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
            }, children = { node -> (0 until node.childCount).map { node.getChild(it) } },
                refreshMissingParent = { node ->
                    val refreshed = node.refresh() && node.windowId == root.windowId && node.packageName?.toString() == pkg
                    if (firstMissingParent) {
                        firstMissingParent = false
                        Log.i(TAG, "incomplete list parent=${node.className} count=${node.childCount} " +
                            "visible=${node.isVisibleToUser} refreshed=$refreshed")
                    }
                    refreshed
                }, isWebView = { node ->
                    allowIncompleteWebTree && node.className?.toString() == "android.webkit.WebView"
                })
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
                launchWait = null
                item.performAction(AccessibilityNodeInfo.ACTION_CLICK).also {
                    Log.d(TAG, "DocumentsUI item activation acknowledged=$it")
                }
            }
        }
        val homeTap = homeTapObservation(pkg, x.toInt(), y.toInt())
        val path = Path().apply { moveTo(x, y) }
        dispatchUnobstructedGesture(
            GestureDescription.Builder()
                .addStroke(GestureDescription.StrokeDescription(path, 0, TAP_DURATION_MS))
                .build(), homeTap
        )
    }

    private data class HomeTapObservation(val window: SafetyWindow, val token: String, val target: String?)

    /** A matching launcher label predicts a destination for reinspection only. A shortcut
     * may present the very same label, so the original coordinate gesture is preserved. */
    private fun homeTapObservation(owner: String?, x: Int, y: Int): HomeTapObservation? = runCatching {
        val source = activeSafetyWindow() ?: return null
        if (owner != source.owner) return null
        val token = liveHomeToken(source.owner, source) ?: return null
        val scan = screenInspection(requireCompleteTree = true)
        if (scan.window != source || scan.safety.status != "clear") return null
        val root = rootInActiveWindow ?: return null
        if (root.windowId != source.id || root.packageName?.toString() != source.owner) return null
        HomeTapObservation(source, token, runCatching { expectedIconTarget(root, source, x, y) }.getOrNull())
    }.getOrNull()

    private fun expectedIconTarget(root: AccessibilityNodeInfo, source: SafetyWindow, x: Int, y: Int): String? {
        val icon = root.findAccessibilityNodeInfosByViewId("${source.owner}:id/icon").singleOrNull {
            it.windowId == source.id && it.packageName?.toString() == source.owner && it.isVisibleToUser &&
                it.isEnabled && it.isClickable && !it.isEditable && !it.isPassword && !it.isCheckable &&
                it.childCount == 0 && it.className?.toString() == "android.widget.TextView" && covers(it, x, y)
        } ?: return null
        val label = icon.text?.toString() ?: return null
        val component = launchComponentForIcon(label, icon.contentDescription?.toString()) {
            getSystemService(LauncherApps::class.java)?.getActivityList(null, android.os.Process.myUserHandle())
                .orEmpty().asSequence().filter { it.label?.toString() == label }.map { it.componentName.flattenToString() }
        } ?: return null
        val target = component.substringBefore('/')
        if (target == source.owner || homeLaunchComponent(target) != component) return null
        return target
    }

    private fun covers(node: AccessibilityNodeInfo, x: Int, y: Int): Boolean =
        android.graphics.Rect().also { node.getBoundsInScreen(it) }.contains(x, y)

    private fun documentItemAt(x: Int, y: Int): AccessibilityNodeInfo? {
        val root = rootInActiveWindow ?: return null
        val pkg = root.packageName?.toString()
        val row = documentRowIds(pkg).flatMap { root.findAccessibilityNodeInfosByViewId(it) }
            .distinct().singleOrNull { it.windowId == root.windowId && it.packageName?.toString() == pkg &&
                it.isEnabled && it.isVisibleToUser && it.isClickable && covers(it, x, y) }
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

    private fun dispatchUnobstructedGesture(gesture: GestureDescription, homeTap: HomeTapObservation? = null): Boolean {
        val latch = CountDownLatch(1)
        var ok = false
        var observed: LaunchSafetyWait? = null
        return try {
            val dispatched = controlled(blockOwnUi = true) {
                if (homeTap != null && liveHomeToken(homeTap.window.owner, activeSafetyWindow()) == homeTap.token)
                    observed = observeLaunch(homeTap.target, homeTap.window)
                else launchWait = null
                dispatchGesture(gesture, object : GestureResultCallback() {
                    override fun onCompleted(g: GestureDescription?) {
                        ok = true
                        latch.countDown()
                    }
                    override fun onCancelled(g: GestureDescription?) { latch.countDown() }
                }, null)
            }
            dispatched && latch.await(GESTURE_TIMEOUT_S, TimeUnit.SECONDS) && ok
        } finally {
            if (!ok && observed != null && launchWait === observed) launchWait = null
        }
    }

    // ------------------------- 文本输入 -------------------------

    /** 向当前焦点输入框写入文本(替换原内容),支持中文。 */
    fun setTextOnFocused(text: String): Boolean = textDispatchStatus(text) in setOf("completed", "already_equal")

    fun textDispatchStatus(text: String): String = withoutProgressOverlay { setUnobstructedText(text) }

    /** 在焦点输入框触发 IME 回车/搜索键,提交输入内容(#95)。 */
    fun pressEnter(): Boolean = withoutProgressOverlay {
        controlled(blockOwnUi = true) {
            // 与 setUnobstructedText 一样在派发时重新解析焦点,不复用旧节点。
            val node = findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return@controlled false
            if (!node.refresh() || !node.isEditable || !node.isFocused) return@controlled false
            if (PasswordFields.matches(node.isPassword, node.inputType)) {
                if (TaskController.isRunning) TaskController.requestTakeover(ScreenSafety.PASSWORD_REASON)
                error("Sensitive focused field requires human takeover")
            }
            // minSdk=30,IME 回车动作恒可用。
            node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
        }
    }

    /** 软键盘(输入法)是否可见,供 Python 侧写入观测(#95)。 */
    fun isImeVisible(): Boolean = runCatching {
        windows.any { it.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD }
    }.getOrDefault(false)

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
        var title: AccessibilityNodeInfo? = null
        val outcome = controlled(blockOwnUi = true) {
            // Resolve focus at dispatch time. Never reuse a node captured before
            // the safety scan or fall back to a different editable field.
            val root = rootInActiveWindow ?: return@controlled "no_focused_input"
            val node = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return@controlled "no_focused_input"
            if (!node.refresh() || !node.isEnabled || !node.isEditable || !node.isFocused || !node.isVisibleToUser ||
                node.windowId != root.windowId || node.packageName?.toString() != root.packageName?.toString())
                return@controlled "no_focused_input"
            if (PasswordFields.matches(node.isPassword, node.inputType)) {
                if (TaskController.isRunning) TaskController.requestTakeover(ScreenSafety.PASSWORD_REASON)
                error("Sensitive focused field requires human takeover")
            }
            if (node.packageName?.toString() == NOTE_PACKAGE && node.viewIdResourceName in setOf(NOTE_BODY, NOTE_TITLE)) {
                if (activeApplicationPackage() != NOTE_PACKAGE) return@controlled "no_focused_input"
                if (!node.isShowingHintText && node.text?.toString() == text) return@controlled "already_equal"
                // Notally 6.2's body discards ACTION_SET_TEXT replacements. Leave
                // the field untouched so the caller can select an appropriate next step.
                if (node.viewIdResourceName == NOTE_BODY) return@controlled "note_body_unsupported"
                if (!node.isShowingHintText && !node.text.isNullOrEmpty()) return@controlled "note_title_not_empty"
                title = node
            }
            val args = Bundle().apply {
                putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
            }
            launchWait = null
            if (node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) "completed"
            else if (title != null) "note_write_unverified" else "unknown"
        }
        val target = title ?: return outcome
        if (outcome != "completed") return outcome
        val deadline = SystemClock.elapsedRealtime() + 1200
        while (SystemClock.elapsedRealtime() < deadline) {
            val verified = controlled(blockOwnUi = true) {
                if (activeApplicationPackage() != NOTE_PACKAGE) return@controlled null
                val field = rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: return@controlled null
                if (field != target || !field.refresh() || field.viewIdResourceName != NOTE_TITLE ||
                    field.packageName?.toString() != NOTE_PACKAGE || !field.isFocused || !field.isVisibleToUser ||
                    !field.isEditable || PasswordFields.matches(field.isPassword, field.inputType)) return@controlled null
                !field.isShowingHintText && field.text?.toString() == text
            } ?: break
            if (verified) return "completed"
            Thread.sleep(60)
        }
        return "note_write_unverified"
    }

    // ------------------------- 全局导航 -------------------------

    fun pressBack(): Boolean = withoutProgressOverlay { controlled { launchWait = null; performGlobalAction(GLOBAL_ACTION_BACK) } }

    // The app's task entry uses HOME to leave its own window before observing.
    // This narrow navigation exception never permits screenshots or text input.
    fun pressHome(): Boolean = withoutProgressOverlay { controlled(leaveOwnUi = true) {
        launchWait = null
        performGlobalAction(GLOBAL_ACTION_HOME)
    } }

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
        private const val NOTE_PACKAGE = "com.omgodse.notally"
        private const val NOTE_BODY = "$NOTE_PACKAGE:id/EnterBody"
        private const val NOTE_TITLE = "$NOTE_PACKAGE:id/EnterTitle"
        private const val TAG = "SeeTouchA11y"
        private const val TAP_DURATION_MS = 80L
        private const val LONG_PRESS_DURATION_MS = 800L
        private const val SCREENSHOT_TIMEOUT_S = 5L
        private const val GESTURE_TIMEOUT_S = 5L

        /** 活动窗口根节点为空时的重试间隔，累计约 2.1s 覆盖浏览器冷启动加载。 */
        private val ROOT_RETRY_DELAYS_MS = longArrayOf(150L, 250L, 400L, 600L, 700L)

        @Volatile
        var instance: SeeTouchAccessibilityService? = null
            private set
    }
}
