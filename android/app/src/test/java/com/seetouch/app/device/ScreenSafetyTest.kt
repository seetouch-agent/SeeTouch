package com.seetouch.app.device

import org.junit.Assert.*
import org.junit.Test

class ScreenSafetyTest {
    private data class Node(val password: Boolean = false, val text: String = "搜索",
                            val kids: List<Node?> = emptyList(), val webView: Boolean = false)
    private fun inspect(root: Node?, maxNodes: Int = 400, maxDepth: Int = 30, allowIncompleteWebTree: Boolean = false) =
        ScreenSafetyScanner.inspect(root, { SensitiveScreenDetector.Node(it.text, it.password, true) },
            { it.kids }, maxNodes, maxDepth, isWebView = { allowIncompleteWebTree && it.webView })

    @Test fun missingRootIsUnknown() { assertEquals("unknown", inspect(null).status) }
    @Test fun drawerTapCanObserveOnlyOneExactLaunchableComponent() {
        val component = "tv.danmaku.bili/.Main"
        assertEquals(component, launchComponentForIcon("哔哩哔哩", "哔哩哔哩") { sequenceOf(component) })
        assertNull(launchComponentForIcon("哔哩哔哩", "打开收藏") { error("shortcut queried") })
        assertNull(launchComponentForIcon("", "") { error("empty label queried") })
        assertNull(launchComponentForIcon("哔哩哔哩", "哔哩哔哩") { emptySequence() })
        assertNull(launchComponentForIcon("哔哩哔哩", "哔哩哔哩") { sequenceOf(component, "other/.Main") })
    }

    @Test fun drawerTapRescansColdDestinationWithoutReplayingGestureOrReleasingSensitiveWindows() {
        val cold = duringLaunch { t -> WindowScan(splash,
            if (t < 2000) ScreenSafety.unknown("missing_child") else ScreenSafety("clear")) }
        assertEquals("clear", cold.first.safety.status)
        assertTrue(cold.second in 2000..6000)
        for (owner in listOf(splash, SafetyWindow("com.android.systemui", 14))) {
            val stopped = duringLaunch { t -> if (t == 0L) WindowScan(null, ScreenSafety.unknown("no_root"))
                else WindowScan(owner, ScreenSafety("sensitive", "manual")) }
            assertEquals("sensitive", stopped.first.safety.status)
            assertEquals(100L, stopped.second)
        }
    }
    @Test fun transientTreeSettlesButPasswordAndPersistentUnknownStayBlocked() {
        fun run(vararg statuses: String): Pair<String, Int> {
            var reads = 0
            val check = ScreenSafetyScanner.settled(
                { WindowScan(null, ScreenSafety(statuses[minOf(reads++, statuses.lastIndex)])) },
                {}, { 0L }, { null })
            return check.safety.status to reads
        }
        assertEquals("clear" to 2, run("unknown", "clear"))
        assertEquals("unknown" to 5, run("unknown"))
        assertEquals("sensitive" to 2, run("unknown", "sensitive", "clear"))
        assertEquals("sensitive" to 1, run("sensitive", "clear"))
    }
    private val splash = SafetyWindow("app.example", 12)
    private val home = SafetyWindow("app.example", 13)
    private val source = SafetyWindow("launcher.example", 2)
    private val launch = LaunchSafetyWait(home.owner, source, generation = 1, revision = 2, deadlineMs = 6000)

    private fun duringLaunch(lease: (Long) -> LaunchSafetyWait? = { launch },
                             inspect: (Long) -> WindowScan): Pair<WindowScan, Long> {
        var time = 0L
        val result = ScreenSafetyScanner.settled({ inspect(time) }, { time += it }, { time }, { lease(time) })
        return result to time
    }

    @Test fun slowColdLaunchRequiresCompleteCurrentTargetTree() {
        val (result, time) = duringLaunch { t ->
            when {
                t < 100L -> WindowScan(null, ScreenSafety.unknown("no_root"))
                t < 350L -> WindowScan(source, ScreenSafety("clear"))
                t < 1800L -> WindowScan(splash, ScreenSafety.unknown("missing_child")).verified(home)
                else -> WindowScan(home, ScreenSafety("clear"))
            }
        }
        assertEquals(home, result.window)
        assertEquals("clear", result.safety.status)
        assertTrue(time in 1800..6000)
        assertEquals("window_changed", WindowScan(splash, ScreenSafety("clear")).verified(home).safety.unknownCause)
    }

    @Test fun approvedLaunchDoesNotReleaseOtherWindowsOrExpiredControl() {
        val permission = SafetyWindow("com.android.permissioncontroller", 14)
        val result = duringLaunch { t ->
            if (t == 0L) WindowScan(null, ScreenSafety.unknown("no_root"))
            else WindowScan(permission, ScreenSafety("clear"))
        }.first
        assertEquals("launch_target_changed", result.safety.unknownCause)
        val interrupted = duringLaunch({ if (it == 0L) launch else null }) { t ->
            WindowScan(home, if (t == 0L) ScreenSafety.unknown("missing_child") else ScreenSafety("clear"))
        }.first
        assertEquals("launch_scope_changed", interrupted.safety.unknownCause)
    }

    @Test fun coldLaunchDoesNotExtendDeadlineOrWaitPastSensitiveResult() {
        val persistent = duringLaunch { WindowScan(home, ScreenSafety.unknown("node_limit")) }
        assertEquals(6000L, persistent.second)
        assertEquals("node_limit", persistent.first.safety.unknownCause)
        val sensitive = duringLaunch { t ->
            WindowScan(home, if (t < 100L) ScreenSafety.unknown("no_root")
                else ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON))
        }
        assertEquals(100L, sensitive.second)
        assertEquals(ScreenSafety.PASSWORD_REASON, sensitive.first.safety.reason)
    }

    // The observed Android trace spent 11035 ms in the scan. After an empty
    // root, a Binder read for the splash returned against a new activity window.
    private fun lateWindow(scope: LaunchSafetyWait, old: SafetyWindow?, arrival: SafetyWindow,
                           fresh: WindowScan, invalidateOnFinalRead: Boolean = false): Pair<WindowScan, Int> {
        var ms = 0L
        var reads = 0
        var active: LaunchSafetyWait? = scope
        val result = ScreenSafetyScanner.settled({
            when (++reads) {
                1 -> WindowScan(null, ScreenSafety.unknown("no_root"))
                2 -> {
                    ms = 11035L
                    WindowScan(old, ScreenSafety.unknown("missing_child")).verified(arrival)
                }
                3 -> {
                    if (invalidateOnFinalRead) active = null
                    fresh
                }
                else -> error("Rechecked beyond the one new window")
            }
        }, { ms += it }, { ms }, { active })
        return result to reads
    }

    @Test fun slowOpenAndHomeTapReadTheNewTargetBeforeRequestingTakeover() {
        for (scope in listOf(launch, launch.copy(target = null))) {
            for (old in listOf(null, source, splash)) {
                val (result, reads) = lateWindow(scope, old, home, WindowScan(home, ScreenSafety("clear")))
                assertEquals(3, reads)
                assertEquals(home, result.inspectedWindow)
                assertEquals("clear", result.safety.status)
            }
        }
    }

    @Test fun lateLaunchRecheckKeepsPasswordUnknownAnrAndControlBoundaries() {
        val other = SafetyWindow("other.app", 23)
        val code = ScreenSafety.unknown("missing_child")
        val anr = WindowScan(SafetyWindow("android", 24), ScreenSafety("sensitive", "system_anr"))
        for (scope in listOf(launch, launch.copy(target = null))) {
            for (check in listOf(WindowScan(home, ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON)),
                                 anr, WindowScan(home, code))) {
                val (result, reads) = lateWindow(scope, splash, home, check)
                assertEquals(check, result)
                assertEquals(3, reads)
            }
            assertEquals("launch_target_changed", lateWindow(scope, splash, home,
                WindowScan(other, ScreenSafety("clear"))).first.safety.unknownCause)
            assertEquals("launch_scope_changed", lateWindow(scope, splash, home,
                WindowScan(home, ScreenSafety("clear")), invalidateOnFinalRead = true).first.safety.unknownCause)
            val foreign = lateWindow(scope, other, home, WindowScan(home, ScreenSafety("clear")))
            assertEquals(2, foreign.second)
            assertEquals("unknown", foreign.first.safety.status)
        }
    }

    @Test fun coldTargetCanFinishARealTreeAfterTheOriginalSixSecondBudget() {
        val known = launch.copy(deadlineMs = LaunchSafetyWait.windowMs(home.owner))
        assertEquals(18000L, known.deadlineMs)
        for ((slowRead, cause) in listOf(7498L to "missing_child", 11035L to "window_changed",
                                        8000L to "node_read_failed")) {
            var clock = 0L
            var reads = 0
            val result = ScreenSafetyScanner.settled({
                when (++reads) {
                    1 -> WindowScan(null, ScreenSafety.unknown("no_root"))
                    2 -> {
                        clock = slowRead
                        if (cause == "window_changed") WindowScan(splash, ScreenSafety("clear")).verified(home)
                        else WindowScan(home, ScreenSafety.unknown(cause))
                    }
                    3 -> WindowScan(home, ScreenSafety.unknown("missing_child"))
                    else -> WindowScan(home, ScreenSafety("clear"))
                }
            }, { clock += it }, { clock }, { known })
            assertEquals("clear", result.safety.status)
            assertEquals(4, reads)
            assertTrue(clock in slowRead..known.deadlineMs)
        }
        val noTree = duringLaunch({ known }) { WindowScan(null, ScreenSafety.unknown("no_root")) }
        assertEquals("unknown", noTree.first.safety.status)
        assertEquals(known.deadlineMs, noTree.second)
        val incomplete = duringLaunch({ known }) { WindowScan(home, ScreenSafety.unknown("missing_child")) }
        assertEquals("unknown", incomplete.first.safety.status)
        assertEquals(known.deadlineMs, incomplete.second)
    }

    @Test fun samePackageCannotCycleThroughWindowsOrCrossIntoAnotherOwner() {
        for (sequence in listOf(listOf(12, 13, 12), listOf(12, 13, 14, 15))) {
            var index = 0
            val stopped = duringLaunch {
                val window = SafetyWindow(home.owner, sequence[index++])
                WindowScan(window, if (index < sequence.size) ScreenSafety.unknown("missing_child") else ScreenSafety("clear"))
            }.first
            assertEquals("launch_window_churn", stopped.safety.unknownCause)
        }
        val foreign = SafetyWindow("other.app", 14)
        for (scan in listOf(WindowScan(foreign, ScreenSafety("clear")),
                            WindowScan(foreign, ScreenSafety.unknown("missing_child")).verified(home))) {
            assertEquals("launch_target_changed", duringLaunch { scan }.first.safety.unknownCause)
        }
    }

    @Test fun aLateBackgroundUnknownCannotOverrideANewerCompleteReadOfTheSameLaunchWindow() {
        val order = LaunchReadOrder()
        val first = order.begin(launch)
        val second = order.begin(launch)
        val late = WindowScan(home, ScreenSafety.unknown("missing_child"), read = first)
        val clear = WindowScan(home, ScreenSafety("clear"), read = second)
        fun reported(scan: WindowScan, live: SafetyWindow? = home, scope: LaunchSafetyWait = launch): Boolean {
            var reported = false
            order.report(scan, live, scope) { reported = true }
            return reported
        }
        order.completed(clear, launch)
        order.completed(late, launch)
        assertFalse(reported(late))
        assertTrue(reported(late.copy(safety = ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON))))
        assertTrue(reported(late, live = splash))
        assertTrue(reported(late, scope = launch.copy(revision = 3)))
        assertTrue(reported(late, scope = launch.copy())) // identical fields, independent dispatch
        assertTrue(reported(late.copy(read = null)))
        val newestUnknown = late.copy(read = order.begin(launch))
        order.completed(newestUnknown, launch)
        assertTrue(reported(newestUnknown))
        assertTrue(reported(late))
    }

    @Test fun ordinaryHomeTapWaitsForACompleteNewWindowWithoutKnowingTheIcon() {
        val tap = launch.copy(target = null)
        val clear = duringLaunch({ tap }) { t ->
            when {
                t == 0L -> WindowScan(null, ScreenSafety.unknown("no_root"))
                t < 300L -> WindowScan(source, ScreenSafety("clear"))
                t < 2400L -> WindowScan(splash, ScreenSafety.unknown("missing_child"))
                else -> WindowScan(home, ScreenSafety("clear"))
            }
        }
        assertEquals(home, clear.first.window)
        assertEquals("clear", clear.first.safety.status)
        assertTrue(clear.second in 2400L..6000L)
    }

    @Test fun ordinaryHomeTapPreservesSensitivePersistentAndChangedDestinations() {
        val tap = launch.copy(target = null)
        val sensitive = duringLaunch({ tap }) { t ->
            WindowScan(home, if (t < 100L) ScreenSafety.unknown("no_root")
                       else ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON))
        }
        assertEquals(100L, sensitive.second)
        assertEquals(ScreenSafety.PASSWORD_REASON, sensitive.first.safety.reason)
        val other = SafetyWindow("different.app", 23)
        val changed = duringLaunch({ tap }) { t ->
            if (t == 0L) WindowScan(home, ScreenSafety.unknown("missing_child"))
            else WindowScan(other, ScreenSafety("clear"))
        }
        assertEquals("launch_target_changed", changed.first.safety.unknownCause)
        val expired = duringLaunch({ tap }) { WindowScan(home, ScreenSafety.unknown("node_limit")) }
        assertEquals(6000L, expired.second)
        assertEquals("unknown", expired.first.safety.status)
        val interrupted = duringLaunch({ if (it < 100L) tap else null }) { t ->
            WindowScan(home, if (t < 100L) ScreenSafety.unknown("missing_child") else ScreenSafety("clear"))
        }
        assertEquals("launch_scope_changed", interrupted.first.safety.unknownCause)
    }
    @Test fun unlabeledTapOnlyExtendsAnIncompleteListInOneBoundWindow() {
        val tap = launch.copy(target = null)
        fun afterLoad(next: WindowScan) = duringLaunch({ tap }) { t ->
            if (t < 7400L) WindowScan(home, ScreenSafety.unknown("missing_child")) else next
        }
        assertEquals("clear", afterLoad(WindowScan(home, ScreenSafety("clear"))).first.safety.status)
        assertEquals("sensitive", afterLoad(WindowScan(home, ScreenSafety("sensitive", "login"))).first.safety.status)
        assertEquals("launch_target_changed", afterLoad(WindowScan(splash, ScreenSafety("clear"))).first.safety.unknownCause)
        val persistent = afterLoad(WindowScan(home, ScreenSafety.unknown("missing_child")))
        assertEquals("unknown", persistent.first.safety.status)
        assertEquals(18000L, persistent.second)
    }
    @Test fun missingChildIsUnknown() { assertEquals("unknown", inspect(Node(kids = listOf(null))).status) }
    @Test fun refreshedListRechecksParentAndAllChildrenOrStops() {
        fun check(kids: List<Node?>, newPassword: Boolean = false, refreshOk: Boolean = true): String {
            val list = Node(kids = listOf(null))
            var refreshes = 0
            val result = ScreenSafetyScanner.inspect(list, read = {
                SensitiveScreenDetector.Node(it.text, it.password || (it === list && refreshes > 0 && newPassword), false)
            }, children = { if (it === list && refreshes > 0) kids else it.kids },
                refreshMissingParent = { refreshes++; refreshOk })
            assertEquals(1, refreshes)
            return result.status
        }
        assertEquals("clear", check(listOf(Node())))
        assertEquals("sensitive", check(listOf(Node(), Node(password = true))))
        assertEquals("sensitive", check(listOf(Node(text = "二维码"), Node(text = "其他方式登录"))))
        assertEquals("sensitive", check(emptyList(), newPassword = true))
        assertEquals("unknown", check(listOf(null)))
        assertEquals("unknown", check(emptyList(), refreshOk = false))
    }
    @Test fun limitIsUnknown() { assertEquals("unknown", inspect(Node(kids = listOf(Node())), maxNodes = 1).status) }
    @Test fun depthIsUnknown() { assertEquals("unknown", inspect(Node(kids = listOf(Node())), maxDepth = 0).status) }

    @Test fun missingWebChildIsOnlyAllowedForOrdinaryWebReads() {
        val webView = Node(kids = listOf(null), webView = true)
        assertEquals("missing_child", inspect(webView).unknownCause)
        val check = inspect(webView, allowIncompleteWebTree = true)
        assertEquals("clear", check.status)
        assertTrue(check.reason.isEmpty())

        val mixed = Node(kids = listOf(null, webView))
        assertEquals("unknown", inspect(mixed, allowIncompleteWebTree = true).status)
        val password = webView.copy(kids = listOf(Node(password = true), null))
        assertEquals("sensitive", inspect(password, allowIncompleteWebTree = true).status)
    }

    @Test fun webNodeLimitIsClearWhenNothingSensitiveWasSeen() {
        val check = inspect(Node(kids = listOf(Node()), webView = true), maxNodes = 1, allowIncompleteWebTree = true)
        assertEquals("clear", check.status)
        assertTrue(check.reason.isEmpty())
    }

    @Test fun webDepthLimitIsClearWhenNothingSensitiveWasSeen() {
        val check = inspect(Node(kids = listOf(Node()), webView = true), maxDepth = 0, allowIncompleteWebTree = true)
        assertEquals("clear", check.status)
        assertTrue(check.reason.isEmpty())
    }

    @Test fun exactLimitIsClear() { assertEquals("clear", inspect(Node(), maxNodes = 1, maxDepth = 0).status) }
    @Test fun ordinarySearchIsClear() { assertEquals("clear", inspect(Node()).status) }

    @Test fun passwordStillDetectedBeforeTruncation() {
        // 截断前已读到的密码节点必须仍然报警。
        val check = inspect(Node(password = true, kids = listOf(null)))
        assertEquals("sensitive", check.status)
        assertEquals(ScreenSafety.PASSWORD_REASON, check.reason)
    }
    @Test fun passwordResultContainsNoValues() {
        val check = inspect(Node(password = true, text = "private-canary"))
        assertEquals("sensitive", check.status)
        assertEquals(ScreenSafety.PASSWORD_REASON, check.reason)
        assertFalse(check.toString().contains("private-canary"))
    }
    @Test fun readFailureIsUnknown() {
        val check = ScreenSafetyScanner.inspect(Node(), { error("private-canary") }, { emptyList<Node>() })
        assertEquals("unknown", check.status)
        assertFalse(check.reason.contains("private-canary"))
    }
    @Test fun inputTypeFallbackCoversTextWebVisibleAndNumericPassword() {
        for (type in listOf(0x81, 0x91, 0xe1, 0x12)) assertTrue(PasswordFields.matches(false, type))
        for (type in listOf(1, 2, 0x21, 0xa1)) assertFalse(PasswordFields.matches(false, type))
        assertTrue(PasswordFields.matches(true, 0))
    }
}
