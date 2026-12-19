package com.seetouch.app.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TaskInputValidationTest {
    @Test fun blankInstructionIsRejected() {
        assertEquals("请输入任务指令", taskInputError("   "))
    }

    @Test fun instructionLongerThanFiveHundredCharactersIsRejected() {
        assertEquals("任务指令不能超过 500 字", taskInputError("a".repeat(501)))
    }

    @Test fun fiveHundredCharactersAreAccepted() {
        assertNull(taskInputError("a".repeat(500)))
    }
}
