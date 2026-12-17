package com.seetouch.app.device

/** Flags in the existing bridge row. Contains metadata only. */
internal object UiNodeFlags {
    fun encode(clickable: Boolean, scrollable: Boolean, editable: Boolean,
               focused: Boolean, password: Boolean,
               checked: Boolean = false, selected: Boolean = false,
               enabled: Boolean = true): String = buildList {
        if (clickable) add("click")
        if (scrollable) add("scroll")
        if (editable) add("edit")
        if (focused) add("focus")
        if (password) add("password")
        if (checked) add("checked")
        if (selected) add("selected")
        if (!enabled) add("disabled")
    }.joinToString(",").ifEmpty { "-" }
}
