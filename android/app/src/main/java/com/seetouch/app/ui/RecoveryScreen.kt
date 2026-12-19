package com.seetouch.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.chaquo.python.Python
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.settings.AppSettings
import com.seetouch.app.history.HistoryClient
import com.seetouch.app.task.RecoveryCandidate
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskExecutionService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** 启动时被动发现的中断任务；只提示，从不自动启动、恢复或改动 checkpoint。 */
@Composable
fun RecoveryNotice(refresh: Int, workerActive: Boolean, onOpen: () -> Unit) {
    val context = LocalContext.current
    var candidates by remember { mutableStateOf<List<RecoveryCandidate>>(emptyList()) }
    LaunchedEffect(refresh, workerActive) {
        // 有任务在跑时不提示：此时列表里的“可恢复任务”与当前执行无关，会分散注意力。
        candidates = if (workerActive) emptyList() else runCatching {
            withContext(Dispatchers.IO) { loadRecoveryCandidates(context) }
        }.getOrDefault(emptyList())
    }
    if (candidates.isEmpty()) return
    // 用卡片而不是普通按钮：中断任务需要用户决策，混在首页操作列表里会被当成普通入口滑过。
    ElevatedCard(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.elevatedCardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("发现 ${candidates.size} 个未完成的任务",
                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            candidates.take(2).forEach { candidate ->
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(candidate.instruction, style = MaterialTheme.typography.bodyMedium, maxLines = 2)
                    Text("${candidate.progressLabel} · ${candidate.interruptionLabel}",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            if (candidates.size > 2) {
                Text("另有 ${candidates.size - 2} 个", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Text("恢复会重新检查当前屏幕，已完成步骤只作上下文，不重放旧动作或沿用敏感操作授权。",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            Button(onClick = onOpen, modifier = Modifier.fillMaxWidth()) {
                Text(if (candidates.size == 1) "查看并恢复" else "查看全部 ${candidates.size} 个")
            }
        }
    }
}

/**
 * 读取可恢复任务。启动提示与恢复页共用同一份解析，避免两处字段口径漂移。
 *
 * 先走一次 D 的受保护对账，把孤儿 RUNNING 记录标为 INTERRUPTED；这一步不触发任何设备动作。
 */
private suspend fun loadRecoveryCandidates(context: android.content.Context): List<RecoveryCandidate> {
    HistoryClient(context).request("list", JSONObject().put("limit", 1))
    val request = JSONObject().put("protected_task_ids", JSONArray(TaskController.historyProtectionIds))
    val result = Python.getInstance().getModule("seetouchapp.recovery_entry")
        .callAttr("handle", context.filesDir.absolutePath, request.toString()).toString()
    val items = JSONObject(result).getJSONArray("tasks")
    return (0 until items.length()).map { index -> RecoveryCandidate.fromJson(items.getJSONObject(index)) }
}

/** Discovery is local and passive. Every restart requires an explicit user confirmation. */
@Composable
fun RecoveryScreen(settings: AppSettings, onBack: () -> Unit) {
    val context = LocalContext.current
    var refresh by remember { mutableIntStateOf(0) }
    var tasks by remember { mutableStateOf<List<RecoveryCandidate>>(emptyList()) }
    var error by remember { mutableStateOf<String?>(null) }
    var selected by remember { mutableStateOf<RecoveryCandidate?>(null) }
    var instruction by remember { mutableStateOf("") }
    LaunchedEffect(refresh) {
        runCatching { withContext(Dispatchers.IO) { loadRecoveryCandidates(context) } }
            .onSuccess { tasks = it; error = null }
            .onFailure { error = "无法读取恢复点，请保留历史记录并稍后重试。" }
    }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp)) {
        item {
            Row { TextButton(onClick = onBack) { Text("返回") }; TextButton(onClick = { refresh++ }) { Text("刷新") } }
            Text("中断任务恢复")
            Text("保留原任务历史，以新执行阶段继续。恢复前重新检查当前屏幕，不重放旧动作或沿用敏感操作授权。")
            error?.let { Text(it) }
            if (tasks.isEmpty() && error == null) Text("没有可恢复的中断任务。已完成、已终止及当前执行中的任务不会列出。")
        }
        items(tasks, key = { it.taskId }) { candidate ->
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(candidate.instruction)
                    Text(candidate.interruptionLabel, style = MaterialTheme.typography.bodySmall)
                    Text(candidate.progressLabel, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(candidate.taskId, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.outline)
                    OutlinedButton(enabled = !TaskController.isRunning, onClick = {
                        selected = candidate; instruction = candidate.instruction
                    }) { Text("检查并恢复") }
                }
            }
        }
    }
    selected?.let { candidate ->
        AlertDialog(onDismissRequest = { selected = null }, title = { Text("确认恢复任务") }, text = {
            Column {
                Text("请先回到希望继续操作的目标应用。历史中的已完成步骤只作上下文；可能已派发的动作不会再次自动重放。密钥使用当前设置，敏感信息请按需重新输入。")
                OutlinedTextField(value = instruction, onValueChange = { instruction = it }, label = { Text("确认任务目标") })
                error?.let { Text(it) }
            }
        }, confirmButton = {
            TextButton(enabled = instruction.isNotBlank() && !TaskController.isRunning, onClick = {
                error = when {
                    settings.connectionError() != null -> "请先在设置中完成模型配置。"
                    SeeTouchAccessibilityService.instance == null -> "请先在权限中心重新开启无障碍服务。"
                    else -> null
                }
                if (error == null) {
                    val config = JSONObject(settings.toTaskConfigJson()).put("resume_from", candidate.taskId)
                        .put("max_steps", candidate.maxSteps)
                        .put("start_from_current", true).toString()
                    val target = instruction.trim()
                    selected = null
                    returnToTarget(context) { TaskExecutionService.start(context, target, config) }
                }
            }) { Text("以新阶段恢复") }
        }, dismissButton = { TextButton(onClick = { selected = null }) { Text("取消") } })
    }
}
