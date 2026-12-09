package com.seetouch.app

import android.app.UiAutomation
import android.os.Build
import android.os.Bundle
import android.os.ParcelFileDescriptor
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
class NotallyTitleInputTest {
    @Test fun emptyBodyIsUntouchedAndExactTitleSurvivesColdOpen() {
        val args = InstrumentationRegistry.getArguments()
        assumeTrue(args.getString("notally_qa") == "true" && Build.VERSION.SDK_INT == 34)
        val baseline = args.getString("baseline_title_only") == "true"
        val inst = InstrumentationRegistry.getInstrumentation()
        val ui = inst.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        fun shell(cmd: String) = ParcelFileDescriptor.AutoCloseInputStream(ui.executeShellCommand(cmd))
            .bufferedReader().use { it.readText().trim() }
        fun await(message: String, predicate: () -> Boolean) {
            val until = SystemClock.elapsedRealtime() + 8000
            while (SystemClock.elapsedRealtime() < until) {
                if (predicate()) return
                SystemClock.sleep(100)
            }
            fail(message)
        }
        val pkg = "com.omgodse.notally"
        assertEquals("seetouch_bili_wechat_r8", shell("getprop ro.boot.qemu.avd_name"))
        await("SeeTouch not bound") { SeeTouchAccessibilityService.instance != null }
        val service = requireNotNull(SeeTouchAccessibilityService.instance)
        fun root() = service.rootInActiveWindow?.takeIf { it.packageName?.toString() == pkg }
        fun field(id: String) = root()?.findAccessibilityNodeInfosByViewId("$pkg:id/$id")?.singleOrNull()
            ?.takeIf { it.refresh() && it.isEnabled && it.isEditable && !it.isPassword && it.isVisibleToUser }
        fun empty(id: String) = field(id)?.let { it.isShowingHintText || it.text.isNullOrEmpty() } == true
        fun focused(id: String) = field(id)?.isFocused == true
        assertFalse(TaskController.isRunning)
        assertTrue(focused("EnterBody") && empty("EnterBody") && empty("EnterTitle"))
        val marker = "QA“笔记逐字验收”！" + UUID.randomUUID().toString().take(12)
        if (!baseline) {
            repeat(2) {
                assertEquals("note_body_unsupported", service.textDispatchStatus(marker))
                assertTrue(focused("EnterBody") && empty("EnterBody") && empty("EnterTitle"))
            }
        }
        assertTrue(requireNotNull(field("EnterTitle")).performAction(AccessibilityNodeInfo.ACTION_FOCUS))
        await("native title not focused") { focused("EnterTitle") }
        assertEquals("completed", service.textDispatchStatus(marker))
        await("title exact readback failed") { field("EnterTitle")?.text?.toString() == marker }
        assertTrue(empty("EnterBody"))
        if (!baseline) {
            assertEquals("already_equal", service.textDispatchStatus(marker))
            assertEquals("note_title_not_empty", service.textDispatchStatus("different-QA"))
            assertEquals(marker, field("EnterTitle")?.text?.toString())
        }
        fun savedRow() = root()?.findAccessibilityNodeInfosByText(marker)?.singleOrNull {
            it.packageName?.toString() == pkg && it.isVisibleToUser && !it.isEditable && it.text?.toString() == marker
        }
        repeat(3) {
            if (field("EnterTitle") != null) {
                shell("input keyevent 4")
                SystemClock.sleep(400)
            }
        }
        await("saved row missing before cold launch") { savedRow() != null }
        val launcher = shell("cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER $pkg")
            .lineSequence().last()
        assertTrue(launcher.matches(Regex("""com\.omgodse\.notally/[.A-Za-z0-9_]+""")))
        shell("am force-stop $pkg")
        assertTrue(shell("pidof $pkg").isEmpty())
        shell("am start -W -n $launcher")
        await("saved row missing after cold launch") { savedRow() != null }
        var row: AccessibilityNodeInfo? = savedRow()
        while (row != null && !row.isClickable && row.packageName?.toString() == pkg) row = row.parent
        assertTrue(row != null && row.packageName?.toString() == pkg && row.performAction(AccessibilityNodeInfo.ACTION_CLICK))
        await("cold-open title differs or body not empty") {
            field("EnterTitle")?.text?.toString() == marker && empty("EnterBody")
        }
        inst.addResults(Bundle().apply { putString("notally_qa_persisted_title", marker) })
    }
}
