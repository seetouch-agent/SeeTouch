package com.seetouch.app.settings

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

/** 托管会话换来的 token 对。 */
data class HostToken(val accessToken: String, val refreshToken: String)

/** 托管账号额度快照；remainingTokens 为负数表示服务端未返回。 */
data class HostUsage(val plan: String, val remainingTokens: Long)

/** Gradence 托管账号常量；SeeTouch 独立 OAuth 应用。 */
object HostAccount {
    const val CLIENT_ID = "fd793a54a9f20e1de081"
    const val REDIRECT_URI = "seetouch://oauth"
    const val AUTHORIZE_URL = "https://id.gradence.com.cn/login/oauth/authorize"
    const val TOKEN_URL = "https://id.gradence.com.cn/api/login/oauth/access_token"
    const val USAGE_URL = "https://relay.gradence.com.cn/account/usage"
    const val BASE_URL = "https://relay.gradence.com.cn/v1"
    const val MODEL_ID = "deepseek-flash"
    const val SCOPE = "openid profile model:invoke"

    /** 额度/刷新请求的超时；远端不可用时尽快失败并让 UI 可重试。 */
    const val TIMEOUT_MILLIS = 8_000

    /**
     * 可注入的 HTTP 传输层，默认走 HttpURLConnection。
     * 单测直接替换这两个函数即可完全离线验证 refresh/fetchUsage。
     */
    internal var postForm: (String, String) -> String? = { url, body -> httpPost(url, body) }
    internal var getJson: (String, String) -> String? = { url, authorization -> httpGet(url, authorization) }

    /** 仅测试用：恢复真实网络实现，避免用例之间互相污染。 */
    internal fun resetTransport() {
        postForm = { url, body -> httpPost(url, body) }
        getJson = { url, authorization -> httpGet(url, authorization) }
    }

    fun newVerifier(): String {
        val bytes = ByteArray(48).also { SecureRandom().nextBytes(it) }
        return base64Url(bytes)
    }

    fun challenge(verifier: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray())
        return base64Url(digest)
    }

    fun authorizeUrl(challenge: String, state: String): String = buildString {
        append(AUTHORIZE_URL)
        append("?client_id=").append(CLIENT_ID)
        append("&response_type=code")
        append("&redirect_uri=").append(URLEncoder.encode(REDIRECT_URI, "UTF-8"))
        append("&scope=").append(URLEncoder.encode(SCOPE, "UTF-8"))
        append("&state=").append(state)
        append("&code_challenge=").append(challenge)
        append("&code_challenge_method=S256")
        append("&organization=gradence")
    }

    /**
     * JWT 是否已过期（或即将过期）。无法解析、缺少 exp 时一律按已过期处理，
     * 让调用方提前刷新而不是发一个注定 401 的请求。
     */
    fun isExpired(token: String, skewSeconds: Long = 300): Boolean {
        if (token.isBlank()) return true
        return try {
            val payload = token.split(".")[1]
            // JWT 使用 URL-safe 无填充 Base64；java.util.Base64 在 Android 8.0+ 与 JVM 单测都可用。
            val json = JSONObject(String(Base64.getUrlDecoder().decode(payload), Charsets.UTF_8))
            val expiresAt = if (json.has("exp")) json.optLong("exp") else 0L
            if (expiresAt <= 0L) return true
            System.currentTimeMillis() / 1000L >= expiresAt - skewSeconds
        } catch (_: Exception) {
            true
        }
    }

    /** 用 refresh_token 换新的 access_token；失败返回 null，由调用方决定是否重登。 */
    fun refresh(refreshToken: String): HostToken? {
        if (refreshToken.isBlank()) return null
        val body = form(
            "grant_type" to "refresh_token",
            "client_id" to CLIENT_ID,
            "refresh_token" to refreshToken,
        )
        val text = runCatching { postForm(TOKEN_URL, body) }.getOrNull() ?: return null
        return runCatching {
            val json = JSONObject(text)
            val access = json.optString("access_token")
            if (access.isBlank()) return@runCatching null
            HostToken(access, json.optString("refresh_token").ifBlank { refreshToken })
        }.getOrNull()
    }

    /** 拉取套餐与剩余额度；网络、解析或鉴权失败均返回 null 以便 UI 提示重试。 */
    fun fetchUsage(token: String): HostUsage? {
        if (token.isBlank()) return null
        val text = runCatching { getJson(USAGE_URL, "Bearer $token") }.getOrNull() ?: return null
        return runCatching {
            val root = JSONObject(text)
            val data = root.optJSONObject("data") ?: root
            val plan = data.optJSONObject("plan")
            val remaining = when {
                plan != null && plan.has("remaining_tokens") -> plan.optLong("remaining_tokens")
                data.has("remaining_tokens") -> data.optLong("remaining_tokens")
                else -> -1L
            }
            HostUsage(
                plan = plan?.optString("id").orEmpty().ifBlank { data.optString("plan") },
                remainingTokens = remaining,
            )
        }.getOrNull()
    }

    private fun form(vararg fields: Pair<String, String>): String = fields.joinToString("&") { (key, value) ->
        "$key=${URLEncoder.encode(value, "UTF-8")}"
    }

    private fun httpPost(url: String, body: String): String? = request(
        url, "POST", body, mapOf("Content-Type" to "application/x-www-form-urlencoded"),
    )

    private fun httpGet(url: String, authorization: String): String? = request(
        url, "GET", null, mapOf("Authorization" to authorization),
    )

    private fun request(url: String, method: String, body: String?, headers: Map<String, String>): String? =
        runCatching {
            val conn = URL(url).openConnection() as HttpURLConnection
            try {
                conn.requestMethod = method
                conn.connectTimeout = TIMEOUT_MILLIS
                conn.readTimeout = TIMEOUT_MILLIS
                headers.forEach { (name, value) -> conn.setRequestProperty(name, value) }
                if (body != null) {
                    conn.doOutput = true
                    conn.outputStream.use { it.write(body.toByteArray()) }
                }
                if (conn.responseCode !in 200..299) return@runCatching null
                conn.inputStream.bufferedReader().use { it.readText() }
            } finally {
                conn.disconnect()
            }
        }.getOrNull()

    private fun base64Url(bytes: ByteArray): String =
        Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
}
