package com.seetouch.app.device

/** Google builds may use their own resource namespace or retain the platform one. */
internal fun documentRowIds(owner: String?): List<String> = when (owner) {
    "com.google.android.documentsui" -> listOf(
        "com.google.android.documentsui:id/item_root", "com.android.documentsui:id/item_root")
    "com.android.documentsui" -> listOf("com.android.documentsui:id/item_root")
    else -> emptyList()
}
