package com.seetouch.app.ui

import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.seetouch.app.device.AccessibilityGrantState
import com.seetouch.app.device.AccessibilityRestore
import com.seetouch.app.device.accessibilityRevokedNotice
import com.seetouch.app.device.guidanceFor
import com.seetouch.app.device.notificationDeniedExplanation
import com.seetouch.app.device.oemFamily
import com.seetouch.app.device.restrictedSettingsNotice

/**
 * #69：无障碍开通引导卡片。
 *
 * 只在无障碍未就绪时出现，内容是两步流程 + Android 13 受限设置提示；
 * 厂商判断和文案来自 device/AccessibilityGuidance.kt，可单测。
 */
@Composable
fun AccessibilitySetupCard(
    modifier: Modifier = Modifier,
    revoked: Boolean = false,
    onRestored: () -> Unit = {},
) {
    val context = LocalContext.current
    val family = remember { oemFamily(Build.MANUFACTURER) }
    val guidance = remember(family) { guidanceFor(family) }
    // #98：只有侧载/浏览器安装的应用才受 Android 13+ 受限设置影响；
    // 应用商店安装的不显示误导性提示。
    val assessment = remember { AccessibilityRestore.installAssessment(context) }
    val restrictedNotice = remember(family, assessment) {
        if (assessment.likelyRestricted) restrictedSettingsNotice(Build.VERSION.SDK_INT, family) else null
    }
    ElevatedCard(modifier = modifier.fillMaxWidth(), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (revoked) {
                Text("无障碍授权被系统清除", fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.error)
                Text(
                    accessibilityRevokedNotice(AccessibilityGrantState.REVOKED).orEmpty(),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                )
            } else {
                Text("开通无障碍（2 步）", fontWeight = FontWeight.SemiBold)
            }
            guidance.accessibilitySteps.forEach {
                Text(it, style = MaterialTheme.typography.bodyMedium)
            }
            if (restrictedNotice != null) {
                Text(restrictedNotice, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error)
                assessment.reason?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            guidance.manualNote?.let {
                Text(it, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { openAccessibilitySettings(context) }) { Text("去开启") }
                if (guidance.autoStartCandidates.isNotEmpty()) {
                    OutlinedButton(onClick = {
                        if (!openAutoStartSettings(context)) {
                            Toast.makeText(context, "该机型没有独立的自启动入口，请到应用信息中设置", Toast.LENGTH_SHORT).show()
                        }
                    }) { Text("自启动") }
                }
                OutlinedButton(onClick = { openBatteryOptimizationSettings(context) }) { Text("电池设置") }
            }
            if (revoked) RestoreAccessibilityControl(onRestored)
            Text(guidance.batteryHint, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (restrictedNotice != null) {
                TextButton(onClick = { openAppDetails(context) }) { Text("打开应用信息（允许受限设置）") }
            }
        }
    }
}

/**
 * #98：授权被清除时的首页横幅。比权限中心更醒目，提供一键恢复 / 去设置重开。
 */
@Composable
fun AccessibilityRevokedBanner(onRestored: () -> Unit, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    ElevatedCard(modifier = modifier.fillMaxWidth(), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("无障碍授权被系统清除", fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.error)
            Text(
                accessibilityRevokedNotice(AccessibilityGrantState.REVOKED).orEmpty(),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { openAccessibilitySettings(context) }) { Text("去设置重开") }
            }
            RestoreAccessibilityControl(onRestored)
        }
    }
}

/**
 * #98：一键恢复控件。按可用通道展示按钮；Shizuku 未授权时先申请授权。
 */
@Composable
fun RestoreAccessibilityControl(onRestored: () -> Unit) {
    val context = LocalContext.current
    var channel by remember { mutableStateOf(AccessibilityRestore.channel(context)) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var isError by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        while (true) {
            channel = AccessibilityRestore.channel(context)
            kotlinx.coroutines.delay(1_000)
        }
    }

    fun finish(outcome: AccessibilityRestore.Outcome) {
        busy = false
        when (outcome) {
            is AccessibilityRestore.Outcome.Ready -> {
                message = if (outcome.bound) "已恢复，无障碍服务已重新连接。"
                else "授权已写回，但服务尚未连接；若开关灰置，请先在应用信息中允许受限设置，再回系统设置开启。"
                isError = false
                onRestored()
            }
            AccessibilityRestore.Outcome.PermissionRequired -> {
                message = "需要 Shizuku 授权后才能一键恢复。"
                isError = true
            }
            AccessibilityRestore.Outcome.NotAvailable -> {
                message = "没有可用的恢复通道，请使用「去开启」手动开启。"
                isError = true
            }
            is AccessibilityRestore.Outcome.Failed -> {
                message = outcome.message
                isError = true
            }
        }
    }

    fun runRestore() {
        if (busy) return
        busy = true
        message = "正在写回授权并等待服务重连…"
        isError = false
        // 用应用级作用域：横幅可能在恢复中途因“已授权”而卸载，协程不能跟着被取消。
        AccessibilityRestore.restoreAsync(context) { finish(it) }
    }

    when (channel) {
        AccessibilityRestore.Channel.WRITE_SECURE_SETTINGS,
        AccessibilityRestore.Channel.SHIZUKU_READY -> Button(
            onClick = ::runRestore,
            enabled = !busy,
        ) { Text(if (busy) "恢复中…" else "一键恢复") }

        AccessibilityRestore.Channel.SHIZUKU_PERMISSION_REQUIRED -> OutlinedButton(
            onClick = {
                if (busy) return@OutlinedButton
                busy = true
                message = "等待 Shizuku 授权…"
                isError = false
                AccessibilityRestore.requestShizukuPermission { granted ->
                    if (granted) {
                        busy = false
                        runRestore()
                    } else {
                        busy = false
                        message = "Shizuku 授权被拒绝，请使用「去开启」手动开启。"
                        isError = true
                    }
                }
            },
            enabled = !busy,
        ) { Text(if (busy) "等待授权…" else "用 Shizuku 一键恢复") }

        AccessibilityRestore.Channel.SHIZUKU_NOT_RUNNING -> Text(
            "检测到 Shizuku 已安装但未运行；启动 Shizuku 并授权后可一键恢复。",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        AccessibilityRestore.Channel.UNAVAILABLE -> Text(
            "一键恢复需要 Shizuku，或通过 ADB 授予 WRITE_SECURE_SETTINGS。",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
    message?.let {
        Text(
            it,
            style = MaterialTheme.typography.bodySmall,
            color = if (isError) MaterialTheme.colorScheme.error
            else MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

/** 打开系统无障碍页：先尝试厂商入口，失败后回退标准 ACTION。 */
fun openAccessibilitySettings(context: Context) {
    val guidance = guidanceFor(oemFamily(Build.MANUFACTURER))
    if (guidance.accessibilityCandidates.any { launchComponent(context, it) }) return
    launch(context, Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
}

/** 打开厂商自启动管理页；没有可用入口时返回 false，由调用方给出说明。 */
fun openAutoStartSettings(context: Context): Boolean {
    val guidance = guidanceFor(oemFamily(Build.MANUFACTURER))
    return guidance.autoStartCandidates.any { launchComponent(context, it) }
}

/** 打开系统的电池优化白名单列表。 */
fun openBatteryOptimizationSettings(context: Context) {
    if (launch(context, Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))) return
    if (launch(context, Intent(Settings.ACTION_BATTERY_SAVER_SETTINGS))) return
    openAppDetails(context)
}

/** 打开本应用的应用信息页（受限设置开关的入口）。 */
fun openAppDetails(context: Context) {
    launch(context, Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
        Uri.parse("package:${context.packageName}")))
}

/** 打开本应用的系统通知设置（二次拒绝后系统不再弹权限框时的兜底）。 */
fun openNotificationSettings(context: Context) {
    val intent = Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
        .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
    if (!launch(context, intent)) openAppDetails(context)
}

private fun launchComponent(context: Context, component: String): Boolean {
    val parts = component.split('/', limit = 2)
    if (parts.size != 2 || parts.any { it.isBlank() }) return false
    return launch(context, Intent().setComponent(ComponentName(parts[0], parts[1])))
}

private fun launch(context: Context, intent: Intent): Boolean = runCatching {
    // 无障碍服务里没有 Activity 上下文，必须新开任务。
    if (context !is Activity) intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    context.startActivity(intent)
}.isSuccess

/** 通知权限被拒绝时的后果说明；已授权或 Android 13 以下不显示。 */
@Composable
fun NotificationDeniedHint(modifier: Modifier = Modifier) {
    val text = notificationDeniedExplanation(Build.VERSION.SDK_INT) ?: return
    val context = LocalContext.current
    Column(modifier) {
        Text(text, style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        TextButton(onClick = { openNotificationSettings(context) }) { Text("去系统通知设置") }
    }
}
