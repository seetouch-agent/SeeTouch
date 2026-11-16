package com.seetouch.app.device

/** Pure local classification. Return fixed labels, never field contents or credentials. */
object SensitiveScreenDetector {
    data class Node(val text: String, val password: Boolean, val editable: Boolean,
                    val description: String? = null, val hint: String? = null) {
        fun labels() = listOfNotNull(text, description, hint)
    }

    // Match a complete instruction, not a feature name or a substring of a settings label.
    // Keep these patterns aligned with the PC detector in seetouch/safety/privacy.py.
    private const val METHOD = "(?:指纹|面容(?:识别)?|人脸(?:识别)?|生物识别)"
    private val biometricPrompts = listOf(
        Regex("请(?:使用|通过)$METHOD(?:进行)?(?:身份验证|验证(?:身份)?|认证(?:身份)?|解锁)"),
        Regex("请(?:完成|进行)$METHOD(?:身份)?(?:验证|认证)"),
        Regex("请(?:验证|确认)(?:您的?)?(?:指纹|面容|人脸)"),
        Regex("(?:请)?(?:将|把)手指(?:放在|放到|放于)(?:屏幕上的?)?指纹(?:识别区(?:域)?|传感器)(?:上)?"),
        Regex("(?:请)?(?:将|把)(?:面部|人脸)对准(?:前置)?摄像头"),
        Regex("(?:please )?(?:use (?:your )?(?:fingerprint|face id|face recognition|biometrics) to (?:verify(?: your identity)?|authenticate|unlock)|verify your identity (?:with|using) (?:your )?(?:fingerprint|face id|face recognition|biometrics))", RegexOption.IGNORE_CASE),
        Regex("(?:please )?(?:touch (?:the |your )?fingerprint sensor|place your finger on (?:the )?(?:fingerprint )?sensor|look at (?:the|your) (?:screen|camera) to (?:verify your identity|unlock))", RegexOption.IGNORE_CASE),
    )
    private val whitespace = Regex("\\s+")

    private fun isBiometricPrompt(label: String): Boolean {
        val normalized = whitespace.replace(label.trim(), " ").trimEnd('.', '!', '。', '！')
        return biometricPrompts.any { it.matches(normalized) }
    }

    fun reason(nodes: List<Node>): String? {
        if (nodes.any { it.password }) return ScreenSafety.PASSWORD_REASON
        val text = nodes.joinToString(" ") { it.labels().joinToString(" ") }.lowercase()
        if (listOf("支付密码", "payment password", "pay password").any { it in text })
            return "需要用户输入支付密码"
        if (listOf("验证码", "verification code", "one-time", "验证短信").any { it in text } || Regex("\\botp\\b").containsMatchIn(text))
            return "需要用户完成验证码验证"
        if (nodes.any { node -> node.labels().any(::isBiometricPrompt) })
            return "需要用户完成生物识别"
        if (listOf("滑块", "拖动滑动", "拖动滑块", "slide to verify", "captcha").any { it in text })
            return "需要用户完成滑块或人机验证"
        if (listOf("请先登录", "登录后继续", "登录以继续", "sign in to continue", "log in to continue").any { it in text } ||
            (nodes.any { it.editable } && listOf("登录", "登陆", "sign in", "log in").any { it in text } &&
                (listOf("手机号", "用户名", "账号", "邮箱", "phone number", "email", "username").any { it in text } ||
                    !listOf("搜索", "search").any { it in text })))
            return "需要用户在目标应用完成登录"
        return null
    }
}
