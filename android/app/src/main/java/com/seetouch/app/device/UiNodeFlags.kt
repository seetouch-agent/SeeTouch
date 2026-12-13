package com.seetouch.app.device

/** Flags in the existing nine-column bridge row. Contains metadata only. */
internal object UiNodeFlags {
    fun encode(clickable: Boolean, scrollable: Boolean, editable: Boolean,
               focused: Boolean, password: Boolean, showingHint: Boolean = false,
               checked: Boolean? = null, selected: Boolean = false, enabled: Boolean = true): String = buildList {
        if (clickable) add("click")
        if (scrollable) add("scroll")
        if (editable) add("edit")
        if (focused) add("focus")
        if (password) add("password")
        if (editable && showingHint && !password) add("hint")
        if (!password && checked != null) add(if (checked) "checked" else "unchecked")
        if (!password && selected) add("selected")
        if (!enabled) add("disabled")
    }.joinToString(",").ifEmpty { "-" }
}
