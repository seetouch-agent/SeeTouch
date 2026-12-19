package com.seetouch.app.ui

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.lifecycle.lifecycleScope
import com.seetouch.app.settings.AppSettings
import com.seetouch.app.settings.HostAccount
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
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
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            SeeTouchTheme {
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
            val exchangeResult = runCatching { withContext(Dispatchers.IO) { exchange(code) } }
            val session = exchangeResult.getOrNull()
            if (session == null) {
                fail(exchangeResult.exceptionOrNull()?.message ?: "登录失败")
                return@launch
            }
            val settings = AppSettings(this@HostLoginActivity)
            settings.applyHostSession(session.token, session.refresh, session.email)
            // 登录成功先尝试拿一次额度，最多等 10 秒；失败保留旧值，让用户可在设置里重试。
            val usage = runCatching {
                withTimeout(10_000) {
                    withContext(Dispatchers.IO) { HostAccount.fetchUsage(session.token) }
                }
            }.getOrNull()
            if (usage != null) {
                if (usage.plan.isNotBlank()) settings.hostPlan = usage.plan
                if (usage.remainingTokens >= 0) settings.hostRemainingTokens = usage.remainingTokens
            } else {
                Toast.makeText(this@HostLoginActivity, "额度获取失败，可在设置中点击「刷新额度」重试",
                    Toast.LENGTH_SHORT).show()
            }
            setResult(Activity.RESULT_OK)
            finish()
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
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun HostLoginScreen(authorizeUrl: String, onRedirect: (Uri) -> Unit, onCancel: () -> Unit) {
    var loading by rememberSaveable { mutableStateOf(true) }
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                title = { Text("安全登录", fontWeight = FontWeight.SemiBold) },
                navigationIcon = { IconButton(onClick = onCancel) { Icon(Icons.Rounded.ArrowBack, "取消登录") } },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
            )
        },
    ) { padding ->
        Box(Modifier.fillMaxSize().padding(padding).safeDrawingPadding(), contentAlignment = Alignment.TopCenter) {
            Column(Modifier.fillMaxSize().widthIn(max = 720.dp).padding(horizontal = 16.dp)) {
                Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) {
                        Icon(Icons.Rounded.Lock, null, Modifier.padding(10.dp).size(22.dp), tint = MaterialTheme.colorScheme.primary)
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("登录或注册", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                        Text("完成后自动返回 SeeTouch", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                ElevatedCard(
                    modifier = Modifier.fillMaxWidth().weight(1f),
                    shape = RoundedCornerShape(24.dp),
                ) {
                    Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.surface)) {
                        AndroidView(
                            modifier = Modifier.fillMaxSize(),
                            factory = { context ->
                                WebView(context).apply {
                                    settings.javaScriptEnabled = true
                                    settings.domStorageEnabled = true
                                    setBackgroundColor(android.graphics.Color.TRANSPARENT)
                                    webViewClient = object : WebViewClient() {
                                        override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                                            loading = true
                                        }

                                        override fun onPageFinished(view: WebView?, url: String?) {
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
                        if (loading) {
                            Surface(
                                modifier = Modifier.fillMaxSize(),
                                color = MaterialTheme.colorScheme.surface.copy(alpha = 0.96f),
                            ) {
                                Column(
                                    Modifier.fillMaxSize().padding(24.dp),
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                ) {
                                    Spacer(Modifier.weight(1f))
                                    CircularProgressIndicator()
                                    Spacer(Modifier.height(16.dp))
                                    Text("正在打开安全登录页…", fontWeight = FontWeight.SemiBold)
                                    Text(
                                        "首次加载可能需要几秒钟",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                    Spacer(Modifier.weight(1f))
                                }
                            }
                        }
                    }
                }
                Text(
                    "登录信息由 Gradence 处理；SeeTouch 不会读取你的密码。",
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 12.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}
