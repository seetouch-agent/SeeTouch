package com.seetouch.app.task

import android.Manifest
import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.telephony.PhoneStateListener
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import androidx.core.content.ContextCompat
import com.seetouch.app.device.SeeTouchAccessibilityService

/** Only watches system state; it never clicks, captures, grants permissions, or resumes. */
class SystemInterruptionMonitor(context: Context, private val publish: (List<RecoveryIssue>) -> Unit) {
    private val context = context.applicationContext
    private val handler = Handler(Looper.getMainLooper())
    private val policy = RecoveryPolicy()
    private val connectivity = context.getSystemService(ConnectivityManager::class.java)
    private val telephony = context.getSystemService(TelephonyManager::class.java)
    private var started = false
    private var callActive = false
    private var battery = 100
    private var charging = false
    private var userForeground = true
    private var modernPhone: TelephonyCallback? = null
    private var legacyPhone: PhoneStateListener? = null
    private var networkRegistered = false
    private var phonePermissionWasGranted = false
    @Volatile var lastCallbackCallState: Int? = null
        private set
    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            when (intent?.action) {
                Intent.ACTION_USER_BACKGROUND -> userForeground = false
                Intent.ACTION_USER_FOREGROUND -> userForeground = true
            }
            if (intent?.action == Intent.ACTION_BATTERY_CHANGED) {
                val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
                val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
                if (level >= 0 && scale > 0) battery = level * 100 / scale
                charging = intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0
            }
            inspect()
        }
    }
    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) { handler.post { inspect() } }
        override fun onLost(network: Network) { handler.post { inspect() } }
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) { handler.post { inspect() } }
    }
    private val tick = object : Runnable {
        override fun run() { if (started) { inspect(); handler.postDelayed(this, 1000) } }
    }

    fun start() {
        if (started) return
        started = true
        ContextCompat.registerReceiver(context, receiver, IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF); addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT); addAction(Intent.ACTION_BATTERY_CHANGED)
            addAction(Intent.ACTION_USER_BACKGROUND); addAction(Intent.ACTION_USER_FOREGROUND)
        }, ContextCompat.RECEIVER_NOT_EXPORTED)
        networkRegistered = runCatching { connectivity?.registerDefaultNetworkCallback(network); connectivity != null }.getOrDefault(false)
        registerPhone()
        handler.post(tick)
    }

    fun close() {
        if (!started) return
        started = false
        handler.removeCallbacksAndMessages(null)
        runCatching { context.unregisterReceiver(receiver) }
        if (networkRegistered) runCatching { connectivity?.unregisterNetworkCallback(network) }
        unregisterPhone()
        publish(emptyList())
    }

    private fun inspect() {
        if (!started) return
        val phoneAllowed = context.packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY) &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_STATE) == PackageManager.PERMISSION_GRANTED
        if (phoneAllowed != phonePermissionWasGranted) {
            phonePermissionWasGranted = phoneAllowed
            if (phoneAllowed) registerPhone() else { unregisterPhone(); callActive = false }
        }
        val power = context.getSystemService(PowerManager::class.java)
        val keyguard = context.getSystemService(KeyguardManager::class.java)
        val online = runCatching {
            connectivity?.let { it.getNetworkCapabilities(it.activeNetwork) }
                ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
        }.getOrDefault(false)
        publish(policy.evaluate(RecoverySignals(
            interactive = power?.isInteractive == true,
            locked = keyguard?.isKeyguardLocked == true,
            networkAvailable = online, batteryPercent = battery, charging = charging,
            callActive = callActive,
            accessibilityReady = SeeTouchAccessibilityService.instance != null,
            userForeground = userForeground,
        )))
    }

    @Suppress("DEPRECATION")
    private fun registerPhone() {
        if (!phoneMonitoringAvailable(context)) return
        phonePermissionWasGranted = true
        runCatching {
            callActive = telephony?.callState != TelephonyManager.CALL_STATE_IDLE
            if (Build.VERSION.SDK_INT >= 31) {
                val callback = object : TelephonyCallback(), TelephonyCallback.CallStateListener {
                    override fun onCallStateChanged(state: Int) {
                        lastCallbackCallState = state
                        callActive = state != TelephonyManager.CALL_STATE_IDLE; inspect()
                    }
                }
                modernPhone = callback
                telephony?.registerTelephonyCallback(context.mainExecutor, callback)
            } else {
                val callback = object : PhoneStateListener() {
                    override fun onCallStateChanged(state: Int, phoneNumber: String?) {
                        lastCallbackCallState = state
                        callActive = state != TelephonyManager.CALL_STATE_IDLE; inspect()
                    }
                }
                legacyPhone = callback
                telephony?.listen(callback, PhoneStateListener.LISTEN_CALL_STATE)
            }
        }.onFailure { phoneMonitorStatus = "通话监测不可用：系统拒绝监听；请在通话前手动暂停。" }
    }

    @Suppress("DEPRECATION")
    private fun unregisterPhone() {
        modernPhone?.let { if (Build.VERSION.SDK_INT >= 31) runCatching { telephony?.unregisterTelephonyCallback(it) } }
        legacyPhone?.let { runCatching { telephony?.listen(it, PhoneStateListener.LISTEN_NONE) } }
        modernPhone = null; legacyPhone = null
    }

    companion object {
        @Volatile var phoneMonitorStatus: String = "通话监测尚未启动"
            private set
        fun phoneMonitoringAvailable(context: Context): Boolean {
            val supported = context.packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY)
            val allowed = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_STATE) == PackageManager.PERMISSION_GRANTED
            phoneMonitorStatus = when {
                !supported -> "此设备不支持电话功能，通话监测不适用。"
                !allowed -> "未授权通话状态，无法自动检测来电；请在权限中心开启，或在通话前手动暂停。"
                else -> "通话状态权限已开启（不读取号码、通话记录或录音）。"
            }
            return supported && allowed
        }
    }
}
