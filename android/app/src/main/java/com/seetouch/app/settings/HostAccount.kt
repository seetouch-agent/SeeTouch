package com.seetouch.app.settings

import android.util.Base64
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom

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

    private fun base64Url(bytes: ByteArray): String =
        Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
}
