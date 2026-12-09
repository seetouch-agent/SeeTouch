package com.seetouch.app.device

import android.accessibilityservice.AccessibilityServiceInfo
import android.os.Build
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo
import androidx.annotation.RequiresApi
import com.seetouch.app.task.TaskController

/** Notally's body Editable.Factory discards setText's replacement and returns its existing buffer. */
internal class NoteBodyInput(private val service: SeeTouchAccessibilityService) {
    companion object {
        const val PACKAGE = "com.omgodse.notally"
        const val BODY = "$PACKAGE:id/EnterBody"
    }

    private var unconfirmed: Triple<Long, Int, Int>? = null

    private fun field(window: Int): AccessibilityNodeInfo? {
        if (service.activeApplicationPackage() != PACKAGE) return null
        val root = service.rootInActiveWindow ?: return null
        if (root.windowId != window || root.packageName?.toString() != PACKAGE) return null
        return root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)?.takeIf { node ->
            node.refresh() && node.windowId == window && node.packageName?.toString() == PACKAGE &&
                node.viewIdResourceName == BODY && node.isEnabled && node.isVisibleToUser && node.isFocused &&
                node.isEditable && !PasswordFields.matches(node.isPassword, node.inputType)
        }
    }

    @Synchronized fun write(window: Int, text: String): String {
        if (Build.VERSION.SDK_INT < 33 || text.isEmpty()) return "note_editor_unavailable"
        return commitOnce(window, text)
    }

    @RequiresApi(33)
    private fun commitOnce(window: Int, text: String): String {
        val generation = TaskController.state.value.taskGeneration
        val revision = TaskController.scanRevision()
        fun sameControl() = TaskController.state.value.taskGeneration == generation && TaskController.scanRevision() == revision
        fun empty(node: AccessibilityNodeInfo?) = node != null && (node.isShowingHintText || node.text.isNullOrEmpty())
        val bit = AccessibilityServiceInfo.FLAG_INPUT_METHOD_EDITOR
        var enabledHere = false
        try {
            val ready = service.controlled(blockOwnUi = true) {
                val node = field(window) ?: return@controlled "note_focus_changed"
                if (!sameControl()) return@controlled "note_focus_changed"
                if (!node.isShowingHintText && node.text?.toString() == text) {
                    unconfirmed = null
                    return@controlled "already_equal"
                }
                if (unconfirmed == Triple(generation, window, node.hashCode())) return@controlled "note_write_unverified"
                if (!empty(node)) return@controlled "note_body_not_empty"
                val info = service.serviceInfo ?: return@controlled "note_ime_unbound"
                if (info.flags and bit == 0) {
                    enabledHere = true
                    info.flags = info.flags or bit
                    service.serviceInfo = info
                }
                "ready"
            }
            if (ready != "ready") return ready
            val bodyId = service.packageManager.getResourcesForApplication(PACKAGE).getIdentifier("EnterBody", "id", PACKAGE)
            if (bodyId == 0) return "note_field_id_mismatch"
            // Let Android attach the transient input session. Never sample surrounding text or the user's IME.
            val until = SystemClock.elapsedRealtime() + 2500
            while (sameControl() && field(window) != null && SystemClock.elapsedRealtime() < until) {
                val ime = service.inputMethod
                val editor = ime?.currentInputEditorInfo
                if (ime?.currentInputStarted == true && editor?.packageName == PACKAGE && editor.fieldId == bodyId) break
                Thread.sleep(60)
            }
            val sent = service.controlled(blockOwnUi = true) {
                val node = field(window) ?: return@controlled "note_focus_changed"
                if (!sameControl()) return@controlled "note_focus_changed"
                if (!empty(node)) return@controlled "note_body_not_empty"
                val ime = service.inputMethod ?: return@controlled "note_ime_unbound"
                val editor = ime.currentInputEditorInfo ?: return@controlled "note_ime_unbound"
                if (!ime.currentInputStarted) return@controlled "note_ime_unbound"
                if (editor.packageName != PACKAGE || editor.fieldId != bodyId) return@controlled "note_field_id_mismatch"
                if (PasswordFields.matches(false, editor.inputType)) return@controlled "note_focus_changed"
                val connection = ime.currentInputConnection ?: return@controlled "note_ime_unbound"
                unconfirmed = Triple(generation, window, node.hashCode())
                connection.commitText(text, 1, null)
                "sent"
            }
            if (sent != "sent") return sent
            val verifyUntil = SystemClock.elapsedRealtime() + 1600
            while (sameControl() && SystemClock.elapsedRealtime() < verifyUntil) {
                val matches = service.controlled(blockOwnUi = true) {
                    val node = field(window) ?: return@controlled null
                    !node.isShowingHintText && node.text?.toString() == text
                } ?: break
                if (matches) {
                    unconfirmed = null
                    return "completed"
                }
                Thread.sleep(80)
            }
            return "note_write_unverified"
        } finally {
            if (enabledHere) service.serviceInfo?.let { info ->
                info.flags = info.flags and bit.inv()
                service.serviceInfo = info
            }
        }
    }
}
