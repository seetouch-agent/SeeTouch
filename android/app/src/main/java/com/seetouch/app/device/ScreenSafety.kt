package com.seetouch.app.device

/** Fixed labels only: neither the bridge nor audit contains field values. */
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

/** A bounded traversal must report unknown when any subtree was not inspected. */
internal object ScreenSafetyScanner {
    /** Transitions can temporarily detach a root or a child. Each retry must
     * fetch a fresh tree; only a complete inspection can return clear. */
    fun settled(inspect: () -> ScreenSafety, wait: (Long) -> Unit): ScreenSafety {
        var result = inspect()
        for (delayMs in longArrayOf(100, 200, 350, 500)) {
            if (result.status != "unknown") break
            wait(delayMs)
            result = inspect()
        }
        return result
    }

    fun <T : Any> inspect(root: T?, read: (T) -> SensitiveScreenDetector.Node,
                         children: (T) -> List<T?>, maxNodes: Int = 400, maxDepth: Int = 30): ScreenSafety {
        if (root == null) return ScreenSafety.unknown()
        return try {
            val stack = ArrayDeque<Pair<T, Int>>()
            stack.add(root to 0)
            val nodes = mutableListOf<SensitiveScreenDetector.Node>()
            while (stack.isNotEmpty()) {
                val (node, depth) = stack.removeLast()
                if (nodes.size >= maxNodes || depth > maxDepth) return ScreenSafety.unknown()
                val data = read(node)
                if (data.password) return ScreenSafety("sensitive", ScreenSafety.PASSWORD_REASON)
                nodes.add(data)
                for (child in children(node)) {
                    if (child == null) return ScreenSafety.unknown()
                    stack.add(child to depth + 1)
                    if (stack.size + nodes.size > maxNodes) return ScreenSafety.unknown()
                }
            }
            val reason = SensitiveScreenDetector.reason(nodes)
            if (reason == null) ScreenSafety("clear") else ScreenSafety("sensitive", reason)
        } catch (_: Exception) { ScreenSafety.unknown() }
    }
}
