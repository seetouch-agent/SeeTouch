package com.seetouch.app.device

import android.content.ComponentName
import android.content.Context
import android.provider.Settings

/**
 * 对标 nanoMuse 的 AccessibilityRecoveryManager：
 * 用系统授权状态判断“是否开启”，而不是只看进程内静态实例。
 *
 * 原因：OEM（荣耀/Android 17）在 App 进程重建、force-stop、覆盖安装后会延迟/丢失
 * onServiceConnected 回调；此时 Settings.Secure 里组件仍然是 enabled，但
 * SeeTouchAccessibilityService.instance 为 null。只认 instance 会让 UI 误报“未开启”。
 */
object AccessibilityStatus {

    fun component(context: Context): ComponentName =
        ComponentName(context, SeeTouchAccessibilityService::class.java)

    fun isGranted(context: Context): Boolean {
        val resolver = context.contentResolver
        val enabled = Settings.Secure.getInt(resolver, Settings.Secure.ACCESSIBILITY_ENABLED, 0) == 1
        if (!enabled) return false
        val raw = Settings.Secure.getString(resolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
            ?: return false
        val expected = component(context)
        return raw.split(':').mapNotNull { ComponentName.unflattenFromString(it) }
            .any { it == expected }
    }

    /** 已授权且服务实例已就绪。 */
    fun isReady(context: Context): Boolean =
        isGranted(context) && SeeTouchAccessibilityService.instance != null
}
