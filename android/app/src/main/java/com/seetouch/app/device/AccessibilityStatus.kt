package com.seetouch.app.device

import android.annotation.SuppressLint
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
 *
 * #98：另外持久化“曾经授权成功”标记。系统在 force-stop / 重启后可能清空
 * ENABLED_ACCESSIBILITY_SERVICES，此时可以区分“授权被系统清除”与“从未授权”，
 * 前者给出定向恢复入口。
 */
object AccessibilityStatus {

    private const val PREFS = "accessibility_recovery"
    private const val KEY_EVER_GRANTED = "ever_granted"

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

    /** 是否曾经成功授权过（用于区分撤销与从未授权）。 */
    fun everGranted(context: Context): Boolean =
        prefs(context).getBoolean(KEY_EVER_GRANTED, false)

    /** 记录一次成功授权；只在首次写入，避免每秒轮询反复落盘。 */
    @SuppressLint("ApplySharedPref") // force-stop 可能紧跟授权事件，必须同步落盘。
    fun recordGranted(context: Context) {
        val prefs = prefs(context)
        if (!prefs.getBoolean(KEY_EVER_GRANTED, false)) {
            prefs.edit().putBoolean(KEY_EVER_GRANTED, true).commit()
        }
    }

    /** 当前授权状态；授权有效时顺带记录“曾经授权”标记。 */
    fun state(context: Context): AccessibilityGrantState {
        val granted = isGranted(context)
        if (granted) recordGranted(context)
        return accessibilityGrantState(everGranted(context), granted)
    }

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
