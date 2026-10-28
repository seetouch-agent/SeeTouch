package com.seetouch.app.ui

import android.graphics.BitmapFactory
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.seetouch.app.history.HistoryClient
import com.seetouch.app.history.HistoryDetail
import com.seetouch.app.history.HistoryImageFiles
import com.seetouch.app.history.HistoryPage
import com.seetouch.app.history.HistoryScreenshot
import com.seetouch.app.history.HistoryStep
import com.seetouch.app.history.HistoryTask
import com.seetouch.app.history.HistoryActionMarks
import com.seetouch.app.history.HistoryPresentation
import com.seetouch.app.task.FailureReason
import com.seetouch.app.task.TaskController
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.LifecycleOwner
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin

private data class HistoryFilter(val query: String = "", val status: String = "", val after: Long? = null,
    val before: Long? = null, val app: String = "")

/** Local history browsing does not resume or replay device actions. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HistoryScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val client = remember(context) { HistoryClient(context) }
    val scope = rememberCoroutineScope()
    var selectedId by remember { mutableStateOf<String?>(null) }
    var query by remember { mutableStateOf("") }
    var app by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var afterText by remember { mutableStateOf("") }
    var beforeText by remember { mutableStateOf("") }
    var filter by remember { mutableStateOf(HistoryFilter()) }
    var offset by remember { mutableStateOf(0) }
    var refresh by remember { mutableStateOf(0) }
    var page by remember { mutableStateOf<HistoryPage?>(null) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var settingsOpen by remember { mutableStateOf(false) }
    var days by remember { mutableStateOf<Int?>(null) }
    var daysText by remember { mutableStateOf("7") }
    var settingsError by remember { mutableStateOf<String?>(null) }
    var savingSettings by remember { mutableStateOf(false) }
    var cleanupConfirm by remember { mutableStateOf(false) }
    var cleanupBusy by remember { mutableStateOf(false) }

    LaunchedEffect(filter, offset, refresh) {
        loading = true; error = null; page = null
        runCatching { client.list(filter.query, filter.status, filter.after, filter.before, offset, app = filter.app) }
            .onSuccess { page = it }.onFailure { error = it.message ?: "无法读取历史记录，请重试" }
        loading = false
    }
    LaunchedEffect(settingsOpen) {
        if (settingsOpen) {
            settingsError = null; days = null
            runCatching { client.retentionDays() }.onSuccess { days = it; daysText = it.toString() }
                .onFailure { settingsError = it.message ?: "无法读取保留设置" }
        }
    }
    if (selectedId != null) {
        HistoryDetailScreen(client, selectedId!!, onBack = { selectedId = null; refresh++ },
            onDeleted = { selectedId = null; message = "历史记录已删除"; refresh++ }, modifier = modifier)
        return
    }
    BackHandler(onBack = { if (!cleanupBusy && !savingSettings) onBack() })
    Scaffold(modifier = modifier.fillMaxSize().safeDrawingPadding().imePadding(), topBar = {
        TopAppBar(title = { Text("任务历史") }, navigationIcon = { TextButton(onClick = onBack) { Text("返回") } },
            actions = { TextButton(onClick = { settingsOpen = true }) { Text("保留设置") } })
    }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                Text("历史记录仅保存在本机。回放只展示记录，不执行手机操作。", style = MaterialTheme.typography.bodySmall)
                OutlinedTextField(value = query, onValueChange = { query = it }, label = { Text("关键词（任务指令或结果）") },
                    modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(value = app, onValueChange = { app = it }, label = { Text("应用名称（选填）") },
                    modifier = Modifier.fillMaxWidth(), singleLine = true,
                    supportingText = { Text("按执行时记录的应用筛选；旧任务可能没有应用记录。") })
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("" to "全部", "COMPLETED" to "完成", "STOPPED" to "终止", "ABORTED" to "中止",
                        "ERROR" to "错误", "INTERRUPTED" to "中断", "RUNNING" to "执行中", "PAUSED" to "暂停",
                        "WAITING_USER" to "等待回答", "TAKEOVER" to "接管").forEach { (value, title) ->
                        FilterChip(selected = status == value, onClick = { status = value }, label = { Text(title) })
                    }
                }
                OutlinedTextField(value = afterText, onValueChange = { afterText = it },
                    label = { Text("开始日期（选填，yyyy-MM-dd）") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(value = beforeText, onValueChange = { beforeText = it },
                    label = { Text("结束日期（选填，包含当天）") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(enabled = !loading, onClick = {
                        runCatching {
                            val after = parseHistoryDate(afterText, false)
                            val before = parseHistoryDate(beforeText, true)
                            require(after == null || before == null || after <= before) { "开始日期不能晚于结束日期" }
                            HistoryFilter(query.trim(), status, after, before, app.trim())
                        }.onSuccess { filter = it; offset = 0; refresh++; message = null }
                            .onFailure { error = it.message ?: "日期格式应为 yyyy-MM-dd" }
                    }) { Text("筛选") }
                    TextButton(enabled = !loading, onClick = {
                        query = ""; app = ""; status = ""; afterText = ""; beforeText = ""; filter = HistoryFilter(); offset = 0; refresh++
                    }) { Text("重置") }
                    TextButton(enabled = !loading, onClick = { refresh++ }) { Text("刷新") }
                }
            }
            message?.let { item { Text(it, color = MaterialTheme.colorScheme.primary) } }
            error?.let { item { Text(it, color = MaterialTheme.colorScheme.error) } }
            if (loading) item { CircularProgressIndicator() }
            page?.let { current ->
                if (current.warnings.isNotEmpty()) item {
                    Text("部分记录或截图不完整，可继续查看已保存的步骤。", color = MaterialTheme.colorScheme.tertiary)
                }
                item { Text("共 ${current.total} 条记录", style = MaterialTheme.typography.bodyMedium) }
                if (current.tasks.isEmpty()) item { Text(if (current.total == 0) "没有符合条件的历史记录" else "本页暂无记录，请返回上一页") }
                items(current.tasks, key = { it.taskId }) { task ->
                    HistoryTaskCard(task) { selectedId = task.taskId }
                }
                item {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedButton(enabled = offset > 0 && !loading, onClick = { offset = (offset - 20).coerceAtLeast(0) }) { Text("上一页") }
                        Text("第 ${offset / 20 + 1} 页")
                        OutlinedButton(enabled = offset + current.tasks.size < current.total && !loading,
                            onClick = { offset += 20 }) { Text("下一页") }
                    }
                    Spacer(Modifier.height(16.dp))
                }
            }
        }
    }
    if (settingsOpen) AlertDialog(onDismissRequest = { if (!savingSettings) settingsOpen = false },
        title = { Text("截图保留设置") }, text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("截图默认保留 7 天，可设置 1–30 天。到期只清理截图，任务文字、评价和步骤会保留；正在执行的任务不会清理。")
                OutlinedTextField(value = daysText, onValueChange = { daysText = it.filter(Char::isDigit).take(5) },
                    enabled = !savingSettings, label = { Text("截图保留天数") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                Text("立即清理使用已保存的天数：${days?.let { "$it 天" } ?: "读取中"}")
                TextButton(enabled = !savingSettings && days != null && days!! > 0, onClick = {
                    settingsOpen = false; cleanupConfirm = true
                }) { Text("立即清理过期截图…") }
                settingsError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        }, confirmButton = { TextButton(enabled = !savingSettings, onClick = {
            val value = daysText.toIntOrNull()
            if (value == null || value !in 1..30) settingsError = "请输入 1–30 的整数"
            else scope.launch {
                savingSettings = true; settingsError = null
                runCatching { client.setRetentionDays(value) }.onSuccess {
                    days = value; settingsOpen = false; message = "已保存：截图保留 $value 天，文字记录保留"
                }.onFailure { settingsError = it.message ?: "保存失败，请重试" }
                savingSettings = false
            }
        }) { Text(if (savingSettings) "保存中…" else "保存") } },
        dismissButton = { TextButton(enabled = !savingSettings, onClick = { settingsOpen = false }) { Text("取消") } })
    if (cleanupConfirm) AlertDialog(onDismissRequest = { if (!cleanupBusy) cleanupConfirm = false },
        title = { Text("清理过期截图？") }, text = { Text("仅删除已超过 ${days ?: 7} 天的截图，保留任务、步骤文字和评价。正在执行的任务不受影响，删除的截图无法恢复。") },
        confirmButton = { TextButton(enabled = !cleanupBusy, onClick = {
            scope.launch {
                cleanupBusy = true
                runCatching { client.cleanup() }.onSuccess { data ->
                    val count = data.optInt("deleted_screenshots")
                    val warning = if ((data.optJSONArray("warnings")?.length() ?: 0) > 0) "\n部分截图未清理，请稍后重试。" else ""
                    message = "清理完成，已删除 $count 张过期截图，文字记录保留。$warning"
                    cleanupConfirm = false; offset = 0; refresh++
                }.onFailure { error = it.message ?: "清理失败，请重试"; cleanupConfirm = false }
                cleanupBusy = false
            }
        }) { Text(if (cleanupBusy) "清理中…" else "确认清理") } },
        dismissButton = { TextButton(enabled = !cleanupBusy, onClick = { cleanupConfirm = false }) { Text("取消") } })
}

@Composable
private fun HistoryTaskCard(task: HistoryTask, onOpen: () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(task.statusLabel, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.titleMedium)
            Text(task.instruction.ifBlank { "未记录任务指令" })
            if (task.historyStatus != "saved") Text("部分历史记录未完整保存，请到详情刷新同步。",
                color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            Text("开始：${historyTime(task.startedAt)}", style = MaterialTheme.typography.bodySmall)
            Text("${task.totalSteps} 步 · ${"%.1f".format(task.elapsedSeconds)} 秒",
                style = MaterialTheme.typography.bodySmall)
            if (task.apps.isNotEmpty()) Text("应用：${task.apps.joinToString("、")}", style = MaterialTheme.typography.bodySmall)
            if (task.terminalReason.isNotBlank()) Text(HistoryPresentation.reason(task.reasonCode, task.terminalReason), style = MaterialTheme.typography.bodySmall)
            task.feedback?.positive?.let { Text(if (it) "评价：完成得好" else "评价：没完成好", style = MaterialTheme.typography.bodySmall) }
            TextButton(onClick = onOpen) { Text("查看详情与回放") }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun HistoryDetailScreen(client: HistoryClient, taskId: String, onBack: () -> Unit, onDeleted: () -> Unit,
    modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val state by TaskController.state.collectAsState()
    var detail by remember(taskId) { mutableStateOf<HistoryDetail?>(null) }
    var loading by remember(taskId) { mutableStateOf(true) }
    var error by remember(taskId) { mutableStateOf<String?>(null) }
    var message by remember(taskId) { mutableStateOf<String?>(null) }
    var refresh by remember(taskId) { mutableStateOf(0) }
    var stepIndex by remember(taskId) { mutableStateOf(0) }
    var deleteConfirm by remember(taskId) { mutableStateOf(false) }
    var exportOptions by remember(taskId) { mutableStateOf(false) }
    var shareRequested by remember(taskId) { mutableStateOf(false) }
    var screenshotsIncluded by remember(taskId) { mutableStateOf(false) }
    var pendingExport by remember(taskId) { mutableStateOf<Boolean?>(null) }
    var busy by remember(taskId) { mutableStateOf(false) }
    var vote by remember(taskId) { mutableStateOf<Boolean?>(null) }
    var comment by remember(taskId) { mutableStateOf("") }
    var feedbackSaved by remember(taskId) { mutableStateOf(false) }
    var sourceOpen by remember(taskId) { mutableStateOf(false) }
    var playing by remember(taskId) { mutableStateOf(false) }
    val lifecycle = remember(context) { context.historyLifecycleOwner()?.lifecycle }
    DisposableEffect(lifecycle, taskId) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE || event == Lifecycle.Event.ON_STOP || event == Lifecycle.Event.ON_DESTROY) playing = false
        }
        lifecycle?.addObserver(observer)
        onDispose { lifecycle?.removeObserver(observer) }
    }
    val exportLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/zip")) { uri ->
        val include = pendingExport
        pendingExport = null
        if (uri != null && include != null) scope.launch {
            busy = true; error = null; message = "正在生成并导出 ZIP…"
            runCatching { client.export(taskId, include, uri) }.onSuccess { warnings ->
                message = (listOf("ZIP 已导出到所选位置") + warnings).joinToString("\n")
            }.onFailure { message = null; error = "导出未完成，请重新选择保存位置后重试。" }
            busy = false
        } else message = "已取消导出"
    }
    LaunchedEffect(taskId, refresh) {
        playing = false
        loading = true; error = null
        runCatching { client.detail(taskId) }.onSuccess {
            detail = it
            vote = it.task.feedback?.positive; comment = it.task.feedback?.comment ?: ""
            feedbackSaved = it.task.feedback != null
        }.onFailure { detail = null; error = it.message ?: "任务不存在或已被删除，请返回历史列表" }
        loading = false
    }
    BackHandler(onBack = { if (!busy) onBack() })
    val active = detail?.task?.active == true || (state.workerActive && TaskController.activeTaskId == taskId)
    val replay = remember(detail) {
        val available = detail ?: return@remember emptyList()
        val existing = available.steps.map { it.number }.toSet()
        (available.steps + available.screenshots.map { it.step }.distinct().filter { it !in existing }.map {
            HistoryStep(it, "", "此步骤仅保留截图", "", "{}", null, 0.0, "未记录", 0.0, 0.0,
                "未记录执行结果", emptyList())
        }).sortedBy { it.number }
    }
    LaunchedEffect(taskId, playing, stepIndex, replay.size) {
        if (playing && replay.isNotEmpty()) {
            delay(2000)
            if (stepIndex >= replay.lastIndex) playing = false else stepIndex++
        }
    }
    Scaffold(modifier = modifier.fillMaxSize().safeDrawingPadding().imePadding(), topBar = {
        TopAppBar(title = { Text("历史详情") }, navigationIcon = {
            TextButton(enabled = !busy, onClick = onBack) { Text("返回列表") }
        }, actions = { TextButton(enabled = !busy && !loading, onClick = { refresh++ }) { Text("刷新") } })
    }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (loading) item { CircularProgressIndicator() }
            error?.let { item { Text(it, color = MaterialTheme.colorScheme.error) } }
            message?.let { item { Text(it, color = MaterialTheme.colorScheme.primary) } }
            detail?.let { current ->
                val task = current.task
                if (current.warnings.isNotEmpty()) item {
                    Text("部分截图或记录不完整，已保存的文字步骤仍可查看。", color = MaterialTheme.colorScheme.tertiary)
                }
                item {
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(task.statusLabel, style = MaterialTheme.typography.titleLarge)
                            if (task.historyStatus != "saved") Text("历史保存曾出现异常，当前记录可能不完整。",
                                color = MaterialTheme.colorScheme.error)
                            Text(task.instruction.ifBlank { "未记录任务指令" })
                            Text("任务编号：${task.taskId}", style = MaterialTheme.typography.bodySmall)
                            Text("开始：${historyTime(task.startedAt)}\n结束：${task.finishedAt?.let(::historyTime) ?: "尚未记录"}")
                            Text("共 ${task.totalSteps} 步 · 用时 ${"%.1f".format(task.elapsedSeconds)} 秒")
                            if (task.apps.isNotEmpty()) Text("应用：${task.apps.joinToString("、")}")
                            if (task.reasonCode.isNotBlank()) {
                                val reason = FailureReason.from(task.reasonCode)
                                Text("原因：${reason?.title ?: HistoryPresentation.reason(task.reasonCode, task.terminalReason)}")
                                reason?.let { Text("建议：${it.suggestion}") }
                            }
                            if (task.answer.isNotBlank()) {
                                Text("任务结果", style = MaterialTheme.typography.titleMedium)
                                Text(task.answer)
                                if (task.sourceScreenshot != null) {
                                    TextButton(onClick = { sourceOpen = !sourceOpen }) {
                                        Text(if (sourceOpen) "收起答案来源截图" else "查看答案来源截图${task.sourceStep?.let { "（第 $it 步）" } ?: ""}")
                                    }
                                    if (sourceOpen) HistoryScreenshotImage(taskId, task.sourceScreenshot)
                                } else {
                                    Text("没有保存有效的答案来源截图，请核对结果。", style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }
                    }
                }
                item {
                    Text("步骤回放", style = MaterialTheme.typography.titleMedium)
                    Text("浏览保存的操作、执行结果和截图，不重新执行设备动作。", style = MaterialTheme.typography.bodySmall)
                    if (replay.isEmpty()) Text("此任务没有保存步骤或截图")
                    else {
                        val index = stepIndex.coerceIn(replay.indices)
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(enabled = index > 0, onClick = { playing = false; stepIndex = index - 1 }) { Text("上一步") }
                            Text("${index + 1} / ${replay.size}")
                            OutlinedButton(enabled = index < replay.lastIndex, onClick = { playing = false; stepIndex = index + 1 }) { Text("下一步") }
                        }
                        TextButton(enabled = replay.size > 1 && !busy, onClick = {
                            if (playing) playing = false
                            else if (lifecycle?.currentState?.isAtLeast(Lifecycle.State.RESUMED) != false) {
                                if (stepIndex >= replay.lastIndex) stepIndex = 0
                                playing = true
                            }
                        }) { Text(if (playing) "暂停播放" else "自动播放（每步 2 秒）") }
                        val step = replay[index]
                        val screenshots = current.screenshots.filter { it.step == step.number }.ifEmpty {
                            listOf(HistoryScreenshot(step.number, 0, step.screenshot, false))
                        }
                        HistoryReplayStep(taskId, step, screenshots)
                    }
                }
                item { Text("控制与交互事件（${current.events.size}）", style = MaterialTheme.typography.titleMedium) }
                if (current.events.isEmpty()) item { Text("没有保存控制或交互事件") }
                items(current.events) { event ->
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text("#${event.sequence} ${HistoryPresentation.eventLabel(event.type)}" + (event.step?.let { " · 第 $it 步" } ?: ""))
                            Text(historyTime(event.timestamp), style = MaterialTheme.typography.bodySmall)
                            if (event.body.isNotBlank()) Text(event.body, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
                item {
                    Text("我的评价", style = MaterialTheme.typography.titleMedium)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(selected = vote == true, enabled = !busy, onClick = { vote = true; feedbackSaved = false }, label = { Text("完成得好") })
                        FilterChip(selected = vote == false, enabled = !busy, onClick = { vote = false; feedbackSaved = false }, label = { Text("没完成好") })
                    }
                    OutlinedTextField(value = comment, enabled = !busy,
                        onValueChange = { comment = it.take(4000); feedbackSaved = false },
                        label = { Text("补充评价（选填）") }, modifier = Modifier.fillMaxWidth())
                    TextButton(enabled = vote != null && !busy && !active, onClick = {
                        val positive = vote ?: return@TextButton
                        val text = comment
                        scope.launch {
                            busy = true; error = null; message = null
                            runCatching { client.feedback(taskId, positive, text) }.onSuccess { warning ->
                                feedbackSaved = true; message = warning ?: "评价已保存，可以继续修改"
                            }.onFailure { feedbackSaved = false; error = "评价保存失败：${it.message ?: "请重试"}" }
                            busy = false
                        }
                    }) { Text(if (feedbackSaved) "评价已保存，可修改" else "保存评价") }
                    Text("评价仅保存在本机，不上传轨迹或截图。", style = MaterialTheme.typography.bodySmall)
                    if (active) Text("任务结束后可保存评价；当前任务不能删除。", style = MaterialTheme.typography.bodySmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        OutlinedButton(enabled = !busy, onClick = { playing = false; shareRequested = false; screenshotsIncluded = false; exportOptions = true }) { Text("导出 ZIP…") }
                        TextButton(enabled = !busy, onClick = { playing = false; shareRequested = true; screenshotsIncluded = false; exportOptions = true }) { Text("分享…") }
                        TextButton(enabled = !busy && !active, onClick = { deleteConfirm = true }) { Text("删除历史…") }
                    }
                    Spacer(Modifier.height(20.dp))
                }
            }
        }
    }
    if (exportOptions) AlertDialog(onDismissRequest = { exportOptions = false }, title = { Text(if (shareRequested) "分享任务回放" else "导出任务历史") },
        text = { Column {
            Text("压缩包包含任务结果、文字步骤和可离线打开的回放页面。截图可能含私人内容，默认不包含；已过期截图只保留缺失说明。")
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = screenshotsIncluded, onCheckedChange = { screenshotsIncluded = it })
                Text("包含此任务的截图")
            }
        } }, confirmButton = { TextButton(onClick = {
            exportOptions = false
            if (shareRequested) scope.launch {
                busy = true; error = null
                runCatching {
                    val (intent, warnings) = client.share(taskId, screenshotsIncluded)
                    context.startActivity(Intent.createChooser(intent, "分享任务回放"))
                    message = (listOf("已打开系统分享。请在接收后解压，打开 replay.html 查看回放。") + warnings).joinToString("\n")
                }.onFailure { error = "暂时无法打开系统分享，请改用‘导出 ZIP’保存。" }
                busy = false
            } else {
                pendingExport = screenshotsIncluded
                runCatching { exportLauncher.launch("seetouch_${taskId}.zip") }
                    .onFailure { pendingExport = null; error = "系统文件选择器不可用，请稍后重试" }
            }
        }) { Text(if (shareRequested) "选择分享应用" else "选择保存位置") } }, dismissButton = { TextButton(onClick = { exportOptions = false }) { Text("取消") } })
    if (deleteConfirm) AlertDialog(onDismissRequest = { if (!busy) deleteConfirm = false }, title = { Text("删除这条历史？") },
        text = { Text("将从本机删除此任务的结果、评价、步骤及截图，无法撤销。") },
        confirmButton = { TextButton(enabled = !busy && !active, onClick = {
            scope.launch {
                busy = true; error = null
                runCatching { client.delete(taskId) }.onSuccess { deleteConfirm = false; onDeleted() }
                    .onFailure { error = it.message ?: "删除失败，请重试"; deleteConfirm = false }
                busy = false
            }
        }) { Text(if (busy) "删除中…" else "确认删除") } },
        dismissButton = { TextButton(enabled = !busy, onClick = { deleteConfirm = false }) { Text("取消") } })
}

@Composable
private fun HistoryReplayStep(taskId: String, step: HistoryStep, screenshots: List<HistoryScreenshot>) {
    var imageIndex by remember(taskId, step.number) { mutableStateOf(0) }
    val marks = remember(step.action, step.parameters) { HistoryActionMarks.from(step.action, step.parameters) }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("步骤 ${step.number} · ${HistoryPresentation.action(step.action)}", style = MaterialTheme.typography.titleMedium)
            if (step.timestamp > 0) Text(historyTime(step.timestamp), style = MaterialTheme.typography.bodySmall)
            if (step.summary.isNotBlank()) Text(step.summary)
            if (step.screen.isNotBlank()) Text("屏幕：${step.screen}")
            Text(step.execution)
            Text("判断用时 ${"%.1f".format(step.reasoningTime)} 秒 · 操作用时 ${"%.1f".format(step.executionTime)} 秒", style = MaterialTheme.typography.bodySmall)
            step.notes.filter { note -> note.startsWith("问题：") || note.startsWith("回答：") }.forEach {
                Text(it, color = MaterialTheme.colorScheme.tertiary, style = MaterialTheme.typography.bodySmall)
            }
            if (screenshots.isNotEmpty()) {
                val index = imageIndex.coerceIn(screenshots.indices)
                val screenshot = screenshots[index]
                Text("截图 ${index + 1} / ${screenshots.size}" + if (screenshot.attempt > 0) " · 重试 ${screenshot.attempt}" else " · 首次观察")
                if (screenshots.size > 1) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(enabled = index > 0, onClick = { imageIndex = index - 1 }) { Text("上一张") }
                    TextButton(enabled = index < screenshots.lastIndex, onClick = { imageIndex = index + 1 }) { Text("下一张") }
                }
                if (screenshot.expired) Text("此截图已超过保留期，已清理；步骤文字仍可查看。")
                else if (screenshot.missing) Text("此截图已缺失；步骤文字仍可查看。")
                else {
                    if (marks.points.isNotEmpty()) Text(if (marks.swipe) "红线表示滑动轨迹，箭头表示方向。" else "红圈表示本步操作位置。", style = MaterialTheme.typography.bodySmall)
                    HistoryScreenshotImage(taskId, screenshot.path, marks)
                }
            }
        }
    }
}

private data class HistoryImageState(val image: ImageBitmap? = null, val loading: Boolean = true, val error: String? = null)

@Composable
private fun HistoryScreenshotImage(taskId: String, path: String?, marks: HistoryActionMarks = HistoryActionMarks()) {
    val context = LocalContext.current
    val state by produceState(HistoryImageState(), context, taskId, path) {
        value = HistoryImageState()
        value = withContext(Dispatchers.IO) {
            runCatching {
                val file = HistoryImageFiles.resolve(context.filesDir, taskId, path)
                    ?: return@runCatching HistoryImageState(loading = false, error = "截图缺失或路径无效；步骤文字仍可查看。")
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeFile(file.absolutePath, bounds)
                var sample = 1
                while (bounds.outWidth / sample > 1080 || bounds.outHeight / sample > 1920) sample *= 2
                val image = BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
                if (image == null) HistoryImageState(loading = false, error = "截图无法解码；步骤文字仍可查看。")
                else HistoryImageState(image = image.asImageBitmap(), loading = false)
            }.getOrElse { HistoryImageState(loading = false, error = "截图无法读取；步骤文字仍可查看。") }
        }
    }
    if (state.loading) CircularProgressIndicator()
    state.error?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    state.image?.let { image ->
        Box(Modifier.fillMaxWidth().heightIn(max = 420.dp).aspectRatio(image.width.toFloat() / image.height)) {
            Image(image, "保存的步骤截图，标记表示当前操作位置", Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            Canvas(Modifier.fillMaxSize()) {
                val scale = minOf(size.width / image.width, size.height / image.height)
                val width = image.width * scale; val height = image.height * scale
                val origin = Offset((size.width - width) / 2, (size.height - height) / 2)
                val points = marks.points.map { origin + Offset(it.x * width, it.y * height) }
                val stroke = 3.dp.toPx()
                points.forEach { drawCircle(Color.Red, 12.dp.toPx(), it, style = Stroke(stroke)) }
                if (marks.swipe && points.size == 2) {
                    val start = points[0]; val end = points[1]
                    drawLine(Color.Red, start, end, stroke, StrokeCap.Round)
                    val angle = atan2((end.y - start.y).toDouble(), (end.x - start.x).toDouble())
                    val length = 14.dp.toPx()
                    for (offset in listOf(-0.5, 0.5)) {
                        val tip = end - Offset((cos(angle + offset) * length).toFloat(), (sin(angle + offset) * length).toFloat())
                        drawLine(Color.Red, end, tip, stroke, StrokeCap.Round)
                    }
                }
            }
        }
    }
}

internal fun parseHistoryDate(text: String, endOfDay: Boolean): Long? {
    if (text.isBlank()) return null
    val date = runCatching { LocalDate.parse(text.trim(), DateTimeFormatter.ISO_LOCAL_DATE) }
        .getOrElse { throw IllegalArgumentException("日期格式应为 yyyy-MM-dd，例如 2026-10-28") }
    return if (endOfDay) date.plusDays(1).atStartOfDay(ZoneId.systemDefault()).toEpochSecond() - 1
    else date.atStartOfDay(ZoneId.systemDefault()).toEpochSecond()
}

private fun historyTime(seconds: Double): String = if (seconds <= 0 || !seconds.isFinite()) "未记录" else runCatching {
    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.systemDefault()).format(Instant.ofEpochSecond(seconds.toLong()))
}.getOrDefault("时间不可用")

private fun Context.historyLifecycleOwner(): LifecycleOwner? {
    var current = this
    while (true) {
        if (current is LifecycleOwner) return current
        if (current !is ContextWrapper || current.baseContext === current) return null
        current = current.baseContext
    }
}
