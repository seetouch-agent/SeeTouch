package com.seetouch.app.device

/** Flags in the existing nine-column bridge row. Contains metadata only. */
internal object UiNodeFlags {
    fun encode(clickable: Boolean, scrollable: Boolean, editable: Boolean,
               focused: Boolean, password: Boolean, showingHint: Boolean = false): String = buildList {
        if (clickable) add("click")
        if (scrollable) add("scroll")
        if (editable) add("edit")
        if (focused) add("focus")
        if (password) add("password")
        if (editable && showingHint && !password) add("hint")
    }.joinToString(",").ifEmpty { "-" }
}
