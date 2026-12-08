package com.seetouch.app.device

import android.Manifest
import android.content.ContentResolver
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * #98 一键恢复无障碍授权。
 *
 * 两条通道：
 * 1. 应用已被授予 WRITE_SECURE_SETTINGS（可通过 ADB 或 Shizuku 授权）时直接写回；
 * 2. Shizuku 已运行且已授权时，以 shell 身份执行 `settings put`。
 * 两者都不可用时返回 [Channel.UNAVAILABLE]，由 UI 退化为系统设置深链。
 */
object AccessibilityRestore {
    private const val TAG = "SeeTouchA11yRestore"
    const val RESTORE_TIMEOUT_MS = 5_000L
    private const val POLL_INTERVAL_MS = 200L

    /** 清空服务列表后等系统把变更送到 AMS，再写回完整列表。 */
    private const val CLEAR_SETTLE_MS = 300L

    /**
     * 恢复流程的应用级作用域。
     *
     * 恢复要跨「写回 → 等重绑 → 清空重写」多个阶段，期间 UI 会因为
     * `ACCESSIBILITY_ENABLED` 变 1 而判定“已授权”并卸载撤销横幅。
     * 若协程挂在 `rememberCoroutineScope`，横幅一卸载协程就被取消，
     * 第二阶段永远不会执行（release 包上必现）。因此用独立作用域跑完整个流程。
     */
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    /** 是否已有恢复流程在跑，避免重复点击叠加写入。 */
    @Volatile private var restoring = false

    val isRestoring: Boolean get() = restoring

    /** 当前可用的恢复通道。 */
    enum class Channel {
        /** 已持有 WRITE_SECURE_SETTINGS，可直接写系统设置。 */
        WRITE_SECURE_SETTINGS,

        /** Shizuku 已运行且已授权。 */
        SHIZUKU_READY,

        /** Shizuku 已运行，但本应用尚未获得 Shizuku 授权。 */
        SHIZUKU_PERMISSION_REQUIRED,

        /** Shizuku 已安装但未运行。 */
        SHIZUKU_NOT_RUNNING,

        /** 没有任何可用通道，只能走系统设置。 */
        UNAVAILABLE,
    }

    sealed interface Outcome {
        /** 授权已写回；[bound] 为 true 表示服务实例也已重新连接。 */
        data class Ready(val bound: Boolean) : Outcome

        /** 需要先获得 Shizuku 授权。 */
        data object PermissionRequired : Outcome

        /** 没有可用恢复通道。 */
        data object NotAvailable : Outcome

        data class Failed(val message: String) : Outcome
    }

    fun channel(context: Context): Channel {
        if (hasWriteSecureSettings(context)) return Channel.WRITE_SECURE_SETTINGS
        if (ShizukuBridge.binderAlive()) {
            return if (ShizukuBridge.permissionGranted()) Channel.SHIZUKU_READY
            else Channel.SHIZUKU_PERMISSION_REQUIRED
        }
        return if (ShizukuBridge.isShizukuInstalled(context)) Channel.SHIZUKU_NOT_RUNNING
        else Channel.UNAVAILABLE
    }

    fun canRestore(context: Context): Boolean = when (channel(context)) {
        Channel.WRITE_SECURE_SETTINGS, Channel.SHIZUKU_READY -> true
        else -> false
    }

    /** 按安装来源判定 Android 13+ 受限设置风险。 */
    fun installAssessment(context: Context): RestrictedSettingsAssessment {
        val info = runCatching {
            context.packageManager.getInstallSourceInfo(context.packageName)
        }.getOrNull()
        val packageSource = if (Build.VERSION.SDK_INT >= 33) info?.packageSource else null
        return assessRestrictedSettings(
            sdkInt = Build.VERSION.SDK_INT,
            installerPackageName = info?.installingPackageName,
            initiatingPackageName = info?.initiatingPackageName,
            packageSource = packageSource,
        )
    }

    /**
     * 写回 ENABLED_ACCESSIBILITY_SERVICES + ACCESSIBILITY_ENABLED，
     * 并最多等待 [timeoutMs] 让系统重新绑定服务。
     *
     * force-stop 后系统会把本服务记进 Crashed services，此时把组件写回列表不会
     * 触发重绑（真机 MIUI / Android 11 实测，模拟器不复现）。因此先常规写回并等待；
     * 仍未绑定才升级为「清空列表再写回」，避免无谓打断其它无障碍服务。
     */
    suspend fun restore(context: Context, timeoutMs: Long = RESTORE_TIMEOUT_MS): Outcome {
        val component = AccessibilityStatus.component(context).flattenToString()
        val resolver = context.contentResolver
        val current = Settings.Secure.getString(
            resolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
        val merged = mergeEnabledAccessibilityServices(current, component)
        val active = channel(context)
        if (active == Channel.SHIZUKU_PERMISSION_REQUIRED) return Outcome.PermissionRequired
        if (active == Channel.SHIZUKU_NOT_RUNNING || active == Channel.UNAVAILABLE) {
            return Outcome.NotAvailable
        }

        suspend fun write(clearFirst: Boolean): Boolean = withContext(Dispatchers.IO) {
            when (active) {
                Channel.WRITE_SECURE_SETTINGS -> writeDirect(resolver, clearFirst, merged)
                // Android 14+ 会在写回后再次停用侧载应用的无障碍服务，除非 allow
                // ACCESS_RESTRICTED_SETTINGS；不先设置的话服务不会重绑。
                Channel.SHIZUKU_READY -> {
                    allowRestrictedSettings(context.packageName)
                    writeViaShizuku(clearFirst, merged)
                }
                else -> false
            }
        }

        suspend fun awaitBinding(timeout: Long): Boolean {
            val deadline = SystemClock.elapsedRealtime() + timeout
            while (SystemClock.elapsedRealtime() < deadline) {
                if (AccessibilityStatus.isReady(context)) return true
                delay(POLL_INTERVAL_MS)
            }
            return AccessibilityStatus.isReady(context)
        }

        if (!write(clearFirst = false)) {
            return Outcome.Failed("写入系统设置失败，请到系统设置中手动开启。")
        }
        if (awaitBinding(timeoutMs)) return Outcome.Ready(bound = true)

        // 系统仍记着崩溃记录：清空列表可清除该记录，再写回完整列表。
        Log.i(TAG, "service not rebound, retrying with cleared list")
        if (write(clearFirst = true) && awaitBinding(timeoutMs)) {
            return Outcome.Ready(bound = true)
        }
        return if (AccessibilityStatus.isGranted(context)) {
            Outcome.Ready(bound = false)
        } else {
            Outcome.Failed("授权未能写回，请到系统设置中手动开启。")
        }
    }

    fun requestShizukuPermission(onResult: (Boolean) -> Unit) =
        ShizukuBridge.requestPermission(onResult)

    /**
     * 在应用级作用域里跑完恢复流程，结果回到主线程回调。
     *
     * UI 可能在中途被卸载（横幅随授权状态消失），所以回调不能依赖 Composable 存活。
     */
    fun restoreAsync(context: Context, onResult: (Outcome) -> Unit) {
        if (restoring) return
        restoring = true
        val appContext = context.applicationContext
        scope.launch {
            val outcome = runCatching { restore(appContext) }.getOrElse {
                Log.w(TAG, "restore failed", it)
                Outcome.Failed("恢复过程出错，请到系统设置中手动开启。")
            }
            restoring = false
            onResult(outcome)
        }
    }

    /**
     * 进程启动时自动恢复：系统在进程被杀后会清空授权并把服务记成 crashed，
     * 用户每次重进都要手动点一次恢复。这里在后台静默重试一次，失败则保持
     * 撤销横幅由用户手动处理。
     *
     * 只在「曾授权且当前被清除」时执行；从未授权过不会自动写系统设置。
     */
    fun autoRestoreIfRevoked(context: Context) {
        val appContext = context.applicationContext
        if (!canRestore(appContext)) {
            Log.i(TAG, "auto restore skipped: no channel")
            return
        }
        if (AccessibilityStatus.state(appContext) != AccessibilityGrantState.REVOKED) {
            Log.i(TAG, "auto restore skipped: not revoked")
            return
        }
        Log.i(TAG, "auto restore: accessibility was revoked, restoring")
        restoreAsync(appContext) { outcome ->
            Log.i(TAG, "auto restore finished: $outcome")
        }
    }

    private fun hasWriteSecureSettings(context: Context): Boolean =
        context.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) ==
            PackageManager.PERMISSION_GRANTED

    private suspend fun writeDirect(
        resolver: ContentResolver,
        clearFirst: Boolean,
        merged: String,
    ): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            if (clearFirst && !clearServices(resolver)) return@runCatching false
            Settings.Secure.putString(
                resolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, merged) &&
                Settings.Secure.putInt(resolver, Settings.Secure.ACCESSIBILITY_ENABLED, 1)
        }.getOrElse {
            Log.w(TAG, "direct secure settings write failed", it)
            false
        }
    }

    /**
     * 清空服务列表，让系统丢掉 Crashed services 记录。
     *
     * 必须等系统把这次变更送到 AMS 再写回：两次写入挨得太近会被合并成一次变更，
     * AMS 只看得到最终值，崩溃记录不会被清除（真机 MIUI / Android 11 实测）。
     */
    private suspend fun clearServices(resolver: ContentResolver): Boolean {
        Settings.Secure.putString(
            resolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, "")
        delay(CLEAR_SETTLE_MS)
        val cleared = Settings.Secure.getString(
            resolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES).isNullOrBlank()
        if (!cleared) Log.w(TAG, "services list not cleared before rewrite")
        return cleared
    }

    /**
     * Android 14 起 AMS 会在写回后再次停用浏览器/本地文件安装应用的无障碍服务，
     * 除非 OP_ACCESS_RESTRICTED_SETTINGS 为 allow。Shizuku 有 shell 权限可代为设置；
     * 失败时继续写设置，由 5s 轮询暴露“已写回但未连接”。
     * Android 15+ 的增强确认模式另需 BIND_ACCESSIBILITY_SERVICE，做 best-effort。
     */
    private fun allowRestrictedSettings(packageName: String) {
        if (Build.VERSION.SDK_INT < 34) return
        val restricted = ShizukuBridge.runShell(arrayOf(
            "cmd", "appops", "set", packageName, "ACCESS_RESTRICTED_SETTINGS", "allow"))
        if (restricted != 0) {
            Log.w(TAG, "allow ACCESS_RESTRICTED_SETTINGS failed: $restricted")
        }
        if (Build.VERSION.SDK_INT >= 35) {
            val bind = ShizukuBridge.runShell(arrayOf(
                "cmd", "appops", "set", packageName, "BIND_ACCESSIBILITY_SERVICE", "allow"))
            if (bind != 0) Log.w(TAG, "allow BIND_ACCESSIBILITY_SERVICE failed: $bind")
        }
    }

    private suspend fun writeViaShizuku(clearFirst: Boolean, merged: String): Boolean =
        withContext(Dispatchers.IO) {
            // 同 writeDirect：清空后要留出时间让 AMS 收到变更，否则两次写入会被合并。
            if (clearFirst) {
                val cleared = ShizukuBridge.runShell(arrayOf(
                    "settings", "put", "secure",
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, ""))
                if (cleared != 0) Log.w(TAG, "shizuku clear services failed: $cleared")
                delay(CLEAR_SETTLE_MS)
            }
            val services = ShizukuBridge.runShell(arrayOf(
                "settings", "put", "secure",
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, merged))
            val enabled = ShizukuBridge.runShell(arrayOf(
                "settings", "put", "secure",
                Settings.Secure.ACCESSIBILITY_ENABLED, "1"))
            if (services != 0 || enabled != 0) {
                Log.w(TAG, "shizuku settings write failed: services=$services enabled=$enabled")
            }
            services == 0 && enabled == 0
        }
}
