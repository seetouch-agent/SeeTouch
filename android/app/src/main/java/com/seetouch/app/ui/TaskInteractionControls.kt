package com.seetouch.app.ui

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskStatus
import com.seetouch.app.task.TaskUiState

/** Hide SeeTouch before releasing a waiter, so the next observation sees the target app. */
fun returnToTarget(context: Context, action: () -> Unit) {
    val generation = TaskController.state.value.taskGeneration
    var current: Context? = context
    while (current is ContextWrapper && current !is Activity) current = current.baseContext
    (current as? Activity)?.moveTaskToBack(true)
    MainActivity.hideIfVisible()
    VoiceReplyActivity.closeForResume()
    Handler(Looper.getMainLooper()).postDelayed({
        if (TaskController.state.value.taskGeneration == generation) action()
    }, 250)
}

@Composable
fun TaskInteractionControls(state: TaskUiState) {
    val context = LocalContext.current
    val active = state.workerActive && state.status != TaskStatus.STOPPED
    if (active && state.status == TaskStatus.TAKEOVER) {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("请手动完成当前操作", style = MaterialTheme.typography.titleSmall)
            Text(state.controlReason, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(
                "接管期间不截图、不上传、不自动操作",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            FilledTonalButton(
                onClick = { returnToTarget(context) { TaskController.resume() } },
                modifier = Modifier.fillMaxWidth().height(48.dp),
            ) { Text("我已完成，继续") }
            TextButton(onClick = { TaskController.stop() }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                Text("终止任务", color = MaterialTheme.colorScheme.error)
            }
        }
    } else if (active) {
        if (state.status == TaskStatus.PAUSED && state.controlReason.isNotBlank()) {
            Text(state.controlReason, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(
                "恢复后会重新观察屏幕，不会直接重复上一步操作。",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (state.recoveryCategory == "accessibility_unavailable") TextButton(onClick = {
                context.startActivity(Intent(android.provider.Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }) { Text("重新开启无障碍服务") }
            if (state.recoveryCategory in setOf("model_auth", "model_quota")) {
                Text("模型配置在当前任务中不会热更新。需要修改密钥或模型时，请先保存恢复点，再到设置修改。")
                TextButton(onClick = { TaskController.interruptForRestart() }) { Text("保存恢复点并结束当前执行") }
            }
        }
        Spacer(Modifier.height(8.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (state.status in setOf(TaskStatus.PAUSED, TaskStatus.TAKEOVER)) {
                FilledTonalButton(
                    onClick = { returnToTarget(context) { TaskController.resume() } },
                    modifier = Modifier.weight(1f).height(48.dp),
                ) { Text("继续") }
            } else FilledTonalButton(
                onClick = { TaskController.pause() },
                modifier = Modifier.weight(1f).height(48.dp),
            ) { Text("暂停") }
            OutlinedButton(
                onClick = { TaskController.stop() },
                modifier = Modifier.weight(1f).height(48.dp),
            ) { Text("终止") }
        }
        if (state.status != TaskStatus.TAKEOVER) {
            TextButton(
                onClick = { TaskController.requestTakeover(); (context as? Activity)?.moveTaskToBack(true) },
                modifier = Modifier.fillMaxWidth().height(48.dp),
            ) { Text("切换为手动操作") }
        }
    }
    var notificationsAllowed by remember { mutableStateOf(Build.VERSION.SDK_INT < 33 ||
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) }
    val notificationPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        notificationsAllowed = it
    }
    if (!notificationsAllowed) TextButton(
        onClick = {
            if (Build.VERSION.SDK_INT >= 33) notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        },
        modifier = Modifier.fillMaxWidth(),
    ) { Text("开启任务通知") }

    state.pendingQuestion?.let { question ->
        var answer by remember(question.id) { mutableStateOf("") }
        LaunchedEffect(question.voiceRevision) { if (question.voiceRevision > 0) answer = question.voiceDraft }
        var voiceError by remember(question.id) { mutableStateOf<String?>(null) }
        val speech = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            if (result.resultCode == Activity.RESULT_OK) result.data
                ?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.let { answer = it }
        }
        AlertDialog(onDismissRequest = { }, title = { Text("需要你的回答") }, text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(question.question)
                question.options.forEach { option ->
                    OutlinedButton(onClick = { answer = option }, modifier = Modifier.fillMaxWidth()) { Text(option) }
                }
                OutlinedTextField(
                    value = answer,
                    onValueChange = { answer = it },
                    label = { Text("补充信息") },
                    modifier = Modifier.fillMaxWidth(),
                )
                TextButton(onClick = {
                    runCatching { speech.launch(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN")) }
                        .onFailure { voiceError = "系统语音输入不可用，请直接输入文字" }
                }) { Text("语音回答") }
                voiceError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                if (state.status == TaskStatus.PAUSED) Text(
                    state.controlReason,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }, confirmButton = {
            TextButton(enabled = answer.isNotBlank(), onClick = {
                returnToTarget(context) { TaskController.submitAnswer(answer, question.id) }
            }) { Text("提交回答") }
        }, dismissButton = {
            Column(Modifier.fillMaxWidth(), horizontalAlignment = androidx.compose.ui.Alignment.End) {
                TextButton(onClick = {
                    TaskController.requestTakeover()
                    (context as? Activity)?.moveTaskToBack(true)
                }) { Text("切换为手动操作") }
                Row {
                    TextButton(onClick = { TaskController.pause() }) { Text("暂停") }
                    TextButton(onClick = { TaskController.stop() }) {
                        Text("终止", color = MaterialTheme.colorScheme.error)
                    }
                }
            }
        })
    }
}
