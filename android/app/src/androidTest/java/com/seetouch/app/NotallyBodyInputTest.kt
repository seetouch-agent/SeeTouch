package com.seetouch.app

import android.accessibilityservice.AccessibilityServiceInfo
import android.os.Build
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.task.TaskController
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class NotallyBodyInputTest {
    @Test fun emptyLocalBodyCommitsOnceAndRestoresInputSession() {
        assumeTrue(InstrumentationRegistry.getArguments().getString("notally_qa") == "true" && Build.VERSION.SDK_INT == 34)
        val ui = InstrumentationRegistry.getInstrumentation().getUiAutomation(
            android.app.UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        fun shell(cmd: String) = android.os.ParcelFileDescriptor.AutoCloseInputStream(ui.executeShellCommand(cmd))
            .bufferedReader().use { it.readText().trim() }
        assertEquals("seetouch_bili_wechat_r8", shell("getprop ro.boot.qemu.avd_name"))
        val deadline = SystemClock.elapsedRealtime() + 8000
        while (SeeTouchAccessibilityService.instance == null && SystemClock.elapsedRealtime() < deadline) SystemClock.sleep(100)
        val service = requireNotNull(SeeTouchAccessibilityService.instance)
        fun body(): AccessibilityNodeInfo {
            val root = requireNotNull(service.rootInActiveWindow)
            assertEquals("com.omgodse.notally", root.packageName.toString())
            val n = requireNotNull(root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT))
            assertTrue(n.refresh() && n.isFocused && n.isVisibleToUser && n.isEditable && !n.isPassword)
            assertEquals(root.windowId, n.windowId)
            assertEquals("com.omgodse.notally:id/EnterBody", n.viewIdResourceName)
            return n
        }
        assertFalse(TaskController.isRunning)
        assertTrue(body().let { it.isShowingHintText || it.text.isNullOrEmpty() })
        val flag = AccessibilityServiceInfo.FLAG_INPUT_METHOD_EDITOR
        assertEquals(0, service.serviceInfo.flags and flag)
        val marker = "SeeTouch-QA-${UUID.randomUUID()}"
        try {
            assertEquals("completed", service.textDispatchStatus(marker))
            assertEquals(marker, body().text.toString())
            assertEquals(marker, service.focusedText())
            assertEquals("already_equal", service.textDispatchStatus(marker))
            assertEquals("note_body_not_empty", service.textDispatchStatus("different-QA-text"))
            assertEquals(marker, body().text.toString())
            assertEquals(0, service.serviceInfo.flags and flag)
        } finally {
            // Only clear the exact generated marker from this same visible test field.
            if (body().text?.toString() == marker) {
                shell("input keycombination 113 29")
                val selected = body()
                check(selected.text?.toString() == marker && selected.textSelectionStart == 0 &&
                    selected.textSelectionEnd == marker.length)
                shell("input keyevent 67")
                assertTrue(body().let { it.isShowingHintText || it.text.isNullOrEmpty() })
            }
        }
    }
}
