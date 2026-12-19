package com.seetouch.app.device

import java.util.Locale

/**
 * Android 13+ 的厂商无障碍开通引导（#69）。
 *
 * 本文件只做厂商判断与文案/组件名生成，纯 Kotlin、可直接 JVM 单测；
 * 真正拉起系统页面的逻辑在 ui/AccessibilityOnboarding.kt。
 */
enum class OemFamily { XIAOMI, HONOR, HUAWEI, OPPO, VIVO, SAMSUNG, GENERIC }

data class OemGuidance(
    val family: OemFamily,
    val displayName: String,
    /** 目标流程不超过两步：打开系统无障碍页，再打开 SeeTouch 开关。 */
    val accessibilitySteps: List<String>,
    /** “包名/类名”候选，按顺序尝试；全部不可用时回退 ACTION_ACCESSIBILITY_SETTINGS。 */
    val accessibilityCandidates: List<String>,
    /** “包名/类名”候选，按顺序尝试；部分厂商没有独立入口时为空。 */
    val autoStartCandidates: List<String>,
    /** 厂商特有的坑，没有则为 null。 */
    val manualNote: String?,
    val batteryHint: String,
)

fun oemFamily(manufacturer: String?): OemFamily {
    val name = manufacturer.orEmpty().trim().lowercase(Locale.ROOT)
    return when {
        name.isEmpty() -> OemFamily.GENERIC
        "xiaomi" in name || "redmi" in name || "poco" in name -> OemFamily.XIAOMI
        "honor" in name -> OemFamily.HONOR
        "huawei" in name -> OemFamily.HUAWEI
        "oppo" in name || "realme" in name || "oneplus" in name -> OemFamily.OPPO
        "vivo" in name || "iqoo" in name -> OemFamily.VIVO
        "samsung" in name -> OemFamily.SAMSUNG
        else -> OemFamily.GENERIC
    }
}

fun guidanceFor(family: OemFamily): OemGuidance = when (family) {
    OemFamily.XIAOMI -> OemGuidance(
        family = family,
        displayName = "小米 / Redmi（MIUI、HyperOS）",
        accessibilitySteps = listOf(
            "① 设置 → 更多设置 → 无障碍 → 已下载的应用",
            "② 打开 SeeTouch 开关并确认授权",
        ),
        accessibilityCandidates = listOf(
            "com.android.settings/com.android.settings.Settings\$AccessibilitySettingsActivity",
            "com.android.settings/com.android.settings.accessibility.AccessibilitySettingsActivity",
        ),
        autoStartCandidates = listOf(
            "com.miui.securitycenter/com.miui.permcenter.autostart.AutoStartManagementActivity",
        ),
        manualNote = "MIUI / HyperOS 可能把通过 adb 或第三方工具打开的服务标记为「Crashed」，请始终在系统设置页面手动打开开关。",
        batteryHint = "在 应用信息 → 省电策略 中选择「无限制」，避免任务被后台清理。",
    )
    OemFamily.HONOR -> OemGuidance(
        family = family,
        displayName = "荣耀（MagicOS）",
        accessibilitySteps = listOf(
            "① 设置 → 辅助功能 → 无障碍 → 已安装的服务",
            "② 打开 SeeTouch 开关并确认授权",
        ),
        accessibilityCandidates = listOf(
            "com.android.settings/com.android.settings.Settings\$AccessibilitySettingsActivity",
        ),
        autoStartCandidates = listOf(
            "com.hihonor.systemmanager/com.hihonor.systemmanager.startupmgr.ui.StartupNormalAppListActivity",
            "com.huawei.systemmanager/com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity",
        ),
        manualNote = null,
        batteryHint = "在 应用启动管理 中改为「手动管理」，并允许后台活动。",
    )
    OemFamily.HUAWEI -> OemGuidance(
        family = family,
        displayName = "华为（EMUI、HarmonyOS）",
        accessibilitySteps = listOf(
            "① 设置 → 辅助功能 → 无障碍 → 已安装的服务",
            "② 打开 SeeTouch 开关并确认授权",
        ),
        accessibilityCandidates = listOf(
            "com.android.settings/com.android.settings.Settings\$AccessibilitySettingsActivity",
        ),
        autoStartCandidates = listOf(
            "com.huawei.systemmanager/com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity",
            "com.huawei.systemmanager/com.huawei.systemmanager.optimize.process.ProtectActivity",
        ),
        manualNote = null,
        batteryHint = "在 应用启动管理 中改为「手动管理」，并允许后台活动。",
    )
    OemFamily.OPPO -> OemGuidance(
        family = family,
        displayName = "OPPO / realme / OnePlus（ColorOS）",
        accessibilitySteps = listOf(
            "① 设置 → 其他设置 → 无障碍 → 已安装的服务",
            "② 打开 SeeTouch 开关并确认授权",
        ),
        accessibilityCandidates = listOf(
            "com.android.settings/com.android.settings.Settings\$AccessibilitySettingsActivity",
        ),
        autoStartCandidates = listOf(
            "com.coloros.safecenter/com.coloros.safecenter.permission.startup.StartupAppListActivity",
            "com.coloros.safecenter/com.coloros.safecenter.startupapp.StartupAppListActivity",
            "com.oplus.safecenter/com.oplus.safecenter.permission.startup.StartupAppListActivity",
            "com.oneplus.security/com.oneplus.security.chainlaunch.view.ChainLaunchAppListActivity",
        ),
        manualNote = null,
        batteryHint = "在 应用信息 → 耗电管理 中允许「允许后台行为」。",
    )
    OemFamily.VIVO -> OemGuidance(
        family = family,
        displayName = "vivo / iQOO（OriginOS）",
        accessibilitySteps = listOf(
            "① 设置 → 快捷与辅助 → 无障碍 → 已安装的服务",
            "② 打开 SeeTouch 开关并确认授权",
        ),
        accessibilityCandidates = listOf(
            "com.android.settings/com.android.settings.Settings\$AccessibilitySettingsActivity",
        ),
        autoStartCandidates = listOf(
            "com.vivo.permissionmanager/com.vivo.permissionmanager.activity.BgStartUpManagerActivity",
            "com.iqoo.secure/com.iqoo.secure.ui.phoneoptimize.AddWhiteListActivity",
        ),
        manualNote = null,
        batteryHint = "在 电池 → 后台高耗电 中允许 SeeTouch 后台运行。",
    )
    OemFamily.SAMSUNG -> OemGuidance(
        family = family,
        displayName = "三星（One UI）",
        accessibilitySteps = listOf(
            "① 设置 → 辅助功能 → 已安装的服务",
            "② 打开 SeeTouch 开关并确认授权",
        ),
        accessibilityCandidates = listOf(
            "com.android.settings/com.android.settings.Settings\$AccessibilitySettingsActivity",
        ),
        autoStartCandidates = emptyList(),
        manualNote = null,
        batteryHint = "在 电池 → 后台使用限制 中把 SeeTouch 加入「从不休眠的应用」。",
    )
    OemFamily.GENERIC -> OemGuidance(
        family = family,
        displayName = "通用 Android",
        accessibilitySteps = listOf(
            "① 打开系统「设置」中的「无障碍」",
            "② 找到 SeeTouch 并打开开关",
        ),
        accessibilityCandidates = emptyList(),
        autoStartCandidates = emptyList(),
        manualNote = null,
        batteryHint = "在电池设置中允许 SeeTouch 后台运行。",
    )
}

/**
 * Android 13 起侧载应用的无障碍开关默认受限（灰色）。
 * 返回 null 表示当前系统版本不会出现受限设置。
 */
fun restrictedSettingsNotice(sdkInt: Int, family: OemFamily): String? {
    if (sdkInt < 33) return null
    val entry = when (family) {
        OemFamily.XIAOMI -> "应用信息 → 右上角 ⋮ → 允许受限设置"
        OemFamily.HONOR, OemFamily.HUAWEI,
        OemFamily.OPPO, OemFamily.VIVO -> "应用信息 → 右上角 ⋮ → 允许受限设置（部分机型在「权限管理 → 特殊权限」）"
        OemFamily.SAMSUNG, OemFamily.GENERIC -> "应用信息 → 右上角 ⋮ → 允许受限设置"
    }
    return "Android 13 起，侧载应用的无障碍开关默认受限：如果开关是灰色的，请到 $entry，再返回打开 SeeTouch 开关。"
}

/**
 * 通知权限被拒绝时的说明；Android 13 以下安装即授权，返回 null。
 * 说明里必须交代后果 + 任务仍可运行 + 重新开启的入口。
 */
fun notificationDeniedExplanation(sdkInt: Int): String? =
    if (sdkInt < 33) null
    else "未开启通知权限：任务在后台暂停、需要确认或结束时不会有提醒。任务仍可正常运行，可在「权限中心 → 通知权限」重新开启。"
