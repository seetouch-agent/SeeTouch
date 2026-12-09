package com.seetouch.app

import android.accessibilityservice.AccessibilityServiceInfo
import android.app.UiAutomation
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.seetouch.app.bridge.DeviceBridge
import com.seetouch.app.device.PasswordFields
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.task.TaskController
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Read-only comparison of the installed production encoder against its own live window. */
@RunWith(AndroidJUnit4::class)
class BiliNativeResultDiagnosticTest {
    private val runner = InstrumentationRegistry.getInstrumentation()
    private val app = "tv.danmaku.bili"
    private val known = "喷嘴航母H3C，拓竹三代机，多头打印完全体"
    private val ids = setOf("result_container","recycler_view","user_info","up_title","video_layout","title",
        "cover","live_badge","live_badge_title","upper","upuser","play_num","duration","danmakus_num",
        "ad_tag","ad_tint_frame","search_sub_card","search_nested_container","search_result_layout",
        "external_link","download_button","ad_button","landing_page","download_area")

    private fun counts(rows: Array<String>): JSONObject {
        val widths = JSONObject(); val roles = JSONObject()
        var legacyMatches = 0; var extendedMatches = 0; var titles = 0
        for (row in rows) {
            val p = row.split('\t')
            val width = p.size.toString()
            widths.put(width, widths.optInt(width) + 1)
            if (p.size < 9 || p[2] != "title" || p[3] != "TextView") continue
            titles++
            if (p[0] == known) legacyMatches++
            if (p.size != 12 || p[9] !in setOf("video","nested","live")) continue
            roles.put(p[9], roles.optInt(p[9]) + 1)
            if (p[0] == known && JSONTokener(p[10]).nextValue() == known) extendedMatches++
        }
        return JSONObject().put("rows",rows.size).put("field_counts",widths).put("roles",roles)
            .put("titles",titles).put("public_title_rows",legacyMatches).put("public_title_tagged",extendedMatches)
    }

    private fun inspect(root: AccessibilityNodeInfo): JSONObject {
        val counts = JSONObject(); val edges = JSONArray(); var visited = 0
        fun inc(key: String) { counts.put(key,counts.optInt(key) + 1) }
        fun walk(n: AccessibilityNodeInfo?, parent: Int, parentId: String, slot: Int, depth: Int, inResults: Boolean) {
            if (n == null) { inc(if (inResults) "null_child_in" else "null_child_out"); return }
            if (depth > 35 || visited >= 500) { inc("diagnostic_limit"); return }
            val ix = visited++
            // Expose IDs only from a fixed set of structural resources in this package.
            val raw = runCatching { n.viewIdResourceName.orEmpty() }.getOrElse { inc("resource_read_error"); "" }
            val id = raw.takeIf { it.startsWith(app + ":id/") }?.substringAfter('/')?.takeIf { it in ids }.orEmpty()
            val inside = inResults || id == "result_container"
            val zone = if (inside) "in" else "out"
            if (id.isNotEmpty()) inc("id_${id}_$zone")
            if (id == "result_container") inc("result_container_any")
            var size = 0
            try {
                val sameOwner = n.packageName?.toString() == app
                val protect = PasswordFields.matches(n.isPassword,n.inputType)
                val sensitive = n.isAccessibilityDataSensitive
                val visible = n.isVisibleToUser
                size = n.childCount
                if (!sameOwner) inc("different_package_$zone")
                if (protect) inc("password_$zone")
                if (sensitive) inc("data_sensitive_$zone")
                if (!sameOwner || protect || sensitive) inc("untrusted_$zone")
                if ((!sameOwner || protect || sensitive) && !visible) inc("untrusted_hidden_$zone")
                if (visible && id == "result_container") inc("visible_result_container")
                if (visible && id == "recycler_view" && parentId == "result_container") inc("visible_direct_list")
                if (visible && id == "title") inc("visible_title_$zone")
                if (visible && id == "title" && n.className?.toString() == "android.widget.TextView")
                    inc("visible_textview_title_$zone")
                if ((id.isNotEmpty() || parentId == "recycler_view") && edges.length() < 120) {
                    val edge = JSONArray().put(ix).put(parent).put(slot).put(id).put(size).put(visible)
                        .put(n.isClickable).put(sameOwner && !protect && !sensitive)
                    if (parentId == "recycler_view") edge.put(n.collectionItemInfo?.rowIndex ?: -1)
                    if (id in setOf("recycler_view","search_nested_container","search_result_layout")) {
                        val actions = n.actionList.map { it.id }
                        edge.put(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD in actions)
                        edge.put(AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD in actions)
                    }
                    edges.put(edge)
                }
            } catch (t: RuntimeException) { inc("metadata_error_${t.javaClass.simpleName}_$zone") }
            for (i in 0 until size) {
                if (visited >= 500) { inc("diagnostic_limit"); break }
                walk(runCatching { n.getChild(i) }.getOrElse { inc("child_read_error"); null },
                    ix,id,i,depth+1,inside)
            }
        }
        walk(root,-1,"",0,0,false)
        return JSONObject().put("visited",visited).put("counts",counts).put("edges",edges)
    }

    @Test fun compareServiceHierarchies() {
        assertEquals("true", InstrumentationRegistry.getArguments().getString("bili_diag"))
        assertEquals(34,Build.VERSION.SDK_INT)
        val auto = runner.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        val avd = auto.executeShellCommand("getprop ro.boot.qemu.avd_name").let {
            android.os.ParcelFileDescriptor.AutoCloseInputStream(it).bufferedReader().use { r -> r.readText().trim() }
        }
        assertEquals("seetouch_bili_wechat_r8",avd)
        val deadline = SystemClock.elapsedRealtime() + 30_000
        fun ready() = SeeTouchAccessibilityService.instance?.takeIf {
            runCatching { it.serviceInfo != null && it.rootInActiveWindow?.packageName?.toString() == app }
                .getOrDefault(false)
        }
        var bound = ready()
        while (bound == null && SystemClock.elapsedRealtime() < deadline) {
            SystemClock.sleep(100)
            bound = ready()
        }
        val service = requireNotNull(bound) { "production service never bound on expected foreground" }
        assertFalse(TaskController.isRunning)
        val original = service.serviceInfo.flags
        val include = AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS
        val initialRoot = requireNotNull(service.rootInActiveWindow)
        assertEquals(app,initialRoot.packageName.toString())
        val window = initialRoot.windowId
        fun flags(next: Int) {
            runner.runOnMainSync {
                val info = service.serviceInfo
                info.flags = next
                service.serviceInfo = info
                service.clearCache()
            }
            SystemClock.sleep(350)
            assertEquals(next, service.serviceInfo.flags)
        }
        fun measure(name: String) {
            val root = requireNotNull(service.rootInActiveWindow)
            assertEquals(app,root.packageName.toString()); assertEquals(window,root.windowId)
            val data = JSONObject().put("flags",service.serviceInfo.flags).put("window",window)
            data.put("service_rows",counts(service.uiNodes()))
            data.put("bridge_rows",counts(DeviceBridge.uiNodes()))
            data.put("service_tree",inspect(root))
            val after = service.rootInActiveWindow
            val same = after != null && after.packageName?.toString() == app && after.windowId == window
            data.put("same_window_after",same)
            runner.addResults(Bundle().apply { putString("bili_diag_$name",data.toString()) })
            assertTrue("result window changed during $name",same)
        }
        try {
            measure("original")
            flags(original and include.inv())
            measure("without_nonimportant")
            flags(original or include)
            measure("with_nonimportant")
        } finally {
            flags(original)
            runner.addResults(Bundle().apply { putString("bili_diag_flags_restored",(service.serviceInfo.flags == original).toString()) })
        }
        measure("restored")
    }
}
