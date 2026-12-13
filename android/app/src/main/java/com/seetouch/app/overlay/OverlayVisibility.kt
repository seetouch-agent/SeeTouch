package com.seetouch.app.overlay

/** Main-thread state: progress updates cannot reveal a window during capture/input. */
internal class OverlayVisibility {
    var requested: Boolean = false
    private var operations = 0
    val visible: Boolean get() = requested && operations == 0

    // A new service receives the last StateFlow value, even after its task has ended.
    // Only an open card can transition to its own task's final summary.
    fun acceptsProgress(active: Boolean, sameTask: Boolean): Boolean =
        active || (sameTask && requested)

    fun beginOperation() { operations++ }
    fun endOperation() {
        check(operations > 0)
        operations--
    }
}
