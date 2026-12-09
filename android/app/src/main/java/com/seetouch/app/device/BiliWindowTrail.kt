package com.seetouch.app.device

import java.util.UUID

/** A value-free trail for a checked Bilibili window. No titles, foreign app IDs or history are stored. */
internal class BiliWindowTrail {
    private var connection = UUID.randomUUID().toString()
    private var boundary = 0L
    private var changes = 0L
    private var currentId: Int? = null
    private var activity: String? = null

    fun rebind() {
        connection = UUID.randomUUID().toString()
        leave()
    }

    fun leave() {
        if (currentId != null) boundary++
        currentId = null
        activity = null
    }

    /** A duplicate event for the same Activity, or a pane label/class, is not a navigation. */
    fun observe(window: Int, declaredActivity: String? = null) {
        if (window < 0) { leave(); return }
        if (window != currentId) {
            changes++
            currentId = window
            activity = declaredActivity
        } else if (declaredActivity != null) {
            if (activity != null && activity != declaredActivity) changes++
            activity = declaredActivity
        }
    }

    fun marker(window: Int, generation: Long, revision: Long): Array<String> {
        observe(window)
        return arrayOf("${connection}:${generation}:${revision}", boundary.toString(), changes.toString(), window.toString())
    }

    fun isActivity(window: Int, target: String) = currentId == window && activity == target
}
