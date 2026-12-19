package com.seetouch.app.device

import org.junit.Assert.*
import org.junit.Test

class SensitiveScreenDetectorTest {
    @Test fun credentialPagesTriggerTakeoverWithoutReturningContents() {
        val cases = listOf("请输入验证码", "支付密码", "请使用指纹验证身份", "请完成人脸验证", "拖动滑块完成验证", "请先登录")
        for (text in cases) {
            val reason = SensitiveScreenDetector.reason(listOf(SensitiveScreenDetector.Node(text, false, false)))
            assertNotNull(text, reason)
            assertFalse(reason!!.contains("private-value"))
        }
        assertNotNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("private-value", true, true))))
    }

    @Test fun settingsEntriesAreNotBiometricChallenges() {
        for (label in listOf("生物识别和密码", "指纹解锁", "面容识别", "使用指纹验证设置", "开启指纹验证",
            "Fingerprint unlock", "Face ID & Passcode", "Use fingerprint to verify settings")) {
            assertNull(label, SensitiveScreenDetector.reason(listOf(
                SensitiveScreenDetector.Node("声音和振动", false, false),
                SensitiveScreenDetector.Node(label, false, false),
                SensitiveScreenDetector.Node("取消", false, false))))
        }
    }

    @Test fun explicitBiometricPromptOnSettingsStillRequiresTakeover() {
        for (prompt in listOf("请使用指纹验证身份。", "请完成人脸验证", "请将手指放在指纹传感器上", "请将面部对准摄像头",
            "Use your fingerprint to verify your identity.", "Touch the fingerprint sensor", "Verify your identity with Face ID")) {
            assertEquals(prompt, "需要用户完成生物识别", SensitiveScreenDetector.reason(listOf(
                SensitiveScreenDetector.Node("生物识别和密码", false, false),
                SensitiveScreenDetector.Node(prompt, false, false))))
        }
    }

    @Test fun unrelatedLabelsCannotFormBiometricChallenge() {
        assertNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("请使用", false, false),
            SensitiveScreenDetector.Node("指纹验证身份", false, false))))
        assertNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("请使用", false, false, hint = "指纹验证身份"))))
        assertEquals("需要用户完成生物识别", SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("", false, false, description = "请完成人脸验证"))))
    }

    @Test fun loginFormTriggersButOrdinarySearchAndLoginLinkDoNot() {
        assertNotNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("登录", false, true))))
        assertNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("搜索视频", false, true))))
        assertNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("登录", false, false))))
        assertNull(SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("搜索", false, true),
            SensitiveScreenDetector.Node("登录", false, false))))
    }

    @Test fun qrLoginRequiresTakeoverBeforeAnyInput() {
        val reason = "需要用户在目标应用完成登录"
        val code = SensitiveScreenDetector.Node("", false, false, description = "二维码")
        for (alternative in listOf("其他方式登录", "其他登录方式", "切换登录方式")) {
            assertEquals(reason, SensitiveScreenDetector.reason(listOf(
                code, SensitiveScreenDetector.Node(alternative, false, false))))
        }
        assertEquals(reason, SensitiveScreenDetector.reason(listOf(
            SensitiveScreenDetector.Node("扫码登录", false, false, hint = "其他登录方式"))))
        for (prompt in listOf("请扫码登录", "请使用手机淘宝扫描二维码登录。")) {
            assertEquals(reason, SensitiveScreenDetector.reason(listOf(
                SensitiveScreenDetector.Node(prompt, false, false))))
        }
        assertEquals(ScreenSafety.PASSWORD_REASON, SensitiveScreenDetector.reason(listOf(
            code, SensitiveScreenDetector.Node("其他方式登录", false, false),
            SensitiveScreenDetector.Node("", true, true))))
    }

    @Test fun ordinaryQrCodeLoginLinksAndArticlesDoNotTriggerTakeover() {
        for (labels in listOf(listOf("二维码"), listOf("二维码", "登录"), listOf("扫码登录"),
            listOf("如何扫码登录", "其他登录方式"), listOf("二维码", "切换登录方式教程"),
            listOf("请扫码登录的常见问题"))) {
            assertNull(labels.toString(), SensitiveScreenDetector.reason(
                labels.map { SensitiveScreenDetector.Node(it, false, false) }))
        }
    }
}
