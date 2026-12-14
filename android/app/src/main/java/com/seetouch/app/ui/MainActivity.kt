package com.seetouch.app.ui

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.Crossfade
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ArrowBack
import androidx.compose.material.icons.rounded.AccountCircle
import androidx.compose.material.icons.rounded.AddComment
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material.icons.rounded.HelpOutline
import androidx.compose.material.icons.rounded.History
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.KeyboardArrowRight
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material.icons.rounded.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.seetouch.app.R
import com.seetouch.app.BuildConfig
import com.seetouch.app.device.AccessibilityGrantState
import com.seetouch.app.device.AccessibilityStatus
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.history.HistoryClient
import com.seetouch.app.settings.AppSettings
import com.seetouch.app.settings.HostAccount
import com.seetouch.app.task.StepInfo
import com.seetouch.app.task.SystemInterruptionMonitor
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskExecutionService
import com.seetouch.app.task.TaskProgressDisplay
import com.seetouch.app.task.TaskResult
import com.seetouch.app.task.TaskResultStore
import com.seetouch.app.task.TaskStatus
import com.seetouch.app.task.TaskUiState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.lang.ref.WeakReference

class MainActivity : ComponentActivity() {
    private var requestedResultId by mutableStateOf<String?>(null)
    private var resumeVersion by mutableIntStateOf(0)

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        requestedResultId = intent.getStringExtra(EXTRA_RESULT_ID)
        pauseActiveTask()
    }

    override fun onStart() {
        super.onStart()
        visibleActivity = WeakReference(this)
        pauseActiveTask()
        lifecycleScope.launch {
            try {
                HistoryClient(applicationContext).cleanupIfDue()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                Log.w("SeeTouchHistory", "Foreground cleanup did not complete: ${error.javaClass.simpleName}")
            }
        }
    }

    override fun onResume() {
        super.onResume()
        resumeVersion++
    }

    override fun onStop() {
        if (visibleActivity?.get() === this) visibleActivity = null
        super.onStop()
    }

    private fun pauseActiveTask() {
        val state = TaskController.state.value
        if (state.workerActive && state.status == TaskStatus.RUNNING && state.pendingConfirmation == null) {
            TaskController.pause()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        val settings = AppSettings(this)
        requestedResultId = intent.getStringExtra(EXTRA_RESULT_ID)
        setContent {
            SeeTouchTheme {
                Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
                    SeeTouchApp(settings, requestedResultId, resumeVersion) { requestedResultId = null }
                }
            }
        }
    }

    companion object {
        const val EXTRA_RESULT_ID = "result_task_id"
        private var visibleActivity: WeakReference<MainActivity>? = null
        fun hideIfVisible() { visibleActivity?.get()?.moveTaskToBack(true) }
    }
}

private enum class AppPage { HOME, SETTINGS, PERMISSIONS, HELP, MEMORY, HISTORY, RECOVERY }

@Composable
private fun SeeTouchApp(
    settings: AppSettings,
    requestedId: String?,
    resumeVersion: Int,
    onHandled: () -> Unit,
) {
    var page by rememberSaveable { mutableStateOf(AppPage.HOME) }
    var onboardingStep by rememberSaveable {
        mutableIntStateOf(when {
            settings.onboardingComplete && !settings.privacyAccepted -> 1
            settings.onboardingComplete -> -1
            else -> 0
        })
    }
    var resultError by remember { mutableStateOf<String?>(null) }
    var result by remember { mutableStateOf<TaskResult?>(null) }
    var lastResultId by remember { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    val state by TaskController.state.collectAsState()

    LaunchedEffect(requestedId) {
        if (requestedId != null) {
            result = state.result?.takeIf { it.taskId == requestedId }
                ?: withContext(Dispatchers.IO) { TaskResultStore(context).load(requestedId) }
            if (result == null) resultError = "任务不存在或已被删除，请到任务历史中查看其他记录。"
            onboardingStep = -1
            page = AppPage.HOME
            onHandled()
        }
    }
    LaunchedEffect(state.result) {
        val updated = state.result
        if (state.taskGeneration > 0 && updated != null) {
            if (page != AppPage.HISTORY && (result?.taskId == updated.taskId || lastResultId != updated.taskId)) {
                result = updated
                page = AppPage.HOME
            }
            lastResultId = updated.taskId
        }
    }

    when {
        onboardingStep >= 0 -> OnboardingFlow(
            step = onboardingStep,
            settings = settings,
            resumeVersion = resumeVersion,
            onStepChange = { onboardingStep = it },
            onFinish = { settings.onboardingComplete = true; onboardingStep = -1 },
        )
        result != null -> Column(Modifier.fillMaxSize().safeDrawingPadding()) {
            if (state.workerActive || state.status != TaskStatus.IDLE) TaskInteractionControls(state)
            ResultDetails(result!!) { result = null }
        }
        page == AppPage.HISTORY -> Column(Modifier.fillMaxSize().safeDrawingPadding()) {
            TaskInteractionControls(state)
            HistoryScreen(onBack = { page = AppPage.HOME }, modifier = Modifier.weight(1f))
        }
        page == AppPage.RECOVERY -> RecoveryScreen(settings) { page = AppPage.HOME }
        page == AppPage.MEMORY -> Column(Modifier.fillMaxSize().safeDrawingPadding()) {
            TaskInteractionControls(state)
            AgentMemoryScreen { page = AppPage.SETTINGS }
        }
        page == AppPage.SETTINGS -> SettingsScreen(
            settings, { page = AppPage.MEMORY }, { page = AppPage.HISTORY }, { page = AppPage.RECOVERY }, { page = AppPage.PERMISSIONS },
            { page = AppPage.HELP }, { page = AppPage.HOME },
        )
        page == AppPage.PERMISSIONS -> PermissionCenter(settings, resumeVersion) { page = AppPage.SETTINGS }
        page == AppPage.HELP -> HelpScreen { page = AppPage.SETTINGS }
        else -> TaskScreen(
            settings, resumeVersion, { page = AppPage.SETTINGS }, { result = it },
            { page = AppPage.HISTORY }, { page = AppPage.PERMISSIONS }, { page = AppPage.RECOVERY },
        )
    }

    state.pendingConfirmation?.let { ConfirmationCard(it) }
    resultError?.let { message ->
        AlertDialog(
            onDismissRequest = { resultError = null },
            title = { Text("无法打开任务结果") }, text = { Text(message) },
            confirmButton = {
                TextButton(onClick = { resultError = null; result = null; page = AppPage.HISTORY }) {
                    Text("查看任务历史")
                }
            },
            dismissButton = { TextButton(onClick = { resultError = null }) { Text("关闭") } },
        )
    }
}

@Composable
private fun OnboardingFlow(
    step: Int,
    settings: AppSettings,
    resumeVersion: Int,
    onStepChange: (Int) -> Unit,
    onFinish: () -> Unit,
) {
    when (step) {
        0 -> WelcomeStep { onStepChange(1) }
        1 -> PrivacyStep(settings.privacyAccepted, {
            settings.privacyAccepted = true
            if (settings.onboardingComplete) onFinish() else onStepChange(2)
        }) { onStepChange(0) }
        2 -> OnboardingModelStep(settings, { onStepChange(1) }) { onStepChange(3) }
        3 -> OnboardingPermissionStep(settings, resumeVersion, { onStepChange(2) }) { onStepChange(4) }
        else -> OnboardingCompleteStep(settings, { onStepChange(3) }, onFinish)
    }
}

@Composable
private fun WelcomeStep(onNext: () -> Unit) {
    Box(
        Modifier.fillMaxSize().background(
            Brush.verticalGradient(
                listOf(
                    MaterialTheme.colorScheme.primaryContainer,
                    MaterialTheme.colorScheme.background,
                    MaterialTheme.colorScheme.background,
                ),
            ),
        ).safeDrawingPadding().padding(horizontal = 24.dp, vertical = 20.dp),
    ) {
        Column(
            Modifier.fillMaxSize().widthIn(max = 560.dp).align(Alignment.Center),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Spacer(Modifier.weight(0.35f))
            Surface(
                shape = CircleShape,
                color = MaterialTheme.colorScheme.surface.copy(alpha = 0.72f),
                shadowElevation = 10.dp,
            ) {
                Image(painterResource(R.drawable.seetouch_orb), "SeeTouch", Modifier.padding(10.dp).size(132.dp))
            }
            Spacer(Modifier.height(18.dp))
            Text("SeeTouch", style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)
            Text(
                "说出目标，剩下的交给手机助手",
                style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(22.dp))
            ElevatedCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(24.dp),
                colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surface.copy(alpha = 0.94f)),
                elevation = CardDefaults.elevatedCardElevation(defaultElevation = 2.dp),
            ) {
                Column(Modifier.padding(horizontal = 18.dp, vertical = 10.dp)) {
                    WelcomeBenefit(Icons.Rounded.PlayArrow, "一句话发起任务", "支持首页和悬浮球两种入口")
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    WelcomeBenefit(Icons.Rounded.Tune, "跨应用完成操作", "实时显示进度，随时可以暂停")
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    WelcomeBenefit(Icons.Rounded.Lock, "关键操作先确认", "发送、删除等操作由你决定")
                }
            }
            Spacer(Modifier.weight(1f))
            Button(onClick = onNext, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("开始设置") }
            Spacer(Modifier.height(12.dp))
            Text("约 2 分钟完成 · 可随时返回修改", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.outline)
        }
    }
}

@Composable
private fun WelcomeBenefit(icon: ImageVector, title: String, description: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) {
            Icon(icon, null, Modifier.padding(9.dp).size(20.dp), tint = MaterialTheme.colorScheme.primary)
        }
        Spacer(Modifier.width(12.dp))
        Column {
            Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
            Text(description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun PrivacyStep(accepted: Boolean, onAccepted: () -> Unit, onBack: () -> Unit) {
    val context = LocalContext.current
    var checked by remember(accepted) { mutableStateOf(accepted) }
    OnboardingScaffold("隐私说明", 2, onBack, scrollable = true) {
        Text("先了解数据如何使用", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text("这些信息仅用于完成你主动发起的任务。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(16.dp))
        ElevatedCard(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(24.dp),
            colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
        ) {
            Column(Modifier.padding(horizontal = 16.dp, vertical = 4.dp)) {
                PrivacyItem(Icons.Rounded.Info, "屏幕内容", "执行任务时截取当前屏幕，并发送给你选择的模型服务。")
                PrivacyItem(Icons.Rounded.Lock, "本地记录", "任务结果保存在本机；截图默认保留 7 天，可随时删除。")
                PrivacyItem(Icons.Rounded.CheckCircle, "无障碍服务", "仅在任务中读取界面，并执行点击、滑动和输入。")
                PrivacyItem(Icons.Rounded.Warning, "敏感操作", "发送、删除等操作会暂停，等待你确认。")
            }
        }
        Spacer(Modifier.height(16.dp))
        Surface(
            modifier = Modifier.fillMaxWidth().clickable { checked = !checked },
            shape = RoundedCornerShape(18.dp),
            color = if (checked) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainerHigh,
        ) {
            Row(Modifier.padding(horizontal = 12.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = checked, onCheckedChange = null)
                Text("我已阅读并同意第 ${AppSettings.PRIVACY_NOTICE_VERSION} 版隐私说明", modifier = Modifier.weight(1f))
            }
        }
        Spacer(Modifier.height(12.dp))
        Button(onClick = onAccepted, enabled = checked, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("同意并继续") }
        TextButton(onClick = { (context as? Activity)?.finish() }, modifier = Modifier.fillMaxWidth()) { Text("暂不同意并退出") }
        Spacer(Modifier.height(16.dp))
    }
}

@Composable
private fun PrivacyItem(icon: ImageVector, title: String, text: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalAlignment = Alignment.Top) {
        Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) {
            Icon(icon, null, Modifier.padding(10.dp).size(22.dp), tint = MaterialTheme.colorScheme.primary)
        }
        Spacer(Modifier.width(14.dp))
        Column {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(4.dp))
            Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun OnboardingModelStep(settings: AppSettings, onBack: () -> Unit, onNext: () -> Unit) {
    var provider by remember { mutableStateOf(settings.reasoner) }
    var apiKey by remember(provider) { mutableStateOf(settings.apiKeyFor(provider)) }
    var baseUrl by remember(provider) { mutableStateOf(settings.baseUrlFor(provider)) }
    var modelId by remember(provider) { mutableStateOf(settings.modelIdFor(provider)) }
    var showKey by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var hostInfo by remember {
        mutableStateOf(if (settings.hostedMode) hostSummary(settings) else "")
    }
    var manualExpanded by rememberSaveable { mutableStateOf(false) }
    OnboardingScaffold("模型配置", 3, onBack, scrollable = true) {
        Text("选择使用方式", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text("推荐账号登录，也可以使用自己的模型服务。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(16.dp))
        val context = LocalContext.current
        val hostLogin = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            if (result.resultCode == Activity.RESULT_OK) {
                provider = "openai"
                apiKey = settings.apiKeyFor(provider)
                baseUrl = settings.baseUrlFor(provider)
                modelId = settings.modelIdFor(provider)
                hostInfo = hostSummary(settings)
                onNext()
            } else {
                error = result.data?.getStringExtra("error") ?: "已取消登录"
            }
        }
        ElevatedCard(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(24.dp),
            colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.primaryContainer),
        ) {
            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primary) {
                        Icon(Icons.Rounded.AccountCircle, null, Modifier.padding(10.dp).size(24.dp), tint = MaterialTheme.colorScheme.onPrimary)
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("账号登录", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                        Text("自动配置模型和额度", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onPrimaryContainer)
                    }
                    Surface(shape = RoundedCornerShape(50), color = MaterialTheme.colorScheme.primary) {
                        Text("推荐", Modifier.padding(horizontal = 10.dp, vertical = 5.dp), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onPrimary)
                    }
                }
                Text(
                    "无需填写 API Key。截图与指令会经过 Gradence 托管服务。",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                )
                Button(
                    onClick = { hostLogin.launch(Intent(context, HostLoginActivity::class.java)) },
                    modifier = Modifier.fillMaxWidth().height(52.dp),
                ) { Text("使用 Gradence 账号登录（推荐）") }
            }
        }
        if (hostInfo.isNotBlank()) {
            Spacer(Modifier.height(10.dp))
            Text(hostInfo, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Medium)
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp)) }
        Spacer(Modifier.height(8.dp))
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            HorizontalDivider(Modifier.weight(1f), color = MaterialTheme.colorScheme.outlineVariant)
            Text("其他方式", Modifier.padding(horizontal = 12.dp), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.outline)
            HorizontalDivider(Modifier.weight(1f), color = MaterialTheme.colorScheme.outlineVariant)
        }
        TextButton(onClick = { manualExpanded = !manualExpanded }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
            Text(if (manualExpanded) "收起手动配置" else "手动配置模型服务")
        }
        if (manualExpanded) {
            ElevatedCard(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(22.dp),
                colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
            ) {
                Column(Modifier.padding(16.dp)) {
                    Text("使用自己的模型服务", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    Text("配置仅保存在本机，模型需要支持图片输入。", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Spacer(Modifier.height(12.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        ProviderChoice("OpenAI 兼容", provider == "openai") { provider = "openai" }
                        ProviderChoice("豆包", provider == "doubao") { provider = "doubao" }
                    }
                    Spacer(Modifier.height(12.dp))
                    OutlinedTextField(
                        value = apiKey, onValueChange = { apiKey = it; error = null }, label = { Text("API Key") },
                        modifier = Modifier.fillMaxWidth(), singleLine = true,
                        visualTransformation = if (showKey) VisualTransformation.None else PasswordVisualTransformation(),
                        trailingIcon = { TextButton(onClick = { showKey = !showKey }) { Text(if (showKey) "隐藏" else "显示") } },
                    )
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(value = baseUrl, onValueChange = { baseUrl = it; error = null }, label = { Text("接口地址") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(value = modelId, onValueChange = { modelId = it; error = null }, label = { Text(if (provider == "doubao") "模型 ID（可留空）" else "模型 ID") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                    Spacer(Modifier.height(16.dp))
                    Button(
                        onClick = {
                            error = AppSettings.validateConnection(provider, apiKey, baseUrl, modelId, settings.apiMode, settings.timeoutSeconds)
                            if (error == null) {
                                settings.saveConnection(provider, apiKey, baseUrl, modelId, settings.apiMode, settings.timeoutSeconds, settings.thinkingMode, settings.reasoningEffort, settings.maxSteps)
                                onNext()
                            }
                        },
                        modifier = Modifier.fillMaxWidth().height(52.dp),
                    ) { Text("保存并继续") }
                }
            }
        }
        TextButton(onClick = onNext, modifier = Modifier.fillMaxWidth()) { Text("稍后在设置中配置") }
    }
}

@Composable
private fun ProviderChoice(label: String, selected: Boolean, onClick: () -> Unit) {
    if (selected) FilledTonalButton(onClick = onClick) { Text(label) }
    else OutlinedButton(onClick = onClick) { Text(label) }
}

@Composable
private fun OnboardingPermissionStep(
    settings: AppSettings,
    resumeVersion: Int,
    onBack: () -> Unit,
    onNext: () -> Unit,
) {
    val context = LocalContext.current
    var refresh by remember { mutableIntStateOf(resumeVersion) }
    var statusTick by remember { mutableIntStateOf(0) }
    // 服务绑定有延迟：每秒重读一次系统授权，避免“已经开了但页面还显示未开启”。
    LaunchedEffect(resumeVersion) {
        while (true) {
            kotlinx.coroutines.delay(1000)
            statusTick++
        }
    }
    val notificationLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { refresh++ }
    val accessibilityState = remember(resumeVersion, refresh, statusTick) {
        AccessibilityStatus.state(context)
    }
    val accessibilityReady = accessibilityState == AccessibilityGrantState.GRANTED
    val notificationReady = remember(resumeVersion, refresh) { hasNotificationPermission(context) }
    OnboardingScaffold("必要权限", 4, onBack, scrollable = true) {
        Text("完成系统配置", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text("无障碍服务用于截图和执行操作；通知用于显示任务状态。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(18.dp))
        PermissionRow("无障碍服务", "执行点击、输入和滑动", accessibilityReady) { openAccessibilitySettings(context) }
        if (!accessibilityReady) AccessibilitySetupCard(
            revoked = accessibilityState == AccessibilityGrantState.REVOKED,
        ) { refresh++ }
        PermissionRow("通知权限", "任务在后台时显示进度", notificationReady) {
            if (Build.VERSION.SDK_INT >= 33) notificationLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (!notificationReady) NotificationDeniedHint()
        PhoneMonitoringPermission(refresh + resumeVersion) { notificationLauncher.launch(Manifest.permission.READ_PHONE_STATE) }
        PermissionRow("悬浮球入口", "从任意应用快速发起任务", settings.floatingEntryEnabled) {
            settings.floatingEntryEnabled = true
            SeeTouchAccessibilityService.instance?.refreshFloatingEntry()
            refresh++
        }
        Spacer(Modifier.height(12.dp))
        Button(onClick = onNext, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("继续") }
    }
}

@Composable
private fun OnboardingCompleteStep(settings: AppSettings, onBack: () -> Unit, onFinish: () -> Unit) {
    val configured = settings.connectionError() == null
    OnboardingScaffold("配置完成", 5, onBack) {
        Spacer(Modifier.weight(0.5f))
        Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) {
            Icon(Icons.Rounded.CheckCircle, null, Modifier.padding(24.dp).size(48.dp), tint = MaterialTheme.colorScheme.primary)
        }
        Spacer(Modifier.height(20.dp))
        Text("准备好了", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
        Text(if (configured) "现在可以从首页或悬浮球发起任务。" else "进入首页后，请先在设置中补充模型配置。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.weight(1f))
        Button(onClick = onFinish, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("进入 SeeTouch") }
    }
}

@Composable
private fun OnboardingScaffold(
    title: String,
    step: Int,
    onBack: () -> Unit,
    scrollable: Boolean = false,
    content: @Composable ColumnScope.() -> Unit,
) {
    Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).safeDrawingPadding()) {
        Column(Modifier.fillMaxSize().widthIn(max = 640.dp).align(Alignment.Center).padding(horizontal = 24.dp)) {
            Row(Modifier.fillMaxWidth().height(60.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onBack) { Icon(Icons.Rounded.ArrowBack, "返回") }
                Column(Modifier.weight(1f)) {
                    Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    Text("第 $step 步，共 5 步", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            LinearProgressIndicator(
                progress = { step / 5f },
                modifier = Modifier.fillMaxWidth().height(4.dp),
                trackColor = MaterialTheme.colorScheme.surfaceContainerHigh,
            )
            Spacer(Modifier.height(18.dp))
            val bodyModifier = if (scrollable) Modifier.fillMaxSize().verticalScroll(rememberScrollState()) else Modifier.fillMaxSize()
            Column(bodyModifier.padding(bottom = 24.dp), content = content)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TaskScreen(
    settings: AppSettings,
    resumeVersion: Int,
    onOpenSettings: () -> Unit,
    onOpenResult: (TaskResult) -> Unit,
    onOpenHistory: () -> Unit,
    onOpenPermissions: () -> Unit,
    onOpenRecovery: () -> Unit,
) {
    val context = LocalContext.current
    val state by TaskController.state.collectAsState()
    var instruction by rememberSaveable { mutableStateOf("") }
    var warning by remember { mutableStateOf<String?>(null) }
    var showAllSteps by rememberSaveable { mutableStateOf(false) }
    var statusTick by remember { mutableIntStateOf(0) }
    LaunchedEffect(resumeVersion) {
        while (true) {
            kotlinx.coroutines.delay(1000)
            statusTick++
        }
    }
    val accessibilityState = remember(resumeVersion, statusTick) {
        AccessibilityStatus.state(context)
    }
    val accessibilityReady = accessibilityState == AccessibilityGrantState.GRANTED
    val networkAvailable = remember(resumeVersion) { isNetworkAvailable(context) }
    val configured = settings.connectionError() == null
    val active = state.workerActive
    val hasConversation = state.status != TaskStatus.IDLE || state.instruction.isNotBlank()
    val listState = rememberLazyListState()

    fun submitInstruction() {
        warning = null
        val inputError = taskInputError(instruction)
        when {
            inputError != null -> warning = inputError
            TaskController.isRunning -> warning = "已有任务正在进行，请先终止当前任务"
            !configured -> warning = "请先在设置中完成模型配置"
            !accessibilityReady -> warning = "请先在权限中心开启无障碍服务"
            !isNetworkAvailable(context) -> warning = "当前网络不可用，请连接网络后再试"
            else -> {
                val submitted = instruction.trim()
                TaskController.resetIfFinished()
                TaskExecutionService.start(context, submitted, settings.toTaskConfigJson())
                instruction = ""
                showAllSteps = false
            }
        }
    }

    LaunchedEffect(state.steps.size, state.status, state.pendingQuestion?.id) {
        if (hasConversation && listState.layoutInfo.totalItemsCount > 0) {
            listState.animateScrollToItem(listState.layoutInfo.totalItemsCount - 1)
        }
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Image(painterResource(R.drawable.seetouch_orb), null, Modifier.size(34.dp))
                        Spacer(Modifier.width(10.dp))
                        Column {
                            Text("SeeTouch", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                            Text(
                                when {
                                    active -> "正在执行任务"
                                    state.status == TaskStatus.IDLE -> "随时可以开始"
                                    else -> "上一项任务已结束"
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                },
                actions = {
                    if (hasConversation && !active) {
                        IconButton(onClick = {
                            TaskController.resetIfFinished()
                            instruction = ""
                            warning = null
                        }) { Icon(Icons.Rounded.AddComment, "新建任务") }
                    }
                    IconButton(onClick = onOpenSettings) { Icon(Icons.Rounded.Settings, "设置") }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
            )
        },
        bottomBar = {
            TaskComposer(
                instruction = instruction,
                warning = warning,
                enabled = !active,
                onInstructionChange = { instruction = it; warning = null },
                onSubmit = ::submitInstruction,
            )
        },
    ) { padding ->
        LazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize().padding(padding),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp),
        ) {
            if (!hasConversation) item {
                ConversationWelcome(
                    onUseSuggestion = { instruction = it; warning = null },
                    enabled = !active,
                )
            }
            if (accessibilityState == AccessibilityGrantState.REVOKED) {
                item { AccessibilityRevokedBanner(onRestored = { statusTick++ }) }
            }
            if (!configured || !accessibilityReady || !networkAvailable) {
                item {
                    SetupAlert(configured, accessibilityReady,
                        accessibilityState == AccessibilityGrantState.REVOKED,
                        networkAvailable, onOpenSettings, onOpenPermissions) {
                        context.startActivity(Intent(Settings.ACTION_WIRELESS_SETTINGS))
                    }
                }
            }
            if (hasConversation && state.instruction.isNotBlank()) {
                item { UserMessage(state.instruction) }
                item {
                    TaskStatusCard(
                        state = state,
                        onOpenResult = onOpenResult,
                        showAllSteps = showAllSteps,
                        onToggleSteps = { showAllSteps = !showAllSteps },
                    )
                }
            }
            item { RecoveryNotice(resumeVersion, state.workerActive, onOpenRecovery) }
        }
    }
}

@Composable
private fun TaskComposer(
    instruction: String,
    warning: String?,
    enabled: Boolean,
    onInstructionChange: (String) -> Unit,
    onSubmit: () -> Unit,
) {
    val sendReady = enabled && instruction.isNotBlank() && instruction.length <= 500
    val sendContainerColor by animateColorAsState(
        targetValue = if (sendReady) MaterialTheme.colorScheme.primary
            else MaterialTheme.colorScheme.surfaceContainerHighest,
        animationSpec = tween(180),
        label = "sendButtonColor",
    )
    val sendContentColor by animateColorAsState(
        targetValue = if (sendReady) MaterialTheme.colorScheme.onPrimary
            else MaterialTheme.colorScheme.onSurfaceVariant,
        animationSpec = tween(180),
        label = "sendIconColor",
    )
    Surface(
        color = MaterialTheme.colorScheme.background,
        shadowElevation = 8.dp,
    ) {
        Column(
            Modifier.fillMaxWidth().navigationBarsPadding().imePadding()
                .padding(horizontal = 12.dp, vertical = 10.dp),
        ) {
            AnimatedVisibility(
                visible = warning != null,
                enter = fadeIn(tween(160)) + slideInVertically(tween(160)) { it / 3 },
                exit = fadeOut(tween(120)) + slideOutVertically(tween(120)) { it / 3 },
            ) {
                Text(
                    warning.orEmpty(),
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }
            OutlinedTextField(
                value = instruction,
                onValueChange = onInstructionChange,
                modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp),
                enabled = enabled,
                placeholder = { Text(if (enabled) "描述你想完成的任务…" else "任务执行中…") },
                minLines = 1,
                maxLines = 5,
                shape = RoundedCornerShape(28.dp),
                isError = instruction.length > 500,
                trailingIcon = {
                    IconButton(
                        onClick = onSubmit,
                        enabled = sendReady,
                    ) {
                        Surface(
                            shape = CircleShape,
                            color = sendContainerColor,
                        ) {
                            Icon(
                                Icons.Rounded.ArrowUpward,
                                "发送任务",
                                modifier = Modifier.padding(7.dp).size(20.dp),
                                tint = sendContentColor,
                            )
                        }
                    }
                },
            )
            if (instruction.length > 450) {
                Text(
                    "${instruction.length} / 500",
                    modifier = Modifier.align(Alignment.End).padding(horizontal = 12.dp, vertical = 2.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = if (instruction.length > 500) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun ConversationWelcome(onUseSuggestion: (String) -> Unit, enabled: Boolean) {
    var visible by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { visible = true }
    AnimatedVisibility(
        visible = visible,
        enter = fadeIn(tween(320)) + slideInVertically(tween(320)) { it / 10 },
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().padding(top = 34.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) {
                Image(
                    painterResource(R.drawable.seetouch_orb),
                    "SeeTouch",
                    modifier = Modifier.padding(10.dp).size(58.dp),
                )
            }
            Spacer(Modifier.height(20.dp))
            Text("今天想让手机做什么？", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(6.dp))
            Text(
                "直接说出目标，我会边执行边向你汇报。",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(28.dp))
            listOf(
                "打开设置，把深色模式打开",
                "定一个明天早上 7 点的闹钟",
                "查一下明天上海的天气",
            ).forEach { suggestion ->
                OutlinedButton(
                    onClick = { onUseSuggestion(suggestion) },
                    enabled = enabled,
                    modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp),
                    shape = RoundedCornerShape(18.dp),
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                ) {
                    Text(suggestion, modifier = Modifier.weight(1f), textAlign = TextAlign.Start)
                    Icon(Icons.Rounded.KeyboardArrowRight, null, Modifier.size(20.dp))
                }
                Spacer(Modifier.height(10.dp))
            }
        }
    }
}

@Composable
private fun UserMessage(text: String) {
    var visible by remember(text) { mutableStateOf(false) }
    LaunchedEffect(text) { visible = true }
    AnimatedVisibility(
        visible = visible,
        enter = fadeIn(tween(220)) + slideInVertically(tween(220)) { it / 4 },
    ) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            Surface(
                modifier = Modifier.fillMaxWidth(0.86f),
                shape = RoundedCornerShape(22.dp, 22.dp, 6.dp, 22.dp),
                color = MaterialTheme.colorScheme.primaryContainer,
            ) {
                Text(
                    text,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 13.dp),
                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                    style = MaterialTheme.typography.bodyLarge,
                )
            }
        }
    }
}

@Composable
private fun SetupAlert(
    configured: Boolean,
    accessibilityReady: Boolean,
    accessibilityRevoked: Boolean,
    networkAvailable: Boolean,
    onOpenSettings: () -> Unit,
    onOpenPermissions: () -> Unit,
    onOpenNetwork: () -> Unit,
) {
    AssistantMessage {
        Text("开始前还差一步", fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(4.dp))
        Text(
            when {
                !configured && !accessibilityReady -> "请先配置模型服务并开启无障碍服务。"
                !configured -> "请先完成模型服务配置。"
                accessibilityRevoked -> "无障碍授权被系统清除，请用上方提示一键恢复，或到权限中心重新开启。"
                !accessibilityReady -> "请先开启无障碍服务，我才能替你操作手机。"
                else -> "当前网络不可用，请连接网络后再试。"
            },
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        TextButton(
            onClick = when {
                !configured -> onOpenSettings
                !accessibilityReady -> onOpenPermissions
                else -> onOpenNetwork
            },
            contentPadding = PaddingValues(horizontal = 0.dp),
        ) { Text("去完成设置") }
    }
}

@Composable
private fun AssistantMessage(content: @Composable ColumnScope.() -> Unit) {
    var visible by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { visible = true }
    AnimatedVisibility(
        visible = visible,
        enter = fadeIn(tween(240)) + slideInVertically(tween(240)) { it / 5 },
    ) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
            Image(painterResource(R.drawable.seetouch_orb), null, Modifier.size(34.dp))
            Spacer(Modifier.width(10.dp))
            Surface(
                modifier = Modifier.weight(1f).animateContentSize(tween(220)),
                shape = RoundedCornerShape(6.dp, 22.dp, 22.dp, 22.dp),
                color = MaterialTheme.colorScheme.surfaceContainer,
            ) {
                Column(Modifier.fillMaxWidth().padding(16.dp), content = content)
            }
        }
    }
}

@Composable
private fun TaskStatusCard(
    state: TaskUiState,
    onOpenResult: (TaskResult) -> Unit,
    showAllSteps: Boolean,
    onToggleSteps: () -> Unit,
) {
    val display = TaskProgressDisplay.from(state)
    val active = state.workerActive
    val color = when (state.status) {
        TaskStatus.ERROR, TaskStatus.ABORTED -> MaterialTheme.colorScheme.error
        TaskStatus.COMPLETED -> Color(0xFF2E7D5B)
        else -> MaterialTheme.colorScheme.primary
    }
    AssistantMessage {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Crossfade(
                    targetState = display.title,
                    animationSpec = tween(180),
                    label = "taskStatusTitle",
                ) { title -> Text(title, fontWeight = FontWeight.SemiBold) }
                Text(
                    statusText(state),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            StatusPill(if (active) "进行中" else "已结束", color)
        }
        if (active) {
            Spacer(Modifier.height(12.dp))
            LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            Text(
                display.stepCount,
                modifier = Modifier.padding(top = 6.dp),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (state.workerActive || state.status != TaskStatus.IDLE) {
            Spacer(Modifier.height(12.dp))
            TaskInteractionControls(state)
        }
        if (state.steps.isNotEmpty()) {
            Spacer(Modifier.height(12.dp))
            HorizontalDivider()
            Spacer(Modifier.height(8.dp))
            val visibleSteps = if (showAllSteps) state.steps else state.steps.takeLast(1)
            visibleSteps.forEach { StepCard(it) }
            if (state.steps.size > 1) {
                TextButton(onClick = onToggleSteps, contentPadding = PaddingValues(horizontal = 0.dp)) {
                    Icon(if (showAllSteps) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore, null)
                    Spacer(Modifier.width(4.dp))
                    Text(if (showAllSteps) "收起执行记录" else "查看全部 ${state.steps.size} 步")
                }
            }
        }
        state.result?.let {
            Spacer(Modifier.height(8.dp))
            Button(onClick = { onOpenResult(it) }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                Text("查看任务结果")
            }
        }
    }
}

private fun statusText(state: TaskUiState): String = when (state.status) {
    TaskStatus.IDLE -> "可以开始新的任务"
    TaskStatus.RUNNING -> state.instruction.ifBlank { TaskProgressDisplay.from(state).detail }
    TaskStatus.PAUSED, TaskStatus.WAITING_USER, TaskStatus.TAKEOVER -> TaskProgressDisplay.from(state).detail
    TaskStatus.STOPPED -> state.resultSummary ?: "任务已终止"
    TaskStatus.COMPLETED -> state.resultSummary ?: "任务已完成"
    TaskStatus.ABORTED -> state.resultSummary ?: "任务已中止"
    TaskStatus.ERROR -> state.errorDetail?.take(160) ?: "执行出现错误"
    TaskStatus.INTERRUPTED -> "恢复点已保留，请从中断任务恢复入口继续"
}

@Composable
private fun StatusPill(text: String, color: Color) {
    Surface(shape = CircleShape, color = color.copy(alpha = 0.12f)) {
        Text(text, Modifier.padding(horizontal = 10.dp, vertical = 5.dp), style = MaterialTheme.typography.labelMedium, color = color)
    }
}

@Composable
private fun StepCard(step: StepInfo) {
    Column(Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) {
                Text(
                    step.step.toString(),
                    Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                )
            }
            Spacer(Modifier.width(8.dp))
            Text(
                step.action + if (step.success == false) "（失败）" else "",
                modifier = Modifier.weight(1f),
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.SemiBold,
            )
            Text("${step.reasoningTime}s", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.outline)
        }
        if (step.actionSummary.isNotBlank()) Text(
            step.actionSummary,
            Modifier.padding(start = 36.dp, top = 4.dp),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SettingsScreen(
    settings: AppSettings,
    onOpenMemory: () -> Unit,
    onOpenHistory: () -> Unit,
    onOpenRecovery: () -> Unit,
    onOpenPermissions: () -> Unit,
    onOpenHelp: () -> Unit,
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    var reasoner by rememberSaveable { mutableStateOf(settings.reasoner) }
    var apiKey by rememberSaveable { mutableStateOf(settings.apiKey) }
    var baseUrl by rememberSaveable { mutableStateOf(settings.baseUrl) }
    var modelId by rememberSaveable { mutableStateOf(settings.modelId) }
    var reasoningEffort by rememberSaveable { mutableStateOf(settings.reasoningEffort) }
    var thinkingMode by rememberSaveable { mutableStateOf(settings.thinkingMode) }
    var maxSteps by rememberSaveable { mutableStateOf(settings.maxSteps.toString()) }
    var taskTimeoutMinutes by rememberSaveable { mutableStateOf(settings.taskTimeoutMinutes.toString()) }
    var apiMode by rememberSaveable { mutableStateOf(settings.apiMode) }
    var timeoutSeconds by rememberSaveable { mutableStateOf(settings.timeoutSeconds.toString()) }
    var showKey by rememberSaveable(reasoner) { mutableStateOf(false) }
    var showAdvanced by rememberSaveable { mutableStateOf(false) }
    var showModelSettings by rememberSaveable { mutableStateOf(!settings.hostedMode) }
    var showLogoutDialog by rememberSaveable { mutableStateOf(false) }
    var accountRefresh by remember { mutableIntStateOf(0) }
    var saveError by remember { mutableStateOf<String?>(null) }
    var saved by remember { mutableStateOf(false) }
    var confirmationTimeout by rememberSaveable { mutableStateOf(settings.confirmationTimeout.toString()) }
    var speakResults by rememberSaveable { mutableStateOf(settings.speakResults) }
    var floatingEntry by rememberSaveable { mutableStateOf(settings.floatingEntryEnabled) }
    val hosted = remember(accountRefresh) { settings.hostedMode }
    var usageRefreshing by remember { mutableStateOf(false) }
    var usageError by remember { mutableStateOf<String?>(null) }
    val usageScope = rememberCoroutineScope()
    fun refreshHostUsage(showError: Boolean) {
        if (usageRefreshing || settings.hostToken.isBlank()) return
        usageRefreshing = true
        usageError = null
        usageScope.launch {
            val usage = withContext(Dispatchers.IO) {
                runCatching { HostAccount.fetchUsage(settings.hostToken) }.getOrNull()
            }
            if (usage != null) {
                if (usage.plan.isNotBlank()) settings.hostPlan = usage.plan
                if (usage.remainingTokens >= 0) settings.hostRemainingTokens = usage.remainingTokens
                accountRefresh++
            } else if (showError) {
                usageError = "额度刷新失败，请检查网络后重试"
            }
            usageRefreshing = false
        }
    }
    // 登录后进入设置页时异步补拉一次额度；登录页的 10s 超时没拿到也不会卡住界面。
    LaunchedEffect(hosted) { if (hosted) refreshHostUsage(showError = false) }
    val hostLogin = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            reasoner = settings.reasoner
            apiKey = settings.apiKey
            baseUrl = settings.baseUrl
            modelId = settings.modelId
            showModelSettings = false
            saveError = null
            accountRefresh++
        } else {
            saveError = result.data?.getStringExtra("error")
        }
    }

    Scaffold(topBar = { AppTopBar("设置", onBack) }) { padding ->
        Box(Modifier.fillMaxSize().padding(padding), contentAlignment = Alignment.TopCenter) {
            Column(
                Modifier.fillMaxSize().widthIn(max = 720.dp).padding(horizontal = 16.dp)
                    .verticalScroll(rememberScrollState()).imePadding().navigationBarsPadding(),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
            Spacer(Modifier.height(2.dp))
            AccountSettingsCard(
                settings = settings,
                hosted = hosted,
                usageRefreshing = usageRefreshing,
                usageError = usageError,
                onRefreshUsage = { refreshHostUsage(showError = true) },
                onLogin = { hostLogin.launch(Intent(context, HostLoginActivity::class.java)) },
                onLogout = { showLogoutDialog = true },
            )
            TextButton(onClick = { showModelSettings = !showModelSettings }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                Text(if (showModelSettings) "收起模型配置" else "查看或切换模型配置")
            }
            if (showModelSettings) SectionCard(
                title = "模型服务",
                subtitle = "使用自己的模型地址、密钥和支持图片输入的模型",
                icon = Icons.Rounded.Settings,
            ) {
                Row {
                    listOf("openai" to "OpenAI 兼容", "doubao" to "豆包").forEach { (value, label) ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            RadioButton(selected = reasoner == value, onClick = {
                                reasoner = value
                                apiKey = settings.apiKeyFor(value)
                                baseUrl = settings.baseUrlFor(value)
                                modelId = settings.modelIdFor(value)
                                saved = false; saveError = null
                            })
                            Text(label)
                        }
                    }
                }
                OutlinedTextField(
                    value = apiKey, onValueChange = { apiKey = it; saved = false; saveError = null },
                    label = { Text("API Key") }, modifier = Modifier.fillMaxWidth(), singleLine = true,
                    visualTransformation = if (showKey) VisualTransformation.None else PasswordVisualTransformation(),
                    trailingIcon = { TextButton(onClick = { showKey = !showKey }) { Text(if (showKey) "隐藏" else "显示") } },
                )
                Spacer(Modifier.height(10.dp))
                OutlinedTextField(value = baseUrl, onValueChange = { baseUrl = it; saved = false }, label = { Text("API Base URL") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                Spacer(Modifier.height(10.dp))
                if (reasoner == "openai") {
                    Text("接口协议", style = MaterialTheme.typography.labelLarge)
                    Row {
                        listOf("chat_completions" to "Chat", "responses" to "Responses").forEach { (value, label) ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                RadioButton(selected = apiMode == value, onClick = { apiMode = value; saved = false })
                                Text(label)
                            }
                        }
                    }
                }
                OutlinedTextField(value = modelId, onValueChange = { modelId = it; saved = false }, label = { Text(if (reasoner == "doubao") "模型 ID（可留空）" else "模型 ID") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                Spacer(Modifier.height(10.dp))
                ConnectionTestButton(
                    AppSettings.connectionConfigJson(reasoner, apiKey, baseUrl, modelId, apiMode, timeoutSeconds.toIntOrNull() ?: 0, thinkingMode, reasoningEffort),
                    AppSettings.validateConnection(reasoner, apiKey, baseUrl, modelId, apiMode, timeoutSeconds.toIntOrNull() ?: 0),
                )
            }
            SectionCard("任务入口与结果", icon = Icons.Rounded.PlayArrow) {
                SwitchRow("显示悬浮球入口", "从任意应用发起任务", floatingEntry) {
                    floatingEntry = it; settings.floatingEntryEnabled = it
                    SeeTouchAccessibilityService.instance?.refreshFloatingEntry()
                }
                HorizontalDivider()
                SwitchRow("任务结束后语音播报", "使用系统语音朗读结果", speakResults) {
                    speakResults = it; settings.speakResults = it
                    if (!it) com.seetouch.app.task.ResultSpeaker.stop()
                }
                HorizontalDivider()
                NavigationRow("权限中心", "检查无障碍与通知状态", Icons.Rounded.CheckCircle, onOpenPermissions)
                NavigationRow("任务历史与截图", "查看记录并设置截图保留天数", Icons.Rounded.History, onOpenHistory)
                NavigationRow("恢复未完成任务", "查看意外中断后保留的任务", Icons.Rounded.Warning, onOpenRecovery)
                NavigationRow("记忆与经验", "管理偏好和操作经验", Icons.Rounded.Tune, onOpenMemory)
                NavigationRow("帮助与关于", "使用说明和问题排查", Icons.Rounded.HelpOutline, onOpenHelp)
            }
            SectionCard("安全设置", "敏感操作默认等待你的确认", Icons.Rounded.Lock) {
                OutlinedTextField(
                    value = confirmationTimeout,
                    onValueChange = { confirmationTimeout = it.filter(Char::isDigit); saved = false },
                    label = { Text("敏感操作确认超时（秒）") }, supportingText = { Text("30–300 秒，超时自动拒绝") },
                    modifier = Modifier.fillMaxWidth(), singleLine = true,
                )
            }
            TextButton(onClick = { showAdvanced = !showAdvanced }, modifier = Modifier.fillMaxWidth()) {
                Text(if (showAdvanced) "收起高级设置" else "展开高级设置")
            }
            if (showAdvanced) {
                SectionCard("高级设置", "任务限制和模型响应参数", Icons.Rounded.Tune) {
                    OutlinedTextField(
                        value = maxSteps,
                        onValueChange = { maxSteps = it.filter(Char::isDigit); saved = false },
                        label = { Text("最大步数") }, supportingText = { Text("10–60 步，默认 30 步") },
                        modifier = Modifier.fillMaxWidth(), singleLine = true,
                    )
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(
                        value = taskTimeoutMinutes,
                        onValueChange = { taskTimeoutMinutes = it.filter(Char::isDigit); saved = false },
                        label = { Text("单任务超时（分钟）") }, supportingText = { Text("3–30 分钟，默认 10 分钟") },
                        modifier = Modifier.fillMaxWidth(), singleLine = true,
                    )
                    Spacer(Modifier.height(10.dp))
                    if (reasoner == "doubao") {
                        Text("豆包深度思考")
                        listOf("enabled" to "开启", "disabled" to "关闭", "auto" to "自动").forEach { (value, label) ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                RadioButton(selected = thinkingMode == value, onClick = { thinkingMode = value; saved = false })
                                Text(label)
                            }
                        }
                    } else {
                        OutlinedTextField(value = timeoutSeconds, onValueChange = { timeoutSeconds = it.filter(Char::isDigit); saved = false }, label = { Text("请求超时（秒）") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                        Spacer(Modifier.height(10.dp))
                        OutlinedTextField(value = reasoningEffort, onValueChange = { reasoningEffort = it.trim(); saved = false }, label = { Text("思考强度") }, supportingText = { Text("可留空，或填写 none / low / medium / high / xhigh") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                    }
                }
            }
            Button(
                onClick = {
                    val timeout = if (reasoner == "openai") timeoutSeconds.toIntOrNull() else settings.timeoutSeconds
                    val steps = maxSteps.toIntOrNull()
                    val taskTimeout = taskTimeoutMinutes.toIntOrNull()
                    saveError = AppSettings.validateConnection(reasoner, apiKey, baseUrl, modelId, apiMode, timeout ?: 0)
                        ?: if (steps == null || steps !in 10..60) "最大步数应为 10–60"
                        else if (taskTimeout == null || taskTimeout !in 3..30) "单任务超时应为 3–30 分钟"
                        else if (confirmationTimeout.toIntOrNull()?.let { it !in 30..300 } != false) "确认超时应为 30–300 秒"
                        else if (reasoner == "openai" && reasoningEffort !in setOf("", "none", "minimal", "low", "medium", "high", "xhigh")) "思考强度填写不正确"
                        else null
                    if (saveError == null && timeout != null && steps != null && taskTimeout != null) {
                        settings.saveConnection(reasoner, apiKey, baseUrl, modelId, apiMode, timeout, thinkingMode, reasoningEffort, steps)
                        settings.taskTimeoutMinutes = taskTimeout
                        settings.confirmationTimeout = confirmationTimeout.toInt()
                        saved = true
                    }
                },
                modifier = Modifier.fillMaxWidth().height(52.dp),
            ) { Text("保存全部设置") }
            saveError?.let {
                Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp), color = MaterialTheme.colorScheme.errorContainer) {
                    Text(it, Modifier.padding(12.dp), color = MaterialTheme.colorScheme.onErrorContainer)
                }
            }
            if (saved) {
                Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp), color = MaterialTheme.colorScheme.primaryContainer) {
                    Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.CheckCircle, null, tint = MaterialTheme.colorScheme.primary)
                        Spacer(Modifier.width(8.dp))
                        Text("设置已保存并立即生效", color = MaterialTheme.colorScheme.onPrimaryContainer, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
            Spacer(Modifier.height(28.dp))
            }
        }
    }
    if (showLogoutDialog) {
        AlertDialog(
            onDismissRequest = { showLogoutDialog = false },
            title = { Text("退出托管账号？") },
            text = { Text("退出后会清除本机保存的托管登录信息。你可以重新登录，或改用自己的模型服务。") },
            confirmButton = {
                TextButton(onClick = {
                    settings.clearHostSession()
                    reasoner = settings.reasoner
                    apiKey = settings.apiKey
                    baseUrl = settings.baseUrl
                    modelId = settings.modelId
                    showModelSettings = true
                    showLogoutDialog = false
                    accountRefresh++
                }) { Text("退出登录", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { showLogoutDialog = false }) { Text("取消") } },
        )
    }
}

@Composable
private fun AccountSettingsCard(
    settings: AppSettings,
    hosted: Boolean,
    usageRefreshing: Boolean,
    usageError: String?,
    onRefreshUsage: () -> Unit,
    onLogin: () -> Unit,
    onLogout: () -> Unit,
) {
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(24.dp),
        colors = CardDefaults.elevatedCardColors(
            containerColor = if (hosted) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainer,
        ),
        elevation = CardDefaults.elevatedCardElevation(defaultElevation = 1.dp),
    ) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Surface(
                    shape = CircleShape,
                    color = if (hosted) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceContainerHigh,
                ) {
                    Icon(
                        Icons.Rounded.AccountCircle,
                        null,
                        Modifier.padding(11.dp).size(26.dp),
                        tint = if (hosted) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(if (hosted) "Gradence 账号" else "登录后直接使用", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    Text(
                        if (hosted) settings.hostEmail.ifBlank { "已登录" } else "自动配置模型，不用填写 API Key",
                        style = MaterialTheme.typography.bodySmall,
                        color = if (hosted) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (hosted) {
                    Surface(shape = RoundedCornerShape(50), color = MaterialTheme.colorScheme.primary) {
                        Text("已连接", Modifier.padding(horizontal = 10.dp, vertical = 5.dp), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onPrimary)
                    }
                }
            }
            if (hosted) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AccountMetric("套餐", settings.hostPlan.ifBlank { "lite" }, Modifier.weight(1f))
                    AccountMetric(
                        "剩余额度",
                        if (settings.hostRemainingTokens >= 0) "%,d".format(settings.hostRemainingTokens) else "获取中",
                        Modifier.weight(1f),
                    )
                }
                OutlinedButton(
                    onClick = onRefreshUsage,
                    enabled = !usageRefreshing,
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                ) { Text(if (usageRefreshing) "正在刷新额度…" else "刷新额度") }
                usageError?.let {
                    Text(
                        it,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedButton(onClick = onLogin, modifier = Modifier.weight(1f).height(48.dp)) { Text("重新登录") }
                    TextButton(onClick = onLogout, modifier = Modifier.weight(1f).height(48.dp)) { Text("退出登录") }
                }
            } else {
                Button(onClick = onLogin, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text("登录 Gradence") }
            }
        }
    }
}

@Composable
private fun AccountMetric(label: String, value: String, modifier: Modifier = Modifier) {
    Surface(modifier, shape = RoundedCornerShape(16.dp), color = MaterialTheme.colorScheme.surface.copy(alpha = 0.72f)) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
            Text(label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(value, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun PermissionCenter(settings: AppSettings, resumeVersion: Int, onBack: () -> Unit) {
    val context = LocalContext.current
    var refresh by remember { mutableIntStateOf(resumeVersion) }
    var statusTick by remember { mutableIntStateOf(0) }
    // 服务绑定有延迟：每秒重读一次系统授权，避免“已经开了但页面还显示未开启”。
    LaunchedEffect(resumeVersion) {
        while (true) {
            kotlinx.coroutines.delay(1000)
            statusTick++
        }
    }
    val notificationLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { refresh++ }
    val accessibilityState = remember(resumeVersion, refresh, statusTick) {
        AccessibilityStatus.state(context)
    }
    val accessibilityReady = accessibilityState == AccessibilityGrantState.GRANTED
    val notificationReady = remember(resumeVersion, refresh) { hasNotificationPermission(context) }
    val networkAvailable = remember(resumeVersion, refresh) { isNetworkAvailable(context) }
    Scaffold(topBar = { AppTopBar("权限中心", onBack) }) { padding ->
        Column(Modifier.fillMaxSize().padding(padding).padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text("必要配置", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            PermissionRow("无障碍服务", "截图、识别界面并执行操作", accessibilityReady) { openAccessibilitySettings(context) }
            if (!accessibilityReady) AccessibilitySetupCard(
                revoked = accessibilityState == AccessibilityGrantState.REVOKED,
            ) { refresh++ }
            PermissionRow("通知权限", "后台显示任务进度和结果", notificationReady) {
                if (Build.VERSION.SDK_INT >= 33) notificationLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
            if (!notificationReady) NotificationDeniedHint()
            PermissionRow("网络连接", "调用模型服务并执行联网任务", networkAvailable) {
                context.startActivity(Intent(Settings.ACTION_WIRELESS_SETTINGS))
            }
            PhoneMonitoringPermission(refresh + resumeVersion) { notificationLauncher.launch(Manifest.permission.READ_PHONE_STATE) }
            PermissionRow("悬浮球入口", "在其他应用上方显示任务入口", settings.floatingEntryEnabled) {
                settings.floatingEntryEnabled = !settings.floatingEntryEnabled
                SeeTouchAccessibilityService.instance?.refreshFloatingEntry(); refresh++
            }
            ElevatedCard(shape = RoundedCornerShape(18.dp), colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer)) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.Top) {
                    Icon(Icons.Rounded.Info, null, tint = MaterialTheme.colorScheme.primary)
                    Spacer(Modifier.width(10.dp))
                    Text("悬浮球使用无障碍浮层，不需要额外申请“显示在其他应用上层”权限。", style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}

@Composable
private fun PermissionRow(title: String, description: String, ready: Boolean, onClick: () -> Unit) {
    ElevatedCard(shape = RoundedCornerShape(18.dp), modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            val color = if (ready) Color(0xFF2E7D5B) else MaterialTheme.colorScheme.error
            Surface(shape = CircleShape, color = color.copy(alpha = 0.12f)) {
                Icon(if (ready) Icons.Rounded.CheckCircle else Icons.Rounded.Warning, null, Modifier.padding(9.dp).size(22.dp), tint = color)
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(title, fontWeight = FontWeight.SemiBold)
                Text(description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            TextButton(onClick = onClick) { Text(if (ready) "已开启" else "去开启") }
        }
    }
}

@Composable
private fun HelpScreen(onBack: () -> Unit) {
    val context = LocalContext.current
    Scaffold(topBar = { AppTopBar("帮助与关于", onBack) }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            item {
                Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                    Image(painterResource(R.drawable.seetouch_orb), null, Modifier.size(96.dp))
                    Text("SeeTouch", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Text("Android ${BuildConfig.VERSION_NAME}", color = MaterialTheme.colorScheme.outline)
                }
            }
            item { HelpCard("如何开始任务？", "在首页输入目标并点击“开始任务”，或者点击悬浮球从当前应用直接发起。") }
            item {
                HelpCard(
                    "示例指令",
                    "1. 打开蓝牙\n" +
                        "2. 定一个明天早上 7 点的闹钟\n" +
                        "3. 在日历里添加明天下午三点的小组会议\n" +
                        "4. 用高德地图搜索同济大学嘉定校区\n" +
                        "5. 在美团搜索附近的奶茶店\n" +
                        "6. 在京东搜索机械键盘\n" +
                        "7. 在小红书搜索上海咖啡店\n" +
                        "8. 在哔哩哔哩搜索采莲曲\n" +
                        "9. 查看今天上海的天气\n" +
                        "10. 查一下明天上海的天气，发到微信文件传输助手",
                )
            }
            item { HelpCard("为什么不能开始？", "请在权限中心检查无障碍服务，并在设置中确认模型地址、密钥和模型 ID。") }
            item { HelpCard("任务执行中如何停止？", "首页、悬浮进度窗和通知栏都提供暂停、继续和终止入口。") }
            item { HelpCard("哪些操作需要确认？", "发送消息、删除内容等敏感操作会暂停，并展示目标与可能后果。") }
            item { HelpCard("开源协议", "SeeTouch 采用 Apache License 2.0；第三方依赖和模型服务遵循各自的许可证与服务条款。") }
            item { HelpCard("贡献者", "同济大学软件工程课程第 6 组；完整贡献记录以代码仓库提交历史为准。") }
            item {
                OutlinedButton(
                    onClick = { openExternalPage(context, "https://github.com/seetouch-agent/SeeTouch") },
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                ) { Text("查看上游仓库") }
            }
            item {
                OutlinedButton(
                    onClick = { openExternalPage(context, "https://github.com/seetouch-agent/SeeTouch/issues") },
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                ) { Text("反馈问题") }
            }
        }
    }
}

@Composable
private fun HelpCard(title: String, text: String) {
    ElevatedCard(shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) {
            Text(title, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(5.dp))
            Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AppTopBar(title: String, onBack: () -> Unit) {
    TopAppBar(
        title = { Text(title, fontWeight = FontWeight.SemiBold) },
        navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.Rounded.ArrowBack, "返回") } },
        colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
    )
}

@Composable
private fun SectionCard(
    title: String,
    subtitle: String? = null,
    icon: ImageVector? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(22.dp),
        colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
        elevation = CardDefaults.elevatedCardElevation(1.dp),
    ) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                icon?.let {
                    Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) {
                        Icon(it, null, Modifier.padding(9.dp).size(20.dp), tint = MaterialTheme.colorScheme.primary)
                    }
                    Spacer(Modifier.width(10.dp))
                }
                Column(Modifier.weight(1f)) {
                    Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    subtitle?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                }
            }
            Spacer(Modifier.height(12.dp))
            content()
        }
    }
}

@Composable
private fun SwitchRow(title: String, description: String, checked: Boolean, onCheckedChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.Medium)
            Text(description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}

@Composable
private fun NavigationRow(title: String, description: String, icon: ImageVector, onClick: () -> Unit) {
    TextButton(onClick = onClick, modifier = Modifier.fillMaxWidth()) {
        Icon(icon, null)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f), horizontalAlignment = Alignment.Start) {
            Text(title, color = MaterialTheme.colorScheme.onSurface)
            Text(description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Icon(Icons.Rounded.KeyboardArrowRight, null, tint = MaterialTheme.colorScheme.outline)
    }
}

private fun hasNotificationPermission(context: android.content.Context): Boolean =
    Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(
        context,
        Manifest.permission.POST_NOTIFICATIONS,
    ) == PackageManager.PERMISSION_GRANTED

private fun isNetworkAvailable(context: android.content.Context): Boolean {
    val manager = context.getSystemService(ConnectivityManager::class.java) ?: return false
    val capabilities = manager.getNetworkCapabilities(manager.activeNetwork) ?: return false
    return capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
        capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
}

internal fun taskInputError(instruction: String): String? = when {
    instruction.isBlank() -> "请输入任务指令"
    instruction.length > 500 -> "任务指令不能超过 500 字"
    else -> null
}

private fun openExternalPage(context: android.content.Context, url: String) {
    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
}

@Composable
private fun PhoneMonitoringPermission(refresh: Int, request: () -> Unit) {
    val context = LocalContext.current
    val supported = context.packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY)
    val allowed = remember(refresh) { SystemInterruptionMonitor.phoneMonitoringAvailable(context) }
    PermissionRow("来电安全暂停", if (supported) "仅检测通话状态，不读取号码或通话记录" else "此设备没有电话功能，来电监测不适用", allowed || !supported) {
        if (supported) request()
    }
    Text(SystemInterruptionMonitor.phoneMonitorStatus, style = MaterialTheme.typography.bodySmall)
}


private fun hostSummary(settings: AppSettings): String {
    val remaining = settings.hostRemainingTokens
    val quota = if (remaining >= 0) "%,d".format(remaining) else "获取中"
    val plan = settings.hostPlan.ifBlank { "lite" }
    return "已登录 ${settings.hostEmail}｜${plan} 套餐｜剩余 $quota token"
}
