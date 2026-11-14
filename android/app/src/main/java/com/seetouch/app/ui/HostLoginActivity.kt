package com.seetouch.app.ui

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.lifecycleScope
import com.seetouch.app.settings.AppSettings
import com.seetouch.app.settings.HostAccount
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.UUID

/** 登录即用：Casdoor 登录页 → PKCE 换 token → 写入 relay 配置与额度。 */
class HostLoginActivity : ComponentActivity() {
    private val verifier = HostAccount.newVerifier()
    private val state = UUID.randomUUID().toString()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                HostLoginScreen(
                    authorizeUrl = HostAccount.authorizeUrl(HostAccount.challenge(verifier), state),
                    onRedirect = ::completeLogin,
                    onCancel = { finish() },
                )
            }
        }
    }

    private fun completeLogin(uri: Uri) {
        if (uri.getQueryParameter("state") != state) {
            fail("登录状态校验失败，请重试")
            return
        }
        val code = uri.getQueryParameter("code")
        if (code.isNullOrBlank()) {
            fail("未拿到授权码，请重试")
            return
        }
        lifecycleScope.launch {
            runCatching { withContext(Dispatchers.IO) { exchange(code) } }
                .onSuccess { session ->
                    AppSettings(this@HostLoginActivity).applyHostSession(
                        session.token, session.refresh, session.email,
                    )
                    refreshUsage(session.token)
                    setResult(Activity.RESULT_OK)
                    finish()
                }
                .onFailure { fail(it.message ?: "登录失败") }
        }
    }

    private fun fail(message: String) {
        setResult(Activity.RESULT_CANCELED, Intent().putExtra("error", message))
        finish()
    }

    private data class Session(val token: String, val refresh: String, val email: String)

    private fun exchange(code: String): Session {
        val body = listOf(
            "grant_type" to "authorization_code",
            "client_id" to HostAccount.CLIENT_ID,
            "code" to code,
            "redirect_uri" to HostAccount.REDIRECT_URI,
            "code_verifier" to verifier,
        ).joinToString("&") { (k, v) -> "$k=${URLEncoder.encode(v, "UTF-8")}" }

        val conn = URL(HostAccount.TOKEN_URL).openConnection() as HttpURLConnection
        conn.requestMethod = "POST"
        conn.doOutput = true
        conn.setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
        conn.outputStream.use { it.write(body.toByteArray()) }
        val text = conn.inputStream.bufferedReader().use { it.readText() }
        val json = JSONObject(text)
        val token = json.optString("access_token")
        if (token.isBlank()) error(json.optString("msg", "换取 token 失败"))
        return Session(token, json.optString("refresh_token"), emailFromToken(token))
    }

    private fun emailFromToken(token: String): String = runCatching {
        val payload = token.split(".")[1]
        val json = String(android.util.Base64.decode(payload, android.util.Base64.URL_SAFE or android.util.Base64.NO_WRAP))
        JSONObject(json).optString("email")
    }.getOrDefault("")

    private fun refreshUsage(token: String) {
        lifecycleScope.launch(Dispatchers.IO) {
            runCatching {
                val conn = URL(HostAccount.USAGE_URL).openConnection() as HttpURLConnection
                conn.setRequestProperty("Authorization", "Bearer $token")
                val json = JSONObject(conn.inputStream.bufferedReader().use { it.readText() })
                val data = json.getJSONObject("data")
                val plan = data.getJSONObject("plan")
                AppSettings(this@HostLoginActivity).apply {
                    hostPlan = plan.optString("id")
                    hostRemainingTokens = plan.optLong("remaining_tokens", -1L)
                }
            }
        }
    }
}

@Composable
private fun HostLoginScreen(authorizeUrl: String, onRedirect: (Uri) -> Unit, onCancel: () -> Unit) {
    var loading by remember { mutableStateOf(true) }
    Column(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("登录或注册", style = MaterialTheme.typography.titleLarge)
            Text(
                "使用 Gradence 账号登录后即可直接使用，无需填写 API Key。截图与指令会经过托管服务。",
                style = MaterialTheme.typography.bodySmall,
            )
        }
        if (loading) CircularProgressIndicator(Modifier.align(Alignment.CenterHorizontally))
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { context ->
                WebView(context).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    webViewClient = object : WebViewClient() {
                        override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                            loading = false
                        }

                        override fun shouldOverrideUrlLoading(view: WebView?, url: String): Boolean {
                            if (url.startsWith("seetouch://")) {
                                onRedirect(Uri.parse(url))
                                return true
                            }
                            return false
                        }
                    }
                    loadUrl(authorizeUrl)
                }
            },
        )
        TextButton(onClick = onCancel, modifier = Modifier.align(Alignment.CenterHorizontally)) {
            Text("取消")
        }
    }
}
