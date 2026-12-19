package com.seetouch.app.task

/** Platform-independent interruption decisions. Clearing a condition never resumes a task. */
data class RecoveryIssue(val category: String, val reason: String)

data class RecoverySignals(
    val interactive: Boolean = true,
    val locked: Boolean = false,
    val networkAvailable: Boolean = true,
    val batteryPercent: Int = 100,
    val charging: Boolean = false,
    val callActive: Boolean = false,
    val accessibilityReady: Boolean = true,
    val userForeground: Boolean = true,
)

class RecoveryPolicy(private val accessibilityFailureLimit: Int = 3) {
    private var accessibilityFailures = 0

    fun evaluate(signals: RecoverySignals): List<RecoveryIssue> {
        accessibilityFailures = if (signals.accessibilityReady) 0 else accessibilityFailures + 1
        return buildList {
            if (!signals.userForeground) add(RecoveryIssue("user_switched", "当前用户已切换到后台，已暂停。请返回原用户、解锁并回到目标应用后继续。"))
            if (!signals.interactive || signals.locked) add(RecoveryIssue("screen_locked", "屏幕已关闭或锁定。请解锁并回到目标应用，再点继续。"))
            if (signals.callActive) add(RecoveryIssue("phone_call", "检测到来电或通话，已安全暂停。通话结束后请回到目标应用，再点继续。"))
            if (!signals.networkAvailable) add(RecoveryIssue("network_unavailable", "网络不可用，已暂停。网络恢复后请点继续；不会自动重发旧操作。"))
            if (signals.batteryPercent in 0..15 && !signals.charging) add(RecoveryIssue("battery_low", "电量不高于15%，已暂停。请连接电源或充电后再点继续。"))
            if (accessibilityFailures >= accessibilityFailureLimit) add(RecoveryIssue("accessibility_unavailable", "连续无法连接无障碍服务，已暂停。请到权限中心重新开启服务，返回目标应用后点继续。"))
        }
    }
}

/** Known interrupting system windows; ordinary app-to-app navigation is deliberately allowed. */
object SystemWindowPolicy {
    fun issue(packageName: String, className: String): RecoveryIssue? {
        val pkg = packageName.lowercase(); val name = className.lowercase()
        return when {
            ("incallui" in pkg || "incallactivity" in name) -> RecoveryIssue("phone_call", "当前是通话界面，已暂停。通话结束并返回目标应用后再继续。")
            (("deskclock" in pkg || "clockpackage" in pkg) && "alarm" in name &&
                listOf("alert", "ringing", "fullscreen").any { it in name }) ->
                RecoveryIssue("alarm", "闹钟正在响铃，已暂停。请处理闹钟并返回目标应用后再继续。")
            pkg == "android" && ("apperrordialog" in name || "appnotrespondingdialog" in name) ->
                RecoveryIssue("target_app_error", "目标应用出现崩溃或无响应提示，已暂停。请关闭提示并恢复目标应用后再继续。")
            else -> null
        }
    }
}

