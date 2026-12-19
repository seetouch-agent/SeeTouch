package com.seetouch.app.device

import android.content.Context
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import android.util.Log
import moe.shizuku.server.IShizukuService
import rikka.shizuku.Shizuku

/**
 * #98 Shizuku 适配层：查询 binder / 权限，并在获得授权后执行 `settings put`。
 *
 * 执行命令走 Shizuku 的 AIDL 接口 [IShizukuService#newProcess]（由
 * `dev.rikka.shizuku:aidl` 编译期提供），不再反射私有方法，R8 改名也不影响。
 * 失败时静默退化，由 UI 引导用户走系统设置（见 AccessibilityRestore.Channel）。
 */
object ShizukuBridge {
    private const val TAG = "SeeTouchShizuku"
    private const val SHIZUKU_PACKAGE = "moe.shizuku.privileged.api"
    private const val REQUEST_CODE = 0x5348
    private const val PERMISSION_TIMEOUT_MS = 30_000L

    private val mainHandler = Handler(Looper.getMainLooper())
    private val callbackLock = Any()
    private val permissionCallbacks = mutableListOf<(Boolean) -> Unit>()

    @Volatile private var listenersRegistered = false

    fun init() {
        ensureListeners()
    }

    fun binderAlive(): Boolean = runCatching { Shizuku.pingBinder() }.getOrDefault(false)

    fun permissionGranted(): Boolean =
        binderAlive() && runCatching {
            Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED
        }.getOrDefault(false)

    fun isShizukuInstalled(context: Context): Boolean = runCatching {
        context.packageManager.getPackageInfo(SHIZUKU_PACKAGE, 0)
        true
    }.getOrDefault(false)

    /**
     * 请求 Shizuku 授权；授权结果在主线程回调。
     * binder 未就绪（Shizuku 未运行）时立即回调 false。
     */
    fun requestPermission(onResult: (Boolean) -> Unit) {
        ensureListeners()
        if (permissionGranted()) {
            mainHandler.post { onResult(true) }
            return
        }
        if (!binderAlive()) {
            mainHandler.post { onResult(false) }
            return
        }
        synchronized(callbackLock) { permissionCallbacks += onResult }
        // 用户在 Shizuku 弹窗上点「忽略」时不一定有回调；超时后按拒绝处理，避免按钮永远停在等待态。
        mainHandler.postDelayed({
            if (synchronized(callbackLock) { permissionCallbacks.remove(onResult) }) {
                Log.w(TAG, "requestPermission timed out")
                onResult(false)
            }
        }, PERMISSION_TIMEOUT_MS)
        runCatching { Shizuku.requestPermission(REQUEST_CODE) }.onFailure {
            synchronized(callbackLock) { permissionCallbacks.remove(onResult) }
            Log.w(TAG, "requestPermission failed", it)
            mainHandler.post { onResult(false) }
        }
    }

    /**
     * 以 shell 身份执行命令；返回退出码，-1 表示调用失败。
     *
     * 阻塞调用，必须在 IO 线程执行（见 AccessibilityRestore.restore）。
     */
    fun runShell(command: Array<String>): Int = runCatching {
        val binder = Shizuku.getBinder() ?: return -1
        val process = IShizukuService.Stub.asInterface(binder)
            .newProcess(command, null, null) ?: return -1
        try {
            process.waitFor()
        } finally {
            runCatching { process.destroy() }
        }
    }.getOrElse {
        Log.w(TAG, "runShell failed: ${command.joinToString(" ")}", it)
        -1
    }

    private fun ensureListeners() {
        if (listenersRegistered) return
        listenersRegistered = true
        runCatching { Shizuku.addBinderReceivedListenerSticky { } }.onFailure {
            listenersRegistered = false
            Log.w(TAG, "addBinderReceivedListener failed", it)
        }
        runCatching {
            Shizuku.addBinderDeadListener {
                val pending = takeCallbacks()
                mainHandler.post { pending.forEach { it(false) } }
            }
        }
        runCatching {
            Shizuku.addRequestPermissionResultListener { code, grantResult ->
                if (code == REQUEST_CODE) {
                    val granted = grantResult == PackageManager.PERMISSION_GRANTED
                    val pending = takeCallbacks()
                    mainHandler.post { pending.forEach { it(granted) } }
                }
            }
        }
    }

    private fun takeCallbacks(): List<(Boolean) -> Unit> = synchronized(callbackLock) {
        permissionCallbacks.toList().also { permissionCallbacks.clear() }
    }
}
