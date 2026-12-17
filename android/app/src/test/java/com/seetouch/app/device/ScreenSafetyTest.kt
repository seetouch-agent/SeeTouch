package com.seetouch.app.device

import org.junit.Assert.*
import org.junit.Test

class ScreenSafetyTest {
    private data class Node(val password: Boolean = false, val text: String = "搜索",
                            val kids: List<Node?> = emptyList())
    private fun inspect(root: Node?, maxNodes: Int = 400, maxDepth: Int = 30) =
        ScreenSafetyScanner.inspect(root, { SensitiveScreenDetector.Node(it.text, it.password, true) },
            { it.kids }, maxNodes, maxDepth)

    @Test fun missingRootIsUnknown() { assertEquals("unknown", inspect(null).status) }

    @Test fun missingChildIsNotUnknown() {
        // WebView 懒加载会返回 null 子树;这不代表界面危险,否则浏览器任务必然中止。
        val check = inspect(Node(kids = listOf(null)))
        assertEquals("clear", check.status)
        assertTrue("clear 的 reason 必须为空,否则会被 takeover_reason() 判成需要接管",
            check.reason.isEmpty())
    }

    @Test fun nodeLimitIsClearWhenNothingSensitiveSeen() {
        val check = inspect(Node(kids = listOf(Node())), maxNodes = 1)
        assertEquals("clear", check.status)
        assertTrue(check.reason.isEmpty())
    }

    @Test fun depthLimitIsClearWhenNothingSensitiveSeen() {
        val check = inspect(Node(kids = listOf(Node())), maxDepth = 0)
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
