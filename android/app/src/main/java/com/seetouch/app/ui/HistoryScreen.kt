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
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.seetouch.app.R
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
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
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

private data class HistoryBulkDeleteRequest(val taskIds: List<String> = emptyList(), val all: Boolean = false)

/** Local history browsing does not resume or replay device actions. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HistoryScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val client = remember(context) { HistoryClient(context) }
    val scope = rememberCoroutineScope()
    val executionState by TaskController.state.collectAsState()
    val protectedIds = TaskController.historyProtectionIds.toSet() +
        listOfNotNull(TaskController.activeTaskId.takeIf { executionState.workerActive })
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
    var selectedTaskIds by remember { mutableStateOf<Set<String>>(emptySet()) }
    var pendingBulkDelete by remember { mutableStateOf<HistoryBulkDeleteRequest?>(null) }
    var bulkBusy by remember { mutableStateOf(false) }
    val historyMutationBusy = cleanupBusy || savingSettings || bulkBusy

    val requestedFilter = filter
    val requestedOffset = offset
    val requestedRefresh = refresh
    LaunchedEffect(requestedFilter, requestedOffset, requestedRefresh) {
        loading = true
        page = null
        val result = runCatching {
            client.list(
                requestedFilter.query, requestedFilter.status, requestedFilter.after, requestedFilter.before,
                requestedOffset, app = requestedFilter.app,
            )
        }
        currentCoroutineContext().ensureActive()
        if (requestedFilter != filter || requestedOffset != offset || requestedRefresh != refresh) {
            return@LaunchedEffect
        }
        result.onSuccess { loadedPage ->
            val validOffset = loadedPage.validOffset
            if (requestedOffset != validOffset) {
                offset = validOffset
                return@LaunchedEffect
            }
            page = loadedPage
        }.onFailure { failure ->
            if (failure is CancellationException) throw failure
            error = failure.message ?: context.getString(R.string.history_error_load)
        }
        loading = false
    }
    LaunchedEffect(settingsOpen) {
        if (settingsOpen) {
            settingsError = null; days = null
            runCatching { client.retentionDays() }.onSuccess { days = it; daysText = it.toString() }
                .onFailure { settingsError = it.message ?: context.getString(R.string.history_error_retention_load) }
        }
    }
    if (selectedId != null) {
        HistoryDetailScreen(client, selectedId!!, onBack = { selectedId = null; refresh++ },
            onDeleted = {
                selectedId?.let { selectedTaskIds = selectedTaskIds - it }
                selectedId = null; message = context.getString(R.string.history_deleted); refresh++
            }, modifier = modifier)
        return
    }
    BackHandler(onBack = { if (!historyMutationBusy) onBack() })
    Scaffold(modifier = modifier.fillMaxSize().safeDrawingPadding().imePadding(), topBar = {
        TopAppBar(title = { Text(stringResource(R.string.history_title)) }, navigationIcon = {
            TextButton(enabled = !historyMutationBusy, onClick = onBack) { Text(stringResource(R.string.history_back)) }
        }, actions = {
            TextButton(enabled = !historyMutationBusy, onClick = { settingsOpen = true }) {
                Text(stringResource(R.string.history_retention_open))
            }
        })
    }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                Text(stringResource(R.string.history_local_notice), style = MaterialTheme.typography.bodySmall)
                OutlinedTextField(value = query, onValueChange = { query = it }, enabled = !historyMutationBusy, label = { Text(stringResource(R.string.history_query_label)) },
                    modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(value = app, onValueChange = { app = it }, enabled = !historyMutationBusy, label = { Text(stringResource(R.string.history_app_label)) },
                    modifier = Modifier.fillMaxWidth(), singleLine = true,
                    supportingText = { Text(stringResource(R.string.history_app_hint)) })
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("" to R.string.history_filter_all, "COMPLETED" to R.string.history_filter_completed,
                        "STOPPED" to R.string.history_filter_stopped, "ABORTED" to R.string.history_filter_aborted,
                        "ERROR" to R.string.history_filter_error, "INTERRUPTED" to R.string.history_filter_interrupted,
                        "RUNNING" to R.string.history_filter_running, "PAUSED" to R.string.history_filter_paused,
                        "WAITING_USER" to R.string.history_filter_waiting, "TAKEOVER" to R.string.history_filter_takeover
                    ).forEach { (value, labelRes) ->
                        FilterChip(selected = status == value, enabled = !historyMutationBusy, onClick = { status = value }, label = { Text(stringResource(labelRes)) })
                    }
                }
                OutlinedTextField(value = afterText, onValueChange = { afterText = it }, enabled = !historyMutationBusy,
                    label = { Text(stringResource(R.string.history_after_label)) }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(value = beforeText, onValueChange = { beforeText = it }, enabled = !historyMutationBusy,
                    label = { Text(stringResource(R.string.history_before_label)) }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(enabled = !loading && !historyMutationBusy, onClick = {
                        runCatching {
                            val after = parseHistoryDate(afterText, false, context.getString(R.string.history_error_date_format_example))
                            val before = parseHistoryDate(beforeText, true, context.getString(R.string.history_error_date_format_example))
                            require(after == null || before == null || after <= before) { context.getString(R.string.history_error_date_order) }
                            HistoryFilter(query.trim(), status, after, before, app.trim())
                        }.onSuccess { filter = it; offset = 0; refresh++; message = null; error = null }
                            .onFailure { error = it.message ?: context.getString(R.string.history_error_date_format) }
                    }) { Text(stringResource(R.string.history_apply_filter)) }
                    TextButton(enabled = !loading && !historyMutationBusy, onClick = {
                        query = ""; app = ""; status = ""; afterText = ""; beforeText = ""; filter = HistoryFilter(); offset = 0; refresh++; error = null
                    }) { Text(stringResource(R.string.history_reset_filter)) }
                    TextButton(enabled = !loading && !historyMutationBusy, onClick = { error = null; refresh++ }) { Text(stringResource(R.string.history_refresh)) }
                }
            }
            message?.let { item { Text(it, color = MaterialTheme.colorScheme.primary) } }
            error?.let { item { Text(it, color = MaterialTheme.colorScheme.error) } }
            if (loading || bulkBusy) item { CircularProgressIndicator() }
            page?.let { current ->
                if (current.warnings.isNotEmpty()) item {
                    Text(stringResource(R.string.history_list_incomplete), color = MaterialTheme.colorScheme.tertiary)
                }
                item { Text(stringResource(R.string.history_record_count, current.total), style = MaterialTheme.typography.bodyMedium) }
                item {
                    Text(stringResource(R.string.history_selected_count, selectedTaskIds.size))
                    Text(stringResource(R.string.history_selection_notice), style = MaterialTheme.typography.bodySmall)
                    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(enabled = !loading && !historyMutationBusy && current.tasks.isNotEmpty(), onClick = {
                            val eligible = current.tasks.filter { !it.active && it.taskId !in protectedIds }
                                .map { it.taskId }
                            val combined = selectedTaskIds + eligible
                            selectedTaskIds = combined.take(1000).toSet()
                            if (combined.size > 1000) error = context.getString(R.string.history_selection_limit)
                        }) { Text(stringResource(R.string.history_select_page)) }
                        TextButton(enabled = selectedTaskIds.isNotEmpty() && !historyMutationBusy,
                            onClick = { selectedTaskIds = emptySet() }) { Text(stringResource(R.string.history_clear_selection)) }
                    }
                    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(enabled = selectedTaskIds.isNotEmpty() && !loading && !historyMutationBusy, onClick = {
                            pendingBulkDelete = HistoryBulkDeleteRequest(taskIds = selectedTaskIds.sorted())
                        }) { Text(stringResource(R.string.history_delete_selected_open)) }
                        TextButton(enabled = !loading && !historyMutationBusy, onClick = {
                            pendingBulkDelete = HistoryBulkDeleteRequest(all = true)
                        }) { Text(stringResource(R.string.history_delete_all_open)) }
                    }
                }
                if (current.tasks.isEmpty()) item { Text(if (current.total == 0) stringResource(R.string.history_no_matching_records) else stringResource(R.string.history_empty_page)) }
                items(current.tasks, key = { it.taskId }) { task ->
                    HistoryTaskCard(task, selected = task.taskId in selectedTaskIds,
                        deletionProtected = task.active || task.taskId in protectedIds, busy = historyMutationBusy,
                        onSelectionChanged = { checked ->
                            if (!checked) selectedTaskIds = selectedTaskIds - task.taskId
                            else if (selectedTaskIds.size >= 1000) error = context.getString(R.string.history_selection_limit)
                            else if (!task.active && task.taskId !in protectedIds)
                                selectedTaskIds = selectedTaskIds + task.taskId
                        }) { selectedId = task.taskId }
                }
                item {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedButton(enabled = offset > 0 && !loading && !historyMutationBusy, onClick = { offset = (offset - 20).coerceAtLeast(0) }) { Text(stringResource(R.string.history_previous_page)) }
                        Text(stringResource(R.string.history_page_number, offset / 20 + 1))
                        OutlinedButton(enabled = offset + current.tasks.size < current.total && !loading && !historyMutationBusy,
                            onClick = { offset += 20 }) { Text(stringResource(R.string.history_next_page)) }
                    }
                    Spacer(Modifier.height(16.dp))
                }
            }
        }
    }
    if (settingsOpen) AlertDialog(onDismissRequest = { if (!savingSettings) settingsOpen = false },
        title = { Text(stringResource(R.string.history_retention_title)) }, text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(stringResource(R.string.history_retention_message))
                OutlinedTextField(value = daysText, onValueChange = { daysText = it.filter(Char::isDigit).take(5) },
                    enabled = !savingSettings, label = { Text(stringResource(R.string.history_retention_days_label)) }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                Text(stringResource(R.string.history_cleanup_saved_days, days?.let { context.getString(R.string.history_days, it) } ?: stringResource(R.string.history_loading)))
                TextButton(enabled = !savingSettings && days != null && days!! > 0, onClick = {
                    settingsOpen = false; cleanupConfirm = true
                }) { Text(stringResource(R.string.history_cleanup_open)) }
                settingsError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        }, confirmButton = { TextButton(enabled = !savingSettings, onClick = {
            val value = daysText.toIntOrNull()
            if (value == null || value !in 1..30) settingsError = context.getString(R.string.history_error_retention_range)
            else scope.launch {
                savingSettings = true; settingsError = null
                runCatching { client.setRetentionDays(value) }.onSuccess {
                    days = value; settingsOpen = false; message = context.getString(R.string.history_retention_saved, value)
                }.onFailure { settingsError = it.message ?: context.getString(R.string.history_error_save) }
                savingSettings = false
            }
        }) { Text(if (savingSettings) stringResource(R.string.history_saving) else stringResource(R.string.history_save)) } },
        dismissButton = { TextButton(enabled = !savingSettings, onClick = { settingsOpen = false }) { Text(stringResource(R.string.history_cancel)) } })
    if (cleanupConfirm) AlertDialog(onDismissRequest = { if (!cleanupBusy) cleanupConfirm = false },
        title = { Text(stringResource(R.string.history_cleanup_title)) }, text = { Text(stringResource(R.string.history_cleanup_confirm_message, days ?: 7)) },
        confirmButton = { TextButton(enabled = !cleanupBusy, onClick = {
            scope.launch {
                cleanupBusy = true
                runCatching { client.cleanup() }.onSuccess { data ->
                    val count = data.optInt("deleted_screenshots")
                    val warning = if ((data.optJSONArray("warnings")?.length() ?: 0) > 0) context.getString(R.string.history_cleanup_partial) else ""
                    message = context.getString(R.string.history_cleanup_complete, count, warning)
                    cleanupConfirm = false; offset = 0; refresh++
                }.onFailure { error = it.message ?: context.getString(R.string.history_error_cleanup); cleanupConfirm = false }
                cleanupBusy = false
            }
        }) { Text(if (cleanupBusy) stringResource(R.string.history_cleaning) else stringResource(R.string.history_cleanup_confirm)) } },
        dismissButton = { TextButton(enabled = !cleanupBusy, onClick = { cleanupConfirm = false }) { Text(stringResource(R.string.history_cancel)) } })
    pendingBulkDelete?.let { request ->
        AlertDialog(onDismissRequest = { if (!bulkBusy) pendingBulkDelete = null },
            title = { Text(stringResource(if (request.all) R.string.history_delete_all_title else R.string.history_delete_selected_title)) },
            text = { Text(if (request.all) stringResource(R.string.history_delete_all_message)
                else stringResource(R.string.history_delete_selected_message, request.taskIds.size)) },
            confirmButton = {
                TextButton(enabled = !bulkBusy, onClick = {
                    if (!bulkBusy) {
                        bulkBusy = true; error = null; message = null
                        scope.launch {
                            try {
                                val result = client.deleteMany(request.taskIds, request.all)
                                selectedTaskIds = selectedTaskIds - result.deletedTaskIds.toSet()
                                message = context.getString(R.string.history_batch_result, result.deletedTaskIds.size,
                                    result.skippedTaskIds.size, result.failedTaskIds.size)
                                val issues = mutableListOf<String>()
                                if (result.failedTaskIds.isNotEmpty()) issues += context.getString(
                                    R.string.history_batch_failed_ids,
                                    result.failedTaskIds.take(5).joinToString(context.getString(R.string.history_app_separator)))
                                if (result.cleanupPendingTaskIds.isNotEmpty() || result.localCleanupPending)
                                    issues += context.getString(R.string.history_batch_cleanup_pending)
                                if (result.warnings.isNotEmpty()) issues += context.getString(R.string.history_batch_warnings)
                                if (!result.complete && issues.isEmpty()) issues += context.getString(R.string.history_batch_incomplete)
                                error = issues.takeIf { it.isNotEmpty() }?.joinToString("\n")
                            } catch (cancelled: CancellationException) {
                                throw cancelled
                            } catch (failure: Exception) {
                                error = failure.message ?: context.getString(R.string.history_error_delete)
                            } finally {
                                pendingBulkDelete = null; offset = 0; refresh++; bulkBusy = false
                            }
                        }
                    }
                }) { Text(stringResource(if (bulkBusy) R.string.history_deleting else if (request.all)
                    R.string.history_delete_all_confirm else R.string.history_delete_selected_confirm)) }
            }, dismissButton = {
                TextButton(enabled = !bulkBusy, onClick = { pendingBulkDelete = null }) { Text(stringResource(R.string.history_cancel)) }
            })
    }
}

@Composable
private fun HistoryTaskCard(task: HistoryTask, selected: Boolean, deletionProtected: Boolean, busy: Boolean,
    onSelectionChanged: (Boolean) -> Unit, onOpen: () -> Unit) {
    val context = LocalContext.current
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = selected, enabled = !busy && (!deletionProtected || selected), onCheckedChange = onSelectionChanged)
                Text(stringResource(if (deletionProtected) R.string.history_selection_protected else R.string.history_select_record),
                    style = MaterialTheme.typography.bodySmall)
            }
            Text(task.statusLabel, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.titleMedium)
            Text(task.instruction.ifBlank { stringResource(R.string.history_instruction_missing) })
            if (task.historyStatus != "saved") Text(stringResource(R.string.history_save_incomplete_hint),
                color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            Text(stringResource(R.string.history_started_at, context.historyTime(task.startedAt)), style = MaterialTheme.typography.bodySmall)
            Text(stringResource(R.string.history_steps_duration, task.totalSteps, task.elapsedSeconds),
                style = MaterialTheme.typography.bodySmall)
            if (task.apps.isNotEmpty()) Text(stringResource(R.string.history_apps, task.apps.joinToString(stringResource(R.string.history_app_separator))), style = MaterialTheme.typography.bodySmall)
            if (task.terminalReason.isNotBlank()) Text(HistoryPresentation.reason(task.reasonCode, task.terminalReason), style = MaterialTheme.typography.bodySmall)
            task.feedback?.positive?.let { Text(if (it) stringResource(R.string.history_feedback_positive_summary) else stringResource(R.string.history_feedback_negative_summary), style = MaterialTheme.typography.bodySmall) }
            TextButton(enabled = !busy, onClick = onOpen) { Text(stringResource(R.string.history_open_detail)) }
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
            busy = true; error = null; message = context.getString(R.string.history_export_progress)
            runCatching { client.export(taskId, include, uri) }.onSuccess { warnings ->
                message = (listOf(context.getString(R.string.history_export_complete)) + warnings).joinToString("\n")
            }.onFailure { message = null; error = context.getString(R.string.history_error_export) }
            busy = false
        } else message = context.getString(R.string.history_export_cancelled)
    }
    LaunchedEffect(taskId, refresh) {
        playing = false
        loading = true; error = null
        runCatching { client.detail(taskId) }.onSuccess {
            detail = it
            vote = it.task.feedback?.positive; comment = it.task.feedback?.comment ?: ""
            feedbackSaved = it.task.feedback != null
        }.onFailure { detail = null; error = it.message ?: context.getString(R.string.history_error_missing_task) }
        loading = false
    }
    BackHandler(onBack = { if (!busy) onBack() })
    val active = detail?.task?.active == true || (state.workerActive && TaskController.activeTaskId == taskId)
    val replay = remember(detail) {
        val available = detail ?: return@remember emptyList()
        val existing = available.steps.map { it.number }.toSet()
        (available.steps + available.screenshots.map { it.step }.distinct().filter { it !in existing }.map {
            HistoryStep(it, "", context.getString(R.string.history_screenshot_only_step), "", "{}", null, 0.0, context.getString(R.string.history_not_recorded), 0.0, 0.0,
                context.getString(R.string.history_execution_not_recorded), emptyList())
        }).sortedBy { it.number }
    }
    LaunchedEffect(taskId, playing, stepIndex, replay.size) {
        if (playing && replay.isNotEmpty()) {
            delay(2000)
            if (stepIndex >= replay.lastIndex) playing = false else stepIndex++
        }
    }
    Scaffold(modifier = modifier.fillMaxSize().safeDrawingPadding().imePadding(), topBar = {
        TopAppBar(title = { Text(stringResource(R.string.history_detail_title)) }, navigationIcon = {
            TextButton(enabled = !busy, onClick = onBack) { Text(stringResource(R.string.history_back_to_list)) }
        }, actions = { TextButton(enabled = !busy && !loading, onClick = { refresh++ }) { Text(stringResource(R.string.history_refresh)) } })
    }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (loading) item { CircularProgressIndicator() }
            error?.let { item { Text(it, color = MaterialTheme.colorScheme.error) } }
            message?.let { item { Text(it, color = MaterialTheme.colorScheme.primary) } }
            detail?.let { current ->
                val task = current.task
                if (current.warnings.isNotEmpty()) item {
                    Text(stringResource(R.string.history_detail_incomplete), color = MaterialTheme.colorScheme.tertiary)
                }
                item {
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(task.statusLabel, style = MaterialTheme.typography.titleLarge)
                            if (task.historyStatus != "saved") Text(stringResource(R.string.history_save_incomplete),
                                color = MaterialTheme.colorScheme.error)
                            Text(task.instruction.ifBlank { stringResource(R.string.history_instruction_missing) })
                            Text(stringResource(R.string.history_task_id, task.taskId), style = MaterialTheme.typography.bodySmall)
                            Text(stringResource(R.string.history_task_times, context.historyTime(task.startedAt), task.finishedAt?.let { context.historyTime(it) } ?: stringResource(R.string.history_not_yet_recorded)))
                            Text(stringResource(R.string.history_task_duration, task.totalSteps, task.elapsedSeconds))
                            if (task.apps.isNotEmpty()) Text(stringResource(R.string.history_apps, task.apps.joinToString(stringResource(R.string.history_app_separator))))
                            if (task.reasonCode.isNotBlank()) {
                                val reason = FailureReason.from(task.reasonCode)
                                Text(stringResource(R.string.history_reason, reason?.title ?: HistoryPresentation.reason(task.reasonCode, task.terminalReason)))
                                reason?.let { Text(stringResource(R.string.history_suggestion, it.suggestion)) }
                            }
                            if (task.answer.isNotBlank()) {
                                Text(stringResource(R.string.history_result_title), style = MaterialTheme.typography.titleMedium)
                                Text(task.answer)
                                if (task.sourceScreenshot != null) {
                                    TextButton(onClick = { sourceOpen = !sourceOpen }) {
                                        Text(if (sourceOpen) stringResource(R.string.history_source_hide) else if (task.sourceStep != null)
                                            stringResource(R.string.history_source_show_step, task.sourceStep)
                                        else stringResource(R.string.history_source_show))
                                    }
                                    if (sourceOpen) HistoryScreenshotImage(taskId, task.sourceScreenshot)
                                } else {
                                    Text(stringResource(R.string.history_source_missing), style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }
                    }
                }
                item {
                    Text(stringResource(R.string.history_replay_title), style = MaterialTheme.typography.titleMedium)
                    Text(stringResource(R.string.history_replay_notice), style = MaterialTheme.typography.bodySmall)
                    if (replay.isEmpty()) Text(stringResource(R.string.history_replay_empty))
                    else {
                        val index = stepIndex.coerceIn(replay.indices)
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(enabled = index > 0, onClick = { playing = false; stepIndex = index - 1 }) { Text(stringResource(R.string.history_previous_step)) }
                            Text(stringResource(R.string.history_position, index + 1, replay.size))
                            OutlinedButton(enabled = index < replay.lastIndex, onClick = { playing = false; stepIndex = index + 1 }) { Text(stringResource(R.string.history_next_step)) }
                        }
                        TextButton(enabled = replay.size > 1 && !busy, onClick = {
                            if (playing) playing = false
                            else if (lifecycle?.currentState?.isAtLeast(Lifecycle.State.RESUMED) != false) {
                                if (stepIndex >= replay.lastIndex) stepIndex = 0
                                playing = true
                            }
                        }) { Text(if (playing) stringResource(R.string.history_playback_pause) else stringResource(R.string.history_playback_start)) }
                        val step = replay[index]
                        val screenshots = current.screenshots.filter { it.step == step.number }.ifEmpty {
                            listOf(HistoryScreenshot(step.number, 0, step.screenshot, false))
                        }
                        HistoryReplayStep(taskId, step, screenshots)
                    }
                }
                item { Text(stringResource(R.string.history_events_title, current.events.size), style = MaterialTheme.typography.titleMedium) }
                if (current.events.isEmpty()) item { Text(stringResource(R.string.history_events_empty)) }
                items(current.events) { event ->
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(stringResource(R.string.history_event_heading, event.sequence, HistoryPresentation.eventLabel(event.type), event.step?.let { context.getString(R.string.history_event_step, it) } ?: ""))
                            Text(context.historyTime(event.timestamp), style = MaterialTheme.typography.bodySmall)
                            if (event.body.isNotBlank()) Text(event.body, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
                item {
                    Text(stringResource(R.string.history_feedback_title), style = MaterialTheme.typography.titleMedium)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(selected = vote == true, enabled = !busy, onClick = { vote = true; feedbackSaved = false }, label = { Text(stringResource(R.string.history_feedback_positive)) })
                        FilterChip(selected = vote == false, enabled = !busy, onClick = { vote = false; feedbackSaved = false }, label = { Text(stringResource(R.string.history_feedback_negative)) })
                    }
                    OutlinedTextField(value = comment, enabled = !busy,
                        onValueChange = { comment = it.take(4000); feedbackSaved = false },
                        label = { Text(stringResource(R.string.history_feedback_comment)) }, modifier = Modifier.fillMaxWidth())
                    TextButton(enabled = vote != null && !busy && !active, onClick = {
                        val positive = vote ?: return@TextButton
                        val text = comment
                        scope.launch {
                            busy = true; error = null; message = null
                            runCatching { client.feedback(taskId, positive, text) }.onSuccess { warning ->
                                feedbackSaved = true; message = warning ?: context.getString(R.string.history_feedback_saved_message)
                            }.onFailure { feedbackSaved = false; error = context.getString(R.string.history_error_feedback, it.message ?: context.getString(R.string.history_retry)) }
                            busy = false
                        }
                    }) { Text(if (feedbackSaved) stringResource(R.string.history_feedback_saved) else stringResource(R.string.history_feedback_save)) }
                    Text(stringResource(R.string.history_feedback_notice), style = MaterialTheme.typography.bodySmall)
                    if (active) Text(stringResource(R.string.history_active_task_notice), style = MaterialTheme.typography.bodySmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        OutlinedButton(enabled = !busy, onClick = { playing = false; shareRequested = false; screenshotsIncluded = false; exportOptions = true }) { Text(stringResource(R.string.history_export_open)) }
                        TextButton(enabled = !busy, onClick = { playing = false; shareRequested = true; screenshotsIncluded = false; exportOptions = true }) { Text(stringResource(R.string.history_share_open)) }
                        TextButton(enabled = !busy && !active, onClick = { deleteConfirm = true }) { Text(stringResource(R.string.history_delete_open)) }
                    }
                    Spacer(Modifier.height(20.dp))
                }
            }
        }
    }
    if (exportOptions) AlertDialog(onDismissRequest = { exportOptions = false }, title = { Text(if (shareRequested) stringResource(R.string.history_share_title) else stringResource(R.string.history_export_title)) },
        text = { Column {
            Text(stringResource(R.string.history_export_notice))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = screenshotsIncluded, onCheckedChange = { screenshotsIncluded = it })
                Text(stringResource(R.string.history_export_include_images))
            }
        } }, confirmButton = { TextButton(onClick = {
            exportOptions = false
            if (shareRequested) scope.launch {
                busy = true; error = null
                runCatching {
                    val (intent, warnings) = client.share(taskId, screenshotsIncluded)
                    context.startActivity(Intent.createChooser(intent, context.getString(R.string.history_share_title)))
                    message = (listOf(context.getString(R.string.history_share_opened)) + warnings).joinToString("\n")
                }.onFailure { error = context.getString(R.string.history_error_share) }
                busy = false
            } else {
                pendingExport = screenshotsIncluded
                runCatching { exportLauncher.launch("seetouch_${taskId}.zip") }
                    .onFailure { pendingExport = null; error = context.getString(R.string.history_error_file_picker) }
            }
        }) { Text(if (shareRequested) stringResource(R.string.history_share_choose_app) else stringResource(R.string.history_export_choose_location)) } }, dismissButton = { TextButton(onClick = { exportOptions = false }) { Text(stringResource(R.string.history_cancel)) } })
    if (deleteConfirm) AlertDialog(onDismissRequest = { if (!busy) deleteConfirm = false }, title = { Text(stringResource(R.string.history_delete_title)) },
        text = { Text(stringResource(R.string.history_delete_message)) },
        confirmButton = { TextButton(enabled = !busy && !active, onClick = {
            scope.launch {
                busy = true; error = null
                runCatching { client.delete(taskId) }.onSuccess { deleteConfirm = false; onDeleted() }
                    .onFailure { error = it.message ?: context.getString(R.string.history_error_delete); deleteConfirm = false }
                busy = false
            }
        }) { Text(if (busy) stringResource(R.string.history_deleting) else stringResource(R.string.history_delete_confirm)) } },
        dismissButton = { TextButton(enabled = !busy, onClick = { deleteConfirm = false }) { Text(stringResource(R.string.history_cancel)) } })
}

@Composable
private fun HistoryReplayStep(taskId: String, step: HistoryStep, screenshots: List<HistoryScreenshot>) {
    val context = LocalContext.current
    var imageIndex by remember(taskId, step.number, step.screenshot, screenshots) {
        mutableStateOf(HistoryPresentation.initialScreenshotIndex(step.screenshot, screenshots))
    }
    val marks = remember(step.action, step.parameters) { HistoryActionMarks.from(step.action, step.parameters) }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(stringResource(R.string.history_step_heading, step.number, HistoryPresentation.action(step.action)), style = MaterialTheme.typography.titleMedium)
            if (step.timestamp > 0) Text(context.historyTime(step.timestamp), style = MaterialTheme.typography.bodySmall)
            if (step.summary.isNotBlank()) Text(step.summary)
            if (step.screen.isNotBlank()) Text(stringResource(R.string.history_screen_summary, step.screen))
            Text(step.execution)
            Text(stringResource(R.string.history_step_timings, step.reasoningTime, step.executionTime), style = MaterialTheme.typography.bodySmall)
            step.notes.filter { note -> note.startsWith("问题：") || note.startsWith("回答：") }.forEach {
                Text(it, color = MaterialTheme.colorScheme.tertiary, style = MaterialTheme.typography.bodySmall)
            }
            if (screenshots.isNotEmpty()) {
                val index = imageIndex.coerceIn(screenshots.indices)
                val screenshot = screenshots[index]
                Text(if (screenshot.attempt > 0)
                    stringResource(R.string.history_screenshot_retry, index + 1, screenshots.size, screenshot.attempt)
                else stringResource(R.string.history_screenshot_first, index + 1, screenshots.size))
                if (screenshots.size > 1) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(enabled = index > 0, onClick = { imageIndex = index - 1 }) { Text(stringResource(R.string.history_previous_image)) }
                    TextButton(enabled = index < screenshots.lastIndex, onClick = { imageIndex = index + 1 }) { Text(stringResource(R.string.history_next_image)) }
                }
                if (screenshot.expired) Text(stringResource(R.string.history_image_expired))
                else if (screenshot.missing) Text(stringResource(R.string.history_image_missing))
                else {
                    if (marks.points.isNotEmpty()) Text(if (marks.swipe) stringResource(R.string.history_swipe_marks_hint) else stringResource(R.string.history_point_marks_hint), style = MaterialTheme.typography.bodySmall)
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
                    ?: return@runCatching HistoryImageState(loading = false, error = context.getString(R.string.history_image_invalid_path))
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeFile(file.absolutePath, bounds)
                var sample = 1
                while (bounds.outWidth / sample > 1080 || bounds.outHeight / sample > 1920) sample *= 2
                val image = BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
                if (image == null) HistoryImageState(loading = false, error = context.getString(R.string.history_image_decode_failed))
                else HistoryImageState(image = image.asImageBitmap(), loading = false)
            }.getOrElse { HistoryImageState(loading = false, error = context.getString(R.string.history_image_read_failed)) }
        }
    }
    if (state.loading) CircularProgressIndicator()
    state.error?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    state.image?.let { image ->
        Box(Modifier.fillMaxWidth().heightIn(max = 420.dp).aspectRatio(image.width.toFloat() / image.height)) {
            Image(image, stringResource(R.string.history_image_description), Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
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

internal fun parseHistoryDate(text: String, endOfDay: Boolean, invalidMessage: String): Long? {
    if (text.isBlank()) return null
    val date = runCatching { LocalDate.parse(text.trim(), DateTimeFormatter.ISO_LOCAL_DATE) }
        .getOrElse { throw IllegalArgumentException(invalidMessage, it) }
    return if (endOfDay) date.plusDays(1).atStartOfDay(ZoneId.systemDefault()).toEpochSecond() - 1
    else date.atStartOfDay(ZoneId.systemDefault()).toEpochSecond()
}

private fun Context.historyTime(seconds: Double): String = if (seconds <= 0 || !seconds.isFinite()) getString(R.string.history_not_recorded) else runCatching {
    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.systemDefault()).format(Instant.ofEpochSecond(seconds.toLong()))
}.getOrDefault(getString(R.string.history_time_unavailable))

private fun Context.historyLifecycleOwner(): LifecycleOwner? {
    var current = this
    while (true) {
        if (current is LifecycleOwner) return current
        if (current !is ContextWrapper || current.baseContext === current) return null
        current = current.baseContext
    }
}
