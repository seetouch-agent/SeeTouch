package com.seetouch.app.device

import java.util.Locale

/**
 * #98 纯逻辑：无障碍授权撤销判定 + 安装来源 / 受限设置判定。
 *
 * 本文件不引用 android.*，便于 JVM 单测；真正读写系统状态与调用 Shizuku 的
 * 适配层在 device/AccessibilityStatus.kt、device/AccessibilityRestore.kt。
 */

/** 无障碍授权当前状态。 */
enum class AccessibilityGrantState {
    /** 从未成功授权过。 */
    NEVER_GRANTED,

    /** 当前系统授权有效。 */
    GRANTED,

    /** 曾经授权过，但系统现在报告未启用（force-stop / 重启 / 系统清理 / 手动关闭）。 */
    REVOKED,
}

fun accessibilityGrantState(everGranted: Boolean, granted: Boolean): AccessibilityGrantState = when {
    granted -> AccessibilityGrantState.GRANTED
    everGranted -> AccessibilityGrantState.REVOKED
    else -> AccessibilityGrantState.NEVER_GRANTED
}

/**
 * 授权被清除时的提示文案；从未授权返回 null（普通开通引导已足够）。
 */
fun accessibilityRevokedNotice(state: AccessibilityGrantState): String? = when (state) {
    AccessibilityGrantState.REVOKED ->
        "无障碍授权已被系统清除或关闭。这通常发生在 force-stop、系统清理或重启后，任务无法继续执行。请重新开启，或使用一键恢复。"
    AccessibilityGrantState.NEVER_GRANTED,
    AccessibilityGrantState.GRANTED,
    -> null
}

/**
 * 把本应用组件合并进 Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES。
 *
 * 系统用冒号分隔的 ComponentName 列表保存已启用的无障碍服务；恢复时必须保留
 * 其它应用的服务，并在本应用缺失时追加。
 */
fun mergeEnabledAccessibilityServices(current: String?, component: String): String {
    val target = component.trim()
    if (target.isEmpty()) return current.orEmpty()
    val entries = current.orEmpty()
        .split(':')
        .map { it.trim() }
        .filter { it.isNotEmpty() }
        .distinct()
    if (entries.any { it == target }) return entries.joinToString(":")
    return (entries + target).joinToString(":")
}

/** 应用安装来源分类（用于 Android 13+ 受限设置判定）。 */
enum class InstallOrigin { STORE, ADB, BROWSER_OR_LOCAL, UNKNOWN }

// 与 android.content.pm.PackageInstaller 的 PACKAGE_SOURCE_* 常量一致（API 33 起）。
// 本地重复定义是为了让本文件保持 android-free、可直接 JVM 单测。
const val PACKAGE_SOURCE_UNSPECIFIED = 0
const val PACKAGE_SOURCE_OTHER = 1
const val PACKAGE_SOURCE_STORE = 2
const val PACKAGE_SOURCE_LOCAL_FILE = 3
const val PACKAGE_SOURCE_DOWNLOADED_FILE = 4

private val STORE_INSTALLERS = setOf(
    "com.android.vending",
    "com.google.android.feedback",
    "com.huawei.appmarket",
    "com.xiaomi.market",
    "com.heytap.market",
    "com.oppo.market",
    "com.vivo.appstore",
    "com.bbk.appstore",
    "com.sec.android.app.samsungapps",
    "com.oneplus.market",
)

private val ADB_INSTALLERS = setOf(
    "com.android.shell",
)

private val KNOWN_BROWSERS = setOf(
    "com.android.chrome", "com.chrome.beta", "com.chrome.dev", "com.chrome.canary",
    "org.mozilla.firefox", "org.mozilla.firefox_beta", "com.microsoft.emmx",
    "com.brave.browser", "com.opera.browser", "com.opera.mini.native",
    "com.android.browser", "com.sec.android.app.sbrowser", "com.miui.browser",
    "com.huawei.browser", "com.vivo.browser", "com.heytap.browser", "com.baidu.searchbox",
    "com.tencent.mtt", "com.ucmobile", "com.quark.browser", "com.qihoo.browser",
    "com.duckduckgo.mobile.android", "org.chromium.chrome",
)

private val KNOWN_LOCAL_INSTALLERS = setOf(
    "com.android.packageinstaller",
    "com.google.android.packageinstaller",
    "com.android.permissioncontroller",
    "com.google.android.permissioncontroller",
)

private val BROWSER_MARKERS = listOf(
    "chrome", "browser", "firefox", "webkit", "opera", "brave", "edge",
    "sbrowser", "quark", "ucmobile", "mtt", "searchbox",
)

/**
 * 判定应用安装来源。
 *
 * 优先使用 API 33 的 packageSource；缺失时回退到 installer / initiating 包名。
 * 浏览器安装时 initiatingPackageName 往往是浏览器，installer 是系统包安装器，
 * 因此两者分别判断。
 */
fun classifyInstallOrigin(
    installerPackageName: String?,
    initiatingPackageName: String?,
    packageSource: Int?,
): InstallOrigin {
    val source = packageSource ?: PACKAGE_SOURCE_UNSPECIFIED
    val installer = installerPackageName?.trim()?.takeIf { it.isNotEmpty() }
    val initiating = initiatingPackageName?.trim()?.takeIf { it.isNotEmpty() }
    return when {
        source == PACKAGE_SOURCE_STORE -> InstallOrigin.STORE
        source == PACKAGE_SOURCE_LOCAL_FILE ||
            source == PACKAGE_SOURCE_DOWNLOADED_FILE -> InstallOrigin.BROWSER_OR_LOCAL
        installer != null && installer in STORE_INSTALLERS -> InstallOrigin.STORE
        // `adb install` 只填 initiatingPackageName（com.android.shell），installer
        // 常为 null；两者都要判断，否则会误判成来源未知。
        installer != null && installer in ADB_INSTALLERS -> InstallOrigin.ADB
        initiating != null && initiating in ADB_INSTALLERS -> InstallOrigin.ADB
        initiating != null && isBrowserLike(initiating) -> InstallOrigin.BROWSER_OR_LOCAL
        installer != null && isBrowserLike(installer) -> InstallOrigin.BROWSER_OR_LOCAL
        installer != null && installer in KNOWN_LOCAL_INSTALLERS -> InstallOrigin.BROWSER_OR_LOCAL
        else -> InstallOrigin.UNKNOWN
    }
}

internal fun isBrowserLike(packageName: String): Boolean {
    val lower = packageName.lowercase(Locale.ROOT)
    return lower in KNOWN_BROWSERS || BROWSER_MARKERS.any { it in lower }
}

data class RestrictedSettingsAssessment(
    val likelyRestricted: Boolean,
    val origin: InstallOrigin,
    val reason: String?,
)

/**
 * Android 13 起，浏览器 / 本地文件安装的应用无障碍开关默认受限。
 * 从应用商店安装的应用不受影响；ADB 安装属于开发途径，不触发受限设置
 * （API 36 实测写回后服务可正常绑定）；来源无法确认时按可能受限处理，给出保守引导。
 */
fun assessRestrictedSettings(
    sdkInt: Int,
    installerPackageName: String?,
    initiatingPackageName: String?,
    packageSource: Int?,
): RestrictedSettingsAssessment {
    val origin = classifyInstallOrigin(installerPackageName, initiatingPackageName, packageSource)
    if (sdkInt < 33) return RestrictedSettingsAssessment(false, origin, null)
    return when (origin) {
        InstallOrigin.STORE,
        InstallOrigin.ADB,
        -> RestrictedSettingsAssessment(false, origin, null)
        InstallOrigin.BROWSER_OR_LOCAL -> RestrictedSettingsAssessment(
            likelyRestricted = true,
            origin = origin,
            reason = "本应用通过浏览器或本地文件安装，Android 13+ 默认启用受限设置；若无障碍开关灰置，需先在应用信息中允许受限设置。",
        )
        InstallOrigin.UNKNOWN -> RestrictedSettingsAssessment(
            likelyRestricted = true,
            origin = origin,
            reason = "无法确认安装来源；若无障碍开关灰置，请按受限设置处理：应用信息 → ⋮ → 允许受限设置。",
        )
    }
}
