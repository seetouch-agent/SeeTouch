package com.seetouch.app.task

import org.json.JSONObject
import org.json.JSONArray

/** Text-only defence. Device credential-screen detection must run before capture. */
class CredentialPrivacy(initial: String = "") {
    private val known = mutableSetOf<String>()
    init { redact(initial) }
    @Synchronized fun redact(text: String): String {
        var safe = LABELLED.replace(text) { match ->
            val value = match.groupValues[2]
            if (value != "[已隐藏]") known.add(value)
            match.groupValues[1] + "[已隐藏]"
        }
        safe = KEY.replace(safe, "[已隐藏]")
        known.sortedByDescending { it.length }.filter { it.isNotEmpty() }.forEach {
            safe = safe.replace(it, "[已隐藏]")
        }
        return safe
    }
    @Synchronized fun redactJson(text: String): String {
        val root = JSONObject(text)
        fun collectSecret(value: Any?) {
            when (value) {
                is JSONObject -> value.keys().asSequence().forEach { collectSecret(value.get(it)) }
                is JSONArray -> (0 until value.length()).forEach { collectSecret(value.get(it)) }
                is String, is Number -> known.add(value.toString())
            }
        }
        fun visit(value: Any?, collectOnly: Boolean): Any? = when (value) {
            is JSONObject -> value.apply { keys().asSequence().toList().forEach { key ->
                val child = get(key)
                val credential = SECRET_FIELD.matches(key) && child != JSONObject.NULL && child !is Boolean
                if (collectOnly && credential) collectSecret(child)
                val cleaned = visit(child, collectOnly)
                if (!collectOnly) put(key, if (credential) "[已隐藏]" else cleaned)
            } }
            is JSONArray -> value.apply { for (i in 0 until length()) {
                val cleaned = visit(get(i), collectOnly)
                if (!collectOnly) put(i, cleaned)
            } }
            is String -> redact(value)
            else -> value
        }
        visit(root, true)
        visit(root, false)
        return root.toString()
    }
    /** Storage-only contact masking. Runtime actions still need valid phone/email inputs. */
    @Synchronized fun redactArtifactJson(text: String): String {
        val root = JSONObject(redactJson(text))
        fun scrub(value: Any?): Any? = when (value) {
            is JSONObject -> value.apply { keys().asSequence().toList().forEach { key ->
                if (key !in ARTIFACT_REFERENCES) put(key, scrub(get(key)))
            } }
            is JSONArray -> value.apply { for (i in 0 until length()) put(i, scrub(get(i))) }
            is String -> MOBILE.replace(EMAIL.replace(value, "[已隐藏邮箱]"), "[已隐藏手机号]")
            else -> value
        }
        scrub(root)
        return root.toString()
    }
    companion object {
        private val ARTIFACT_REFERENCES = setOf("task_id", "event_id", "screenshot", "path",
            "source_screenshot", "answer_screenshot", "runs_dir", "db_path", "memory_id",
            "used_memory_ids", "learned_memory_id")
        private val EMAIL = Regex("(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@" +
            "[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?" +
            "(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+(?![A-Za-z0-9_-])")
        private val MOBILE = Regex("(?<![A-Za-z0-9_])(?:\\+?86[ -]?)?1[3-9][0-9]{9}(?![A-Za-z0-9_])")
        private val SECRET_FIELD = Regex("(?:支付密码|登录密码|密码|验证码|动态口令|password|passcode|otp|api[_ -]?key|access[_ -]?token|payment_password|verification_code|pin)", RegexOption.IGNORE_CASE)
        private val LABELLED = Regex(
            """((?:支付密码|登录密码|密码|验证码|动态口令|(?<![A-Za-z])(?:password|passcode|otp|api[_ -]?key|access[_ -]?token)(?![A-Za-z]))""" +
                """(?:[\s"']*[:：=是为][\s"']*|\s+is\s+|[\s"']+|(?=[A-Za-z0-9])))([^\s,，。;；"'<>}{]+)""",
            RegexOption.IGNORE_CASE)
        private val KEY = Regex("\\b(?:sk-[A-Za-z0-9_-]{12,}|glpat-[A-Za-z0-9_-]{10,})\\b")
    }
}

object ConfirmationPolicy {
    const val DEFAULT_SECONDS = 60
    const val MIN_SECONDS = 30
    const val MAX_SECONDS = 300
    fun normalize(seconds: Int) = seconds.coerceIn(MIN_SECONDS, MAX_SECONDS)
    fun accepts(replyId: Long, pendingId: Long, running: Boolean) = running && replyId == pendingId
}

object AutomationSurfacePolicy {
    fun blocked(activePackage: String?, ownPackage: String) =
        activePackage == ownPackage || activePackage == "com.android.systemui"

    fun targetWindowReady(activePackage: String?, ownPackage: String): Boolean =
        !activePackage.isNullOrBlank() && !blocked(activePackage, ownPackage)
}
