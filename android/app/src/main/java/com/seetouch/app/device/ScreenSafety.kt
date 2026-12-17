package com.seetouch.app.device

/**
 * Fixed labels only: neither the bridge nor audit contains field values.
 *
 * Keep reason empty for a clear screen: the adapters interpret any reason as
 * a takeover request.
 */
data class ScreenSafety(val status: String, val reason: String = "", val unknownCause: String = "") {
    companion object {
        const val PASSWORD_REASON = "检测到密码输入，请在目标应用中手动完成验证。进入普通页面后，点击“继续”。"
        const val UNKNOWN_REASON = "无法完整检查当前界面，已停止自动操作。请手动检查，进入普通页面后再继续。"
        fun unknown(cause: String = "unavailable") = ScreenSafety("unknown", UNKNOWN_REASON, cause)
    }
}

internal object PasswordFields {
    // InputType masks, kept pure so JVM tests do not rely on android.jar stubs.
    fun matches(password: Boolean, inputType: Int): Boolean {
        val cls = inputType and 0x0f
        val variation = inputType and 0xff0
        return password || (cls == 1 && variation in setOf(0x80, 0x90, 0xe0)) ||
            (cls == 2 && variation == 0x10)
    }
}

internal data class SafetyWindow(val owner: String, val id: Int)
internal data class WindowScan(val window: SafetyWindow?, val safety: ScreenSafety,
                              val inspectedWindow: SafetyWindow? = window, val read: LaunchRead? = null) {
    fun verified(current: SafetyWindow?): WindowScan =
        if (safety.status == "sensitive" || window == current) this
        else WindowScan(current, ScreenSafety.unknown("window_changed"), inspectedWindow)
}

internal data class LaunchSafetyWait(val target: String?, val source: SafetyWindow?, val generation: Long, val revision: Long,
                                     val deadlineMs: Long) {
    companion object {
        fun windowMs(target: String?) = if (target == null) 6000L else 18000L
    }
}

internal data class LaunchRead(val scope: LaunchSafetyWait, val sequence: Long)

/** An older asynchronous scan must not publish a stale unknown after a newer full check.
 * Never reuse a prior clear for a mandatory read, a different window, or a sensitive finding. */
internal class LaunchReadOrder {
    private var sequence = 0L
    private var latest: WindowScan? = null

    @Synchronized fun begin(scope: LaunchSafetyWait) = LaunchRead(scope, ++sequence)

    @Synchronized fun completed(scan: WindowScan, current: LaunchSafetyWait?) {
        val read = scan.read ?: return
        if (read.scope === current && read.sequence > (latest?.read?.sequence ?: 0L)) latest = scan
    }

    @Synchronized fun report(scan: WindowScan, live: SafetyWindow?, current: LaunchSafetyWait?, takeover: () -> Unit) {
        val last = latest
        val read = scan.read
        val lastRead = last?.read
        if (scan.safety.status == "unknown" && read != null && last?.safety?.status == "clear" &&
            lastRead != null && lastRead.scope === current && read.scope === current && lastRead.sequence > read.sequence &&
            live != null && live.id >= 0 && live.owner == read.scope.target && live == scan.window &&
            live == last.window && live == last.inspectedWindow) return
        takeover()
    }
}

/** Only an unambiguous launcher label can identify an expected destination. */
internal fun launchComponentForIcon(text: String, description: String?, matches: () -> Sequence<String>): String? =
    if (text.isBlank() || text != description) null else matches().distinct().singleOrNull()

/** Checks a bounded tree; only ordinary WebView descendants may be incomplete. */
internal object ScreenSafetyScanner {
    /** Transitions can temporarily detach a root or a child. Each retry must
     * fetch a fresh tree; only a complete inspection can return clear. */
    fun settled(inspect: () -> WindowScan, wait: (Long) -> Unit, now: () -> Long,
                launch: () -> LaunchSafetyWait?, onLateWindow: (SafetyWindow?, SafetyWindow) -> Unit = { _, _ -> }): WindowScan {
        val delays = longArrayOf(100, 200, 350, 500)
        var retries = 0
        val startedDuring = launch()?.takeIf { now() < it.deadlineMs }
        var awaiting: LaunchSafetyWait? = null
        var observedOwner: String? = null
        var rechecking: SafetyWindow? = null
        val destinationWindows = mutableSetOf<SafetyWindow>()
        var lastDestination: SafetyWindow? = null
        while (true) {
            var result = inspect()
            if (result.safety.status == "sensitive") return result
            val currentLaunch = launch()
            val owner = result.window?.owner
            val expected = awaiting
            val scope = expected ?: startedDuring
            if (scope != null && scope !== currentLaunch)
                return WindowScan(result.window, ScreenSafety.unknown("launch_scope_changed"))
            if (rechecking != null && (result.window != rechecking || result.inspectedWindow != rechecking))
                return WindowScan(result.window, ScreenSafety.unknown("launch_target_changed"))
            if (scope?.target != null) {
                if (listOfNotNull(result.inspectedWindow, result.window).any {
                        it != scope.source && (it.owner != scope.target || it.id < 0)
                    }) return WindowScan(result.window, ScreenSafety.unknown("launch_target_changed"))
                val window = result.window
                if (window != null && window != scope.source && window != lastDestination) {
                    if (!destinationWindows.add(window) || destinationWindows.size > 3)
                        return WindowScan(window, ScreenSafety.unknown("launch_window_churn"))
                    lastDestination = window
                }
            }
            // A tap on the verified default HOME may have no labeled icon. After an
            // incomplete scan, bind reinspection to the first observed new owner.
            if (expected != null && expected.target == null && observedOwner == null &&
                owner != null && owner != expected.source?.owner) observedOwner = owner
            if (expected != null && owner != null && owner != (expected.target ?: observedOwner)) {
                if (result.window != expected.source)
                    return WindowScan(result.window, ScreenSafety.unknown("launch_target_changed"))
                // The source may briefly regain focus before Android attaches the target.
                result = WindowScan(result.window, ScreenSafety.unknown("launch_source_visible"))
            }
            if (result.safety.status != "unknown") return result
            val time = now()
            // A Binder read begun during a launch can outlast its deadline. When it
            // returns, verified() may have identified the destination without ever
            // inspecting its tree. Give that exact new window one immediate read.
            // A stable unknown, another owner or another window gets no extension.
            if (scope != null && time >= scope.deadlineMs && result.safety.unknownCause == "window_changed") {
                val destination = result.window ?: return result
                val inspected = result.inspectedWindow
                val firstOwner = inspected?.takeUnless { it == scope.source }?.owner
                val target = scope.target ?: observedOwner ?: firstOwner ?: destination.owner
                if (destination.id < 0 || destination == inspected || destination.owner == scope.source?.owner ||
                    destination.owner != target || (firstOwner != null && firstOwner != target)) return result
                onLateWindow(inspected, destination)
                val fresh = inspect()
                if (fresh.safety.status == "sensitive") return fresh
                if (launch() !== scope)
                    return WindowScan(fresh.window, ScreenSafety.unknown("launch_scope_changed"))
                if (fresh.window != destination || fresh.inspectedWindow != destination)
                    return WindowScan(fresh.window, ScreenSafety.unknown("launch_target_changed"))
                return fresh
            }
            if (currentLaunch != null && time < currentLaunch.deadlineMs &&
                (owner == null || owner == currentLaunch.target ||
                    (currentLaunch.target == null && owner != currentLaunch.source?.owner))) {
                awaiting = currentLaunch
                if (currentLaunch.target == null && owner != null) observedOwner = owner
            }
            val baseline = delays.getOrNull(retries++)
            // A launcher without an identifiable icon has a shorter discovery budget.
            // Once a destination is bound, let a loading list finish in that same
            // window only, capped by the existing identified-app launch deadline.
            val budget = awaiting?.let { waitScope ->
                val remaining = waitScope.deadlineMs - time
                val window = result.window
                if (remaining <= 0 && waitScope.target == null && window != null && window.id >= 0 &&
                    window == result.inspectedWindow && window.owner == observedOwner &&
                    window.owner != waitScope.source?.owner && result.safety.unknownCause == "missing_child") {
                    rechecking = window
                    remaining + LaunchSafetyWait.windowMs(window.owner) - LaunchSafetyWait.windowMs(null)
                } else remaining
            }
            val delay = if (budget == null) baseline ?: 0L else minOf(baseline ?: 800L, budget)
            if (delay <= 0) return result
            wait(delay)
        }
    }

    private data class PendingNode<T>(val node: T, val depth: Int, val inWebTree: Boolean)

    fun <T : Any> inspect(root: T?, read: (T) -> SensitiveScreenDetector.Node,
                         children: (T) -> List<T?>, maxNodes: Int = 400, maxDepth: Int = 30,
                         refreshMissingParent: (T) -> Boolean = { false },
                         isWebView: (T) -> Boolean = { false }): ScreenSafety {
        if (root == null) return ScreenSafety.unknown("no_root")
        val nodes = mutableListOf<SensitiveScreenDetector.Node>()
        fun result(unknownCause: String? = null): ScreenSafety {
            val reason = SensitiveScreenDetector.reason(nodes)
            return when {
                reason != null -> ScreenSafety("sensitive", reason)
                unknownCause != null -> ScreenSafety.unknown(unknownCause)
                else -> ScreenSafety("clear")
            }
        }
        return try {
            val stack = ArrayDeque<PendingNode<T>>()
            stack.add(PendingNode(root, 0, false))
            while (stack.isNotEmpty()) {
                val (node, depth, inWebTree) = stack.removeLast()
                if (nodes.size >= maxNodes) return result("node_limit")
                if (depth > maxDepth) {
                    if (inWebTree) continue
                    return result("depth_limit")
                }
                val webContent = inWebTree || isWebView(node)
                var data = read(node)
                if (data.password) return ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON)
                var kids = children(node)
                // Refresh a parent once before treating a missing child as an incomplete read.
                if (kids.any { it == null } && refreshMissingParent(node)) {
                    val fresh = read(node)
                    if (fresh.password) return ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON)
                    if (fresh != data) {
                        SensitiveScreenDetector.reason(nodes + data)?.let { return ScreenSafety("sensitive", it) }
                        data = fresh
                    }
                    kids = children(node)
                }
                nodes.add(data)
                for (child in kids) {
                    if (child == null) {
                        if (webContent) continue
                        return result("missing_child")
                    }
                    if (stack.size + nodes.size >= maxNodes) {
                        if (webContent) break
                        return result("node_limit")
                    }
                    stack.add(PendingNode(child, depth + 1, webContent))
                }
            }
            result()
        } catch (_: Exception) { ScreenSafety.unknown("node_read_failed") }
    }
}
