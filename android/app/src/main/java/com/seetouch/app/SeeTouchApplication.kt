package com.seetouch.app

import android.app.Application
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.seetouch.app.bridge.DeviceBridge
import com.seetouch.app.device.AccessibilityRestore
import com.seetouch.app.device.ShizukuBridge
import com.seetouch.app.task.TaskController
import com.seetouch.app.history.HistoryCleanupScheduler

class SeeTouchApplication : Application() {

    override fun onCreate() {
        super.onCreate()
        DeviceBridge.init(this)
        ShizukuBridge.init()
        TaskController.init(this)
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(this))
        }
        // #98：进程被杀后系统会清空授权并把服务记成 crashed，重进时自动补回，
        // 避免用户每次都要手动点一次恢复。
        AccessibilityRestore.autoRestoreIfRevoked(this)
        HistoryCleanupScheduler.schedule(this)
    }
}
