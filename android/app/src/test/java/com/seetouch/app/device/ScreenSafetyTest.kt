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
    @Test fun transientTreeSettlesButPasswordAndPersistentUnknownStayBlocked() {
        fun run(vararg statuses: String): Pair<String, Int> {
            var reads = 0
            val check = ScreenSafetyScanner.settled(
                { ScreenSafety(statuses[minOf(reads++, statuses.lastIndex)]) }, {})
            return check.status to reads
        }
        assertEquals("clear" to 2, run("unknown", "clear"))
        assertEquals("unknown" to 5, run("unknown"))
        assertEquals("sensitive" to 2, run("unknown", "sensitive", "clear"))
        assertEquals("sensitive" to 1, run("sensitive", "clear"))
    }
    @Test fun missingChildIsUnknown() { assertEquals("unknown", inspect(Node(kids = listOf(null))).status) }
    @Test fun limitIsUnknown() { assertEquals("unknown", inspect(Node(kids = listOf(Node())), maxNodes = 1).status) }
    @Test fun depthIsUnknown() { assertEquals("unknown", inspect(Node(kids = listOf(Node())), maxDepth = 0).status) }
    @Test fun exactLimitIsClear() { assertEquals("clear", inspect(Node(), maxNodes = 1, maxDepth = 0).status) }
    @Test fun ordinarySearchIsClear() { assertEquals("clear", inspect(Node()).status) }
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
