package com.seetouch.app.device

/**
 * Fixed labels only: neither the bridge nor audit contains field values.
 *
 * [reason] must stay empty for "clear": both adapters implement
 * `takeover_reason()` as `check.reason or None`, so a non-empty reason on a
 * clear screen is read as "needs takeover" and loops forever.
 */
data class ScreenSafety(val status: String, val reason: String = "") {
    companion object {
        const val PASSWORD_REASON = "检测到密码输入，请在目标应用中手动完成验证。进入普通页面后，点击“继续”。"
        const val UNKNOWN_REASON = "无法完整检查当前界面，已停止自动操作。请手动检查，进入普通页面后再继续。"
        fun unknown() = ScreenSafety("unknown", UNKNOWN_REASON)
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

/**
 * A bounded traversal reports "clear" when the budget runs out but nothing
 * sensitive was seen, and "unknown" only when it could not read anything.
 *
 * WebView pages routinely exceed the node/depth budget and return null for
 * children that are not materialised yet. Treating that as "unknown" aborted
 * every browser task, so an incomplete-but-clean traversal now means "no
 * evidence of a sensitive screen" rather than "cannot decide".
 */
internal object ScreenSafetyScanner {
    fun <T : Any> inspect(root: T?, read: (T) -> SensitiveScreenDetector.Node,
                         children: (T) -> List<T?>, maxNodes: Int = 400, maxDepth: Int = 30): ScreenSafety {
        if (root == null) return ScreenSafety.unknown()
        return try {
            val stack = ArrayDeque<Pair<T, Int>>()
            stack.add(root to 0)
            val nodes = mutableListOf<SensitiveScreenDetector.Node>()
            while (stack.isNotEmpty()) {
                val (node, depth) = stack.removeLast()
                // 预算用尽:停止遍历,已读到的节点照样参与敏感判定。
                if (nodes.size >= maxNodes || depth > maxDepth) break
                val data = read(node)
                if (data.password) return ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON)
                nodes.add(data)
                for (child in children(node)) {
                    // WebView 懒加载:子树尚未 materialise,跳过而不是判危。
                    if (child == null) continue
                    if (stack.size + nodes.size > maxNodes) break
                    stack.add(child to depth + 1)
                }
            }
            val reason = SensitiveScreenDetector.reason(nodes)
            if (reason != null) return ScreenSafety("sensitive", reason)
            // 一个节点都没读到才算真的无法判断。遍历被截断但未见敏感内容时，
            // status 必须是 clear 且 reason 必须为空，否则会被当成需要接管。
            if (nodes.isEmpty()) ScreenSafety.unknown() else ScreenSafety("clear")
        } catch (_: Exception) { ScreenSafety.unknown() }
    }
}
