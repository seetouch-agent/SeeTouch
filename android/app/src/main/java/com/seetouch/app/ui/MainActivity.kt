package com.seetouch.app.ui

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ArrowBack
import androidx.compose.material.icons.rounded.CheckCircle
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
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.seetouch.app.R
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.settings.AppSettings
import com.seetouch.app.task.StepInfo
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskExecutionService
import com.seetouch.app.task.TaskProgressDisplay
import com.seetouch.app.task.TaskResult
import com.seetouch.app.task.TaskResultStore
import com.seetouch.app.task.TaskStatus
import com.seetouch.app.task.TaskUiState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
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
        super.onCreate(savedInstanceState)
        val settings = AppSettings(this)
        requestedResultId = intent.getStringExtra(EXTRA_RESULT_ID)
        setContent {
            SeeTouchTheme {
                SeeTouchApp(settings, requestedResultId, resumeVersion) { requestedResultId = null }
            }
        }
    }

    companion object {
        const val EXTRA_RESULT_ID = "result_task_id"
        private var visibleActivity: WeakReference<MainActivity>? = null
        fun hideIfVisible() { visibleActivity?.get()?.moveTaskToBack(true) }
    }
}

private enum class AppPage { HOME, SETTINGS, PERMISSIONS, HELP, MEMORY, HISTORY }

@Composable
private fun SeeTouchApp(
    settings: AppSettings,
    requestedId: String?,
    resumeVersion: Int,
    onHandled: () -> Unit,
) {
    var page by remember { mutableStateOf(AppPage.HOME) }
    var onboardingStep by remember { mutableIntStateOf(if (settings.onboardingComplete) -1 else 0) }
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
        result != null -> Column(Modifier.fillMaxSize()) {
            if (state.workerActive || state.status != TaskStatus.IDLE) TaskInteractionControls(state)
            ResultDetails(result!!) { result = null }
        }
        page == AppPage.HISTORY -> Column(Modifier.fillMaxSize().safeDrawingPadding()) {
            TaskInteractionControls(state)
            HistoryScreen(onBack = { page = AppPage.HOME }, modifier = Modifier.weight(1f))
        }
        page == AppPage.MEMORY -> Column(Modifier.fillMaxSize()) {
            TaskInteractionControls(state)
            AgentMemoryScreen { page = AppPage.SETTINGS }
        }
        page == AppPage.SETTINGS -> SettingsScreen(
            settings, { page = AppPage.MEMORY }, { page = AppPage.PERMISSIONS },
            { page = AppPage.HELP }, { page = AppPage.HOME },
        )
        page == AppPage.PERMISSIONS -> PermissionCenter(settings, resumeVersion) { page = AppPage.SETTINGS }
        page == AppPage.HELP -> HelpScreen { page = AppPage.SETTINGS }
        else -> TaskScreen(
            settings, resumeVersion, { page = AppPage.SETTINGS }, { result = it },
            { page = AppPage.HISTORY }, { page = AppPage.PERMISSIONS },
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
            settings.privacyAccepted = true; onStepChange(2)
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
            Brush.verticalGradient(listOf(MaterialTheme.colorScheme.primaryContainer, MaterialTheme.colorScheme.background)),
        ).safeDrawingPadding().padding(28.dp),
    ) {
        Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
            Spacer(Modifier.weight(0.7f))
            Image(painterResource(R.drawable.seetouch_orb), "SeeTouch", Modifier.size(184.dp))
            Text("SeeTouch", style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(12.dp))
            Text("说出目标，让手机替你完成操作", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.weight(1f))
            Button(onClick = onNext, modifier = Modifier.fillMaxWidth().height(54.dp)) { Text("开始设置") }
            Spacer(Modifier.height(12.dp))
            Text("约 2 分钟完成必要配置", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.outline)
        }
    }
}

@Composable
private fun PrivacyStep(accepted: Boolean, onAccepted: () -> Unit, onBack: () -> Unit) {
    OnboardingScaffold("隐私说明", 2, onBack) {
        Text("SeeTouch 如何处理数据", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(18.dp))
        PrivacyItem(Icons.Rounded.Info, "屏幕内容", "任务执行时会截取当前屏幕，并发送给你选择的模型服务。")
        PrivacyItem(Icons.Rounded.Lock, "本地记录", "任务步骤、结果和截图保存在本机，可在任务历史中查看。")
        PrivacyItem(Icons.Rounded.Warning, "敏感操作", "发送、删除等敏感操作会暂停并等待你确认。")
        Spacer(Modifier.weight(1f))
        Button(onClick = onAccepted, modifier = Modifier.fillMaxWidth().height(54.dp)) {
            Text(if (accepted) "已同意并继续" else "同意并继续")
        }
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
    OnboardingScaffold("模型配置", 3, onBack, scrollable = true) {
        Text("连接模型服务", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text("需要支持图片输入的模型。配置只保存在本机。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(16.dp))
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
        OutlinedTextField(value = baseUrl, onValueChange = { baseUrl = it; error = null }, label = { Text("API Base URL") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(value = modelId, onValueChange = { modelId = it; error = null }, label = { Text(if (provider == "doubao") "模型 ID（可留空）" else "模型 ID") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
        error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp)) }
        Spacer(Modifier.height(18.dp))
        Button(
            onClick = {
                error = AppSettings.validateConnection(provider, apiKey, baseUrl, modelId, settings.apiMode, settings.timeoutSeconds)
                if (error == null) {
                    settings.saveConnection(provider, apiKey, baseUrl, modelId, settings.apiMode, settings.timeoutSeconds, settings.thinkingMode, settings.reasoningEffort, settings.maxSteps)
                    onNext()
                }
            },
            modifier = Modifier.fillMaxWidth().height(54.dp),
        ) { Text("保存并继续") }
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
    val notificationLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { refresh++ }
    val accessibilityReady = remember(resumeVersion, refresh) { SeeTouchAccessibilityService.instance != null }
    val notificationReady = remember(resumeVersion, refresh) { hasNotificationPermission(context) }
    OnboardingScaffold("必要权限", 4, onBack) {
        Text("完成系统配置", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text("无障碍服务用于截图和执行操作；通知用于显示任务状态。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(18.dp))
        PermissionRow("无障碍服务", "执行点击、输入和滑动", accessibilityReady) { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        PermissionRow("通知权限", "任务在后台时显示进度", notificationReady) {
            if (Build.VERSION.SDK_INT >= 33) notificationLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        PermissionRow("悬浮球入口", "从任意应用快速发起任务", settings.floatingEntryEnabled) {
            settings.floatingEntryEnabled = true
            SeeTouchAccessibilityService.instance?.refreshFloatingEntry()
            refresh++
        }
        Spacer(Modifier.weight(1f))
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
    Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 24.dp)) {
        Row(Modifier.fillMaxWidth().height(64.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) { Icon(Icons.Rounded.ArrowBack, "返回") }
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.weight(1f))
            Text("$step / 5", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
        }
        val bodyModifier = if (scrollable) Modifier.fillMaxSize().verticalScroll(rememberScrollState()) else Modifier.fillMaxSize()
        Column(bodyModifier.padding(bottom = 24.dp), content = content)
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
) {
    val context = LocalContext.current
    val state by TaskController.state.collectAsState()
    val scope = rememberCoroutineScope()
    var instruction by remember { mutableStateOf("") }
    var warning by remember { mutableStateOf<String?>(null) }
    var demoState by remember { mutableStateOf<TaskUiState?>(null) }
    val accessibilityReady = remember(resumeVersion) { SeeTouchAccessibilityService.instance != null }
    val configured = settings.connectionError() == null
    val displayState = demoState ?: state

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Image(painterResource(R.drawable.seetouch_orb), null, Modifier.size(38.dp))
                        Spacer(Modifier.width(8.dp))
                        Column {
                            Text("SeeTouch", fontWeight = FontWeight.Bold)
                            Text("智能手机助手", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.outline)
                        }
                    }
                },
                actions = {
                    IconButton(onClick = onOpenHistory) { Icon(Icons.Rounded.History, "任务历史") }
                    IconButton(onClick = onOpenSettings) { Icon(Icons.Rounded.Settings, "设置") }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
            )
        },
    ) { padding ->
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding),
            contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            item {
                Column {
                    Text("今天想让手机做什么？", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Text("用一句话描述目标，SeeTouch 会逐步完成。", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            item {
                ElevatedCard(
                    shape = RoundedCornerShape(24.dp),
                    colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
                    elevation = CardDefaults.elevatedCardElevation(defaultElevation = 2.dp),
                ) {
                    Column(Modifier.padding(16.dp)) {
                        OutlinedTextField(
                            value = instruction, onValueChange = { instruction = it; warning = null },
                            placeholder = { Text("例如：打开设置，把深色模式打开") },
                            modifier = Modifier.fillMaxWidth(), enabled = !displayState.workerActive,
                            minLines = 3, maxLines = 6, shape = RoundedCornerShape(18.dp),
                        )
                        TextButton(
                            onClick = { instruction = "打开设置，把深色模式打开"; warning = null },
                            enabled = !displayState.workerActive,
                            contentPadding = PaddingValues(horizontal = 4.dp),
                        ) { Text("试试：打开设置，把深色模式打开") }
                        warning?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp)) }
                        Spacer(Modifier.height(4.dp))
                        Button(
                            onClick = {
                                warning = null
                                when {
                                    instruction.isBlank() -> warning = "请输入任务指令"
                                    !configured || !accessibilityReady -> scope.launch {
                                        demoState = runFrontendDemo(instruction.trim()) { demoState = it }
                                    }
                                    else -> {
                                        demoState = null
                                        TaskController.resetIfFinished()
                                        TaskExecutionService.start(context, instruction.trim(), settings.toTaskConfigJson())
                                    }
                                }
                            },
                            enabled = !displayState.workerActive,
                            modifier = Modifier.fillMaxWidth().height(52.dp),
                        ) {
                            Icon(Icons.Rounded.PlayArrow, null)
                            Spacer(Modifier.width(6.dp))
                            Text(if (displayState.workerActive) "任务执行中" else "开始任务")
                        }
                    }
                }
            }
            if ((!configured || !accessibilityReady) && demoState == null) {
                item { SetupAlert(configured, accessibilityReady, onOpenSettings, onOpenPermissions) }
            }
            item { TaskStatusCard(displayState, onOpenResult) }
            if (demoState == null && (state.workerActive || state.status != TaskStatus.IDLE)) item { TaskInteractionControls(state) }
            if (displayState.steps.isNotEmpty()) {
                item { Text("执行记录", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold) }
                items(displayState.steps, key = { it.step }) { StepCard(it) }
            }
        }
    }
}

private suspend fun runFrontendDemo(
    instruction: String,
    onUpdate: (TaskUiState) -> Unit,
): TaskUiState {
    var current = TaskUiState(
        status = TaskStatus.RUNNING,
        instruction = instruction,
        maxSteps = 8,
        workerActive = true,
        taskGeneration = System.currentTimeMillis(),
    )
    onUpdate(current)
    val demoSteps = listOf(
        StepInfo(1, "打开应用", "{\"app\":\"系统设置\"}", "正在打开系统设置", "已进入设置首页", true, emptyList(), 0.8),
        StepInfo(2, "查找设置项", "{\"target\":\"显示与亮度\"}", "查找显示与亮度设置", "已定位到显示设置", true, emptyList(), 1.1),
        StepInfo(3, "点击开关", "{\"target\":\"深色模式\"}", "打开深色模式开关", "深色模式已启用", true, emptyList(), 0.7),
        StepInfo(4, "核对结果", "{}", "确认目标状态", "设置已生效", true, listOf("任务目标已完成"), 0.5),
    )
    delay(700)
    demoSteps.forEach { step ->
        current = current.copy(steps = current.steps + step)
        onUpdate(current)
        delay(850)
    }
    val result = TaskResult(
        taskId = "demo-${System.currentTimeMillis()}",
        instruction = instruction,
        status = TaskStatus.COMPLETED,
        reason = null,
        totalSteps = demoSteps.size,
        elapsedSeconds = 4.2,
        inputUsage = 368,
        outputUsage = 96,
        answer = "已打开系统设置并启用深色模式。",
    )
    current = current.copy(
        status = TaskStatus.COMPLETED,
        workerActive = false,
        resultSummary = "任务已完成，共 ${demoSteps.size} 步",
        result = result,
    )
    onUpdate(current)
    return current
}

@Composable
private fun SetupAlert(
    configured: Boolean,
    accessibilityReady: Boolean,
    onOpenSettings: () -> Unit,
    onOpenPermissions: () -> Unit,
) {
    ElevatedCard(colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer), shape = RoundedCornerShape(20.dp)) {
        Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Rounded.Tune, null, tint = MaterialTheme.colorScheme.secondary)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("还需完成配置", fontWeight = FontWeight.SemiBold)
                Text(
                    when {
                        !configured && !accessibilityReady -> "模型服务和无障碍服务尚未就绪"
                        !configured -> "模型服务尚未配置"
                        else -> "无障碍服务尚未开启"
                    },
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            TextButton(onClick = if (!configured) onOpenSettings else onOpenPermissions) { Text("去完成") }
        }
    }
}

@Composable
private fun TaskStatusCard(state: TaskUiState, onOpenResult: (TaskResult) -> Unit) {
    val display = TaskProgressDisplay.from(state)
    val active = state.workerActive
    val color = when (state.status) {
        TaskStatus.ERROR, TaskStatus.ABORTED -> MaterialTheme.colorScheme.error
        TaskStatus.COMPLETED -> Color(0xFF2E7D5B)
        else -> MaterialTheme.colorScheme.primary
    }
    ElevatedCard(shape = RoundedCornerShape(20.dp), elevation = CardDefaults.elevatedCardElevation(1.dp)) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Surface(shape = CircleShape, color = color.copy(alpha = 0.12f)) {
                    Box(Modifier.size(38.dp), contentAlignment = Alignment.Center) {
                        Icon(if (active) Icons.Rounded.PlayArrow else Icons.Rounded.CheckCircle, null, tint = color)
                    }
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(if (state.status == TaskStatus.IDLE) "当前状态" else display.title, fontWeight = FontWeight.SemiBold)
                    Text(statusText(state), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
                }
                StatusPill(if (active) "进行中" else if (state.status == TaskStatus.IDLE) "就绪" else "已结束", color)
            }
            state.result?.let {
                Spacer(Modifier.height(8.dp))
                TextButton(onClick = { onOpenResult(it) }, modifier = Modifier.align(Alignment.End)) { Text("查看任务结果") }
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
}

@Composable
private fun StatusPill(text: String, color: Color) {
    Surface(shape = CircleShape, color = color.copy(alpha = 0.12f)) {
        Text(text, Modifier.padding(horizontal = 10.dp, vertical = 5.dp), style = MaterialTheme.typography.labelMedium, color = color)
    }
}

@Composable
private fun StepCard(step: StepInfo) {
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
    ) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                StatusPill("步骤 ${step.step}", MaterialTheme.colorScheme.primary)
                Spacer(Modifier.width(8.dp))
                Text(step.action + if (step.success == false) "（失败）" else "", fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.weight(1f))
                Text("${step.reasoningTime}s", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.outline)
            }
            if (step.actionSummary.isNotBlank()) Text(step.actionSummary, Modifier.padding(top = 8.dp), style = MaterialTheme.typography.bodyMedium)
            if (step.screenSummary.isNotBlank()) Text(step.screenSummary, Modifier.padding(top = 3.dp), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            step.notes.forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.tertiary) }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SettingsScreen(
    settings: AppSettings,
    onOpenMemory: () -> Unit,
    onOpenPermissions: () -> Unit,
    onOpenHelp: () -> Unit,
    onBack: () -> Unit,
) {
    var reasoner by remember { mutableStateOf(settings.reasoner) }
    var apiKey by remember { mutableStateOf(settings.apiKey) }
    var baseUrl by remember { mutableStateOf(settings.baseUrl) }
    var modelId by remember { mutableStateOf(settings.modelId) }
    var reasoningEffort by remember { mutableStateOf(settings.reasoningEffort) }
    var thinkingMode by remember { mutableStateOf(settings.thinkingMode) }
    var maxSteps by remember { mutableStateOf(settings.maxSteps.toString()) }
    var apiMode by remember { mutableStateOf(settings.apiMode) }
    var timeoutSeconds by remember { mutableStateOf(settings.timeoutSeconds.toString()) }
    var showKey by remember(reasoner) { mutableStateOf(false) }
    var showAdvanced by remember { mutableStateOf(false) }
    var saveError by remember { mutableStateOf<String?>(null) }
    var saved by remember { mutableStateOf(false) }
    var confirmationTimeout by remember { mutableStateOf(settings.confirmationTimeout.toString()) }
    var speakResults by remember { mutableStateOf(settings.speakResults) }
    var floatingEntry by remember { mutableStateOf(settings.floatingEntryEnabled) }

    Scaffold(topBar = { AppTopBar("设置", onBack) }) { padding ->
        Column(
            Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Spacer(Modifier.height(2.dp))
            SectionCard("模型服务", "填写服务商提供的地址、密钥和支持图片输入的模型") {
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
            SectionCard("任务入口与结果") {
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
                NavigationRow("记忆与经验", "管理偏好和操作经验", Icons.Rounded.Tune, onOpenMemory)
                NavigationRow("帮助与关于", "使用说明和问题排查", Icons.Rounded.HelpOutline, onOpenHelp)
            }
            SectionCard("安全设置") {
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
                SectionCard("高级设置") {
                    OutlinedTextField(value = maxSteps, onValueChange = { maxSteps = it.filter(Char::isDigit); saved = false }, label = { Text("最大步数") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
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
                    saveError = AppSettings.validateConnection(reasoner, apiKey, baseUrl, modelId, apiMode, timeout ?: 0)
                        ?: if (steps == null || steps !in 1..200) "最大步数应为 1–200"
                        else if (confirmationTimeout.toIntOrNull()?.let { it !in 30..300 } != false) "确认超时应为 30–300 秒"
                        else if (reasoner == "openai" && reasoningEffort !in setOf("", "none", "minimal", "low", "medium", "high", "xhigh")) "思考强度填写不正确"
                        else null
                    if (saveError == null && timeout != null && steps != null) {
                        settings.saveConnection(reasoner, apiKey, baseUrl, modelId, apiMode, timeout, thinkingMode, reasoningEffort, steps)
                        settings.confirmationTimeout = confirmationTimeout.toInt()
                        saved = true
                    }
                },
                modifier = Modifier.fillMaxWidth().height(52.dp),
            ) { Text("保存设置") }
            saveError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            if (saved) Text("设置已保存", color = Color(0xFF2E7D5B), fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(28.dp))
        }
    }
}

@Composable
private fun PermissionCenter(settings: AppSettings, resumeVersion: Int, onBack: () -> Unit) {
    val context = LocalContext.current
    var refresh by remember { mutableIntStateOf(resumeVersion) }
    val notificationLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { refresh++ }
    val accessibilityReady = remember(resumeVersion, refresh) { SeeTouchAccessibilityService.instance != null }
    val notificationReady = remember(resumeVersion, refresh) { hasNotificationPermission(context) }
    Scaffold(topBar = { AppTopBar("权限中心", onBack) }) { padding ->
        Column(Modifier.fillMaxSize().padding(padding).padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text("必要配置", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            PermissionRow("无障碍服务", "截图、识别界面并执行操作", accessibilityReady) { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
            PermissionRow("通知权限", "后台显示任务进度和结果", notificationReady) {
                if (Build.VERSION.SDK_INT >= 33) notificationLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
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
    Scaffold(topBar = { AppTopBar("帮助与关于", onBack) }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            item {
                Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                    Image(painterResource(R.drawable.seetouch_orb), null, Modifier.size(96.dp))
                    Text("SeeTouch", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Text("Android 1.5.1", color = MaterialTheme.colorScheme.outline)
                }
            }
            item { HelpCard("如何开始任务？", "在首页输入目标并点击“开始任务”，或者点击悬浮球从当前应用直接发起。") }
            item { HelpCard("为什么不能开始？", "请在权限中心检查无障碍服务，并在设置中确认模型地址、密钥和模型 ID。") }
            item { HelpCard("任务执行中如何停止？", "首页、悬浮进度窗和通知栏都提供暂停、继续和终止入口。") }
            item { HelpCard("哪些操作需要确认？", "发送消息、删除内容等敏感操作会暂停，并展示目标与可能后果。") }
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
private fun SectionCard(title: String, subtitle: String? = null, content: @Composable ColumnScope.() -> Unit) {
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(22.dp),
        colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
        elevation = CardDefaults.elevatedCardElevation(1.dp),
    ) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            subtitle?.let {
                Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(12.dp))
            } ?: Spacer(Modifier.height(8.dp))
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
