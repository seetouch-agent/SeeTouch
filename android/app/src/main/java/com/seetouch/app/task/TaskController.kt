package com.seetouch.app.task

import android.util.Log
import android.content.Context
import android.os.PowerManager
import android.app.KeyguardManager
import com.seetouch.app.device.SeeTouchAccessibilityService
import com.seetouch.app.settings.AppSettings
import com.seetouch.app.settings.HostAccount
import com.chaquo.python.Python
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONObject
import java.util.concurrent.CompletableFuture
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.Executors
import java.util.UUID

object TaskController {
    private const val TAG = "SeeTouchTask"
    private val _state = MutableStateFlow(TaskUiState())
    val state: StateFlow<TaskUiState> = _state.asStateFlow()
    private val running = AtomicBoolean(false)
    private val control = TaskControl()
    private val expectedRevision = ThreadLocal<Long?>()
    private var confirmGate: ConfirmationGate? = null
    private var confirmationTimeout = 60
    private var appContext: Context? = null
    private val persistence = Executors.newSingleThreadExecutor()
    private val pendingHistorySaves = mutableMapOf<String, Int>()
    private var runId = ""
    private var startedNanos = 0L
    private var interactionFuture: CompletableFuture<String>? = null
    private var questionId = 0L
    private var confirmationId = 0L
    private var taskGeneration = 0L
    private var privacy = CredentialPrivacy()
    private var systemIssues: List<RecoveryIssue> = emptyList()
    private var restartRequested = false
    val isRunning: Boolean get() = running.get()
    val activeTaskId: String? get() = synchronized(control) {
        runId.takeIf { running.get() && it.isNotBlank() }
    }
    val historyProtectionIds: List<String> get() = synchronized(control) {
        (pendingHistorySaves.keys + listOfNotNull(activeTaskId)).distinct()
    }

    fun discardDeletedHistory(taskIds: Collection<String>) = synchronized(control) {
        if (!running.get() && _state.value.result?.taskId in taskIds) {
            _state.value = TaskUiState()
        }
    }

    fun init(context: Context) {
        appContext = context.applicationContext
        TaskResultStore(context).latest()?.let { result ->
            _state.value = TaskUiState(status = result.status, instruction = result.instruction, result = result)
        }
    }

    fun expectRevision(revision: Long) { expectedRevision.set(revision) }
    fun <T> withDeviceAction(operation: () -> T): T = synchronized(control) {
        // Broadcast delivery may lag behind the power-state change. Check at the final dispatch gate too.
        pauseIfNonInteractive(_state.value.taskGeneration)
        check(_state.value.pendingConfirmation == null) {
            "Device operation blocked while sensitive confirmation is pending"
        }
        control.dispatch(expectedRevision.get(), operation)
    }
    fun controlJson(): String = synchronized(control) {
        JSONObject(control.snapshot()).put("restart_requested", restartRequested).toString()
    }

    fun interruptForRestart() = synchronized(control) {
        if (!control.active || control.mode != TaskStatus.PAUSED) return@synchronized
        restartRequested = true
        control.transition(TaskStatus.STOPPED, "restart_requested")
        confirmGate?.cancel("interrupted")
        interactionFuture?.complete(reply("interrupted"))
        _state.update { it.copy(status = TaskStatus.STOPPED, pendingQuestion = null, pendingConfirmation = null,
            controlReason = "正在保存恢复点并结束当前执行。请等待结束后从恢复入口使用当前设置继续。") }
    }

    // UiState can be reset between tasks; its generation is not the lifetime counter.
    internal fun nextTaskGeneration(): Long = synchronized(control) { taskGeneration + 1 }

    internal fun onScreenOff(generation: Long) = synchronized(control) {
        if (control.active && control.mode == TaskStatus.RUNNING &&
            TaskScreenPolicy.shouldPause(_state.value, generation)) {
            pause(TaskScreenPolicy.PAUSE_REASON)
        }
    }

    private fun pauseIfNonInteractive(generation: Long) {
        if (TaskScreenPolicy.shouldPauseWhileNonInteractive(_state.value, generation, isDeviceInteractive()))
            onScreenOff(generation)
    }

    private fun isDeviceInteractive(): Boolean =
        appContext?.let { it.getSystemService(PowerManager::class.java)?.isInteractive == true &&
            it.getSystemService(KeyguardManager::class.java)?.isKeyguardLocked != true } == true

    fun updateSystemIssues(issues: List<RecoveryIssue>) = synchronized(control) {
        if (systemIssues == issues) return@synchronized
        systemIssues = issues
        if (issues.isNotEmpty() && control.active && control.mode != TaskStatus.STOPPED)
            pauseForRecovery(issues.first().category, issues.joinToString("\n") { it.reason })
    }

    fun pauseForRecovery(category: String, reason: String) = synchronized(control) {
        if (!control.active || control.mode == TaskStatus.STOPPED) return@synchronized
        changeMode(TaskStatus.PAUSED, reason)
        confirmGate?.cancel("interrupted")
        interactionFuture?.complete(reply("interrupted"))
        _state.update { it.copy(controlReason = reason, pendingConfirmation = null, pendingQuestion = null,
            recoveryCategory = category) }
    }

    fun executeBlocking(instruction: String, taskConfigJson: String, screenOffBeforeStart: () -> Boolean = { false }) {
        if (!running.compareAndSet(false, true)) return
        try {
            // 托管 token 过期时先刷新；刷新失败直接结束并提示重登，绝不进入暂停/恢复循环。
            val config = ensureHostToken(taskConfigJson)
            if (config == null) {
                showHostLoginExpired(instruction)
                return
            }
            synchronized(control) {
                startedNanos = System.nanoTime()
                runId = "task_${System.currentTimeMillis() / 1000}_${UUID.randomUUID().toString().take(6)}"
                privacy = CredentialPrivacy(instruction)
                restartRequested = false
                confirmationTimeout = ConfirmationPolicy.normalize(JSONObject(config).optInt("confirmation_timeout", 60))
                appContext?.let { AppSettings(it).rememberInstruction(instruction) }
                control.start()
                _state.value = TaskUiState(status = TaskStatus.RUNNING, instruction = privacy.redact(instruction),
                    workerActive = true, taskGeneration = ++taskGeneration,
                    maxSteps = JSONObject(config).optInt("max_steps", 45).coerceIn(1, 200))
                // Preserve a screen-off event received before initialization, even after a quick wake-up.
                if (screenOffBeforeStart()) onScreenOff(taskGeneration)
                else pauseIfNonInteractive(taskGeneration)
                if (systemIssues.isNotEmpty()) pauseForRecovery(systemIssues.first().category,
                    systemIssues.joinToString("\n") { it.reason })
            }
            val result = Python.getInstance().getModule("seetouchapp.task_entry").callAttr(
                "run_task", instruction, JSONObject(config).put("task_id", runId).toString(),
                { json: String -> onStep(json); Unit },
                { message: String -> awaitConfirmation(message) },
                { json: String -> onProgress(json); Unit },
                { _: String -> controlJson() },
                { json: String -> awaitInteraction(json) },
            ).toString()
            onFinished(result)
        } catch (t: Throwable) {
            Log.e(TAG, "task crashed: ${t.javaClass.simpleName}")
            synchronized(control) {
                finishResult(JSONObject().put("status", "error").put("detail", privacy.redact(t.toString())).toString())
            }
        } finally {
            synchronized(control) {
                confirmGate?.cancel("stopped")
                interactionFuture?.complete(reply("stopped"))
                confirmGate = null; interactionFuture = null
                control.finish()
                expectedRevision.remove()
                _state.update { it.copy(workerActive = false, pendingConfirmation = null, pendingQuestion = null) }
                running.set(false)
            }
        }
    }

    fun pause(reason: String = "已暂停，继续后重新观察屏幕") = synchronized(control) {
        if (control.mode !in setOf(TaskStatus.RUNNING, TaskStatus.WAITING_USER)) return@synchronized
        changeMode(TaskStatus.PAUSED, reason)
        confirmGate?.cancel("interrupted")
        _state.update { it.copy(pendingConfirmation = null) }
    }

    fun resume() = synchronized(control) {
        if (control.mode !in setOf(TaskStatus.PAUSED, TaskStatus.TAKEOVER)) return@synchronized
        val blocker = when {
            !isDeviceInteractive() -> "请先解锁屏幕，再回到目标应用后继续。"
            SeeTouchAccessibilityService.instance == null -> "无障碍服务尚未连接。请在权限中心重新开启，返回目标应用后继续。"
            systemIssues.isNotEmpty() -> systemIssues.joinToString("\n") { it.reason }
            else -> null
        }
        if (blocker != null) { _state.update { it.copy(controlReason = blocker) }; return@synchronized }
        val target = if (_state.value.pendingQuestion != null) TaskStatus.WAITING_USER else TaskStatus.RUNNING
        changeMode(target)
        _state.update { it.copy(recoveryCategory = "") }
        interactionFuture?.takeIf { target == TaskStatus.RUNNING }?.complete(reply("resumed"))
    }

    fun stop() = synchronized(control) {
        if (!control.transition(TaskStatus.STOPPED)) return@synchronized
        _state.update { it.copy(status = TaskStatus.STOPPED, pendingQuestion = null,
            pendingConfirmation = null, resultSummary = "已终止，不再下发新操作；正在结束当前请求") }
        confirmGate?.cancel("stopped")
        interactionFuture?.complete(reply("stopped"))
        finishResult("{}")
    }

    internal fun scanRevision(): Long = synchronized(control) { control.revision }

    internal fun stopFromNotification(generation: Long, confirmationId: Long) = synchronized(control) {
        if (notificationActionIsCurrent(_state.value, generation, confirmationId)) stop()
    }

    internal fun takeoverFromScan(reason: String, generation: Long, revision: Long) = synchronized(control) {
        val state = _state.value
        if (state.taskGeneration == generation && control.revision == revision &&
            control.mode == TaskStatus.RUNNING && state.pendingConfirmation == null) requestTakeover(reason)
    }

    fun requestTakeover(reason: String = "用户选择我来操作") = synchronized(control) {
        if (!control.active || control.mode == TaskStatus.STOPPED || control.mode == TaskStatus.TAKEOVER ||
            (control.mode == TaskStatus.PAUSED && _state.value.recoveryCategory.isNotBlank()))
            return@synchronized
        changeMode(TaskStatus.TAKEOVER, reason)
        confirmGate?.cancel("interrupted")
        interactionFuture?.complete(reply("interrupted"))
        _state.update { it.copy(pendingConfirmation = null, pendingQuestion = null) }
    }

    fun submitAnswer(answer: String, id: Long) = synchronized(control) {
        val question = _state.value.pendingQuestion ?: return@synchronized
        if (answer.isBlank() || question.id != id || control.mode == TaskStatus.STOPPED)
            return@synchronized
        val resume = control.mode == TaskStatus.WAITING_USER || _state.value.controlReason == QUESTION_TIMEOUT
        _state.update { it.copy(pendingQuestion = null) }
        if (resume) {
            if (isDeviceInteractive()) changeMode(TaskStatus.RUNNING)
            else if (control.mode == TaskStatus.WAITING_USER)
                changeMode(TaskStatus.PAUSED, TaskScreenPolicy.PAUSE_REASON)
        }
        interactionFuture?.complete(reply("answered", privacy.redact(answer.trim())))
    }

    fun setVoiceDraft(id: Long, draft: String) = synchronized(control) {
        _state.update { state ->
            val question = state.pendingQuestion
            if (question?.id != id) state else state.copy(pendingQuestion = question.copy(
                voiceDraft = draft, voiceRevision = question.voiceRevision + 1))
        }
    }

    fun respondToConfirmation(approved: Boolean, id: Long): Unit = synchronized(control) {
        val pending = _state.value.pendingConfirmation ?: return@synchronized
        if (!ConfirmationPolicy.accepts(id, pending.id, control.mode == TaskStatus.RUNNING)) return@synchronized
        val gate = confirmGate ?: return@synchronized
        // Publish the dismiss state before the worker leaves its confirmation wait.
        _state.update { it.copy(pendingConfirmation = null) }
        gate.respond(approved)
    }

    fun resetIfFinished() { if (!running.get()) _state.value = TaskUiState() }

    private fun changeMode(mode: TaskStatus, reason: String = "") {
        if (control.transition(mode, reason)) _state.update { it.copy(status = mode, controlReason = reason) }
    }

    /** 返回可直接下发的任务配置；null 表示托管登录已过期且无法自动续期。 */
    private fun ensureHostToken(taskConfigJson: String): String? {
        val context = appContext ?: return taskConfigJson
        val settings = AppSettings(context)
        if (!settings.hostedMode) return taskConfigJson
        if (!HostAccount.isExpired(settings.hostToken)) return taskConfigJson
        val refreshToken = settings.hostRefreshToken
        val refreshed = runCatching {
            if (refreshToken.isBlank()) null else HostAccount.refresh(refreshToken)
        }.getOrNull()
        if (refreshed == null) {
            settings.clearHostSession()
            return null
        }
        settings.updateHostTokens(refreshed.accessToken, refreshed.refreshToken)
        // 只有当前任务确实指向托管 relay 时才替换 api_key，避免覆盖用户切换后的自有模型配置。
        return runCatching {
            val config = JSONObject(taskConfigJson)
            if (config.optString("base_url").trimEnd('/') == HostAccount.BASE_URL) {
                config.put("api_key", refreshed.accessToken)
            }
            config.toString()
        }.getOrDefault(taskConfigJson)
    }

    private fun showHostLoginExpired(instruction: String) = synchronized(control) {
        val message = LOGIN_EXPIRED_MESSAGE
        runId = "task_${System.currentTimeMillis() / 1000}_${UUID.randomUUID().toString().take(6)}"
        startedNanos = System.nanoTime()
        privacy = CredentialPrivacy(instruction)
        val redacted = privacy.redact(instruction)
        _state.value = TaskUiState(
            status = TaskStatus.STOPPED,
            instruction = redacted,
            resultSummary = message,
            controlReason = "$message；登录后重新发起任务。",
            result = TaskResult(runId, redacted, TaskStatus.STOPPED, null, 0, 0.0, 0, 0,
                answer = message),
            taskGeneration = taskGeneration,
        )
    }

    private fun onStep(json: String) {
        val info = StepInfo.fromJson(privacy.redactJson(json))
        _state.update { it.copy(steps = it.steps + info, progress = TaskProgress(info.step,
            TaskPhase.BETWEEN_STEPS, info.action, info.actionSummary)) }
    }

    private fun onProgress(json: String) {
        val message = runCatching { JSONObject(privacy.redactJson(json)) }.getOrNull()
        if (message?.optString("type") == "recovery_pause") {
            pauseForRecovery(message.optString("category", "execution_error"),
                message.optString("reason", "执行已暂停，请检查条件后显式继续。"))
            return
        }
        runCatching { TaskProgress.fromJson(privacy.redactJson(json)) }.onSuccess { progress ->
            _state.update { state -> if (state.status != TaskStatus.RUNNING) state else state.copy(
                progress = if (progress.step == state.progress.step && progress.phase == TaskPhase.EXECUTING)
                    progress.copy(actionSummary = state.progress.actionSummary) else progress) }
        }.onFailure { Log.w(TAG, "invalid progress", it) }
    }

    private fun awaitConfirmation(message: String): String {
        val gate = ConfirmationGate(confirmationTimeout)
        synchronized(control) {
            if (control.mode != TaskStatus.RUNNING) {
                gate.cancel("interrupted"); return gate.await()
            }
            confirmGate = gate
            _state.update { it.copy(pendingConfirmation = PendingConfirmation.fromRequest(privacy.redactJson(message))
                .copy(id = ++confirmationId, deadlineNanos = gate.deadlineNanos)) }
        }
        return try { gate.await() }
        finally { synchronized(control) {
            if (confirmGate === gate) { confirmGate = null; _state.update { it.copy(pendingConfirmation = null) } }
        } }
    }

    private fun awaitInteraction(json: String): String {
        val request = JSONObject(privacy.redactJson(json))
        val future = CompletableFuture<String>()
        val question = request.optString("type") == "ASK_USER"
        synchronized(control) {
            if (control.mode == TaskStatus.STOPPED) return reply("stopped")
            if (control.mode != TaskStatus.RUNNING) return reply("interrupted")
            interactionFuture = future
            if (question) {
                val options = request.optJSONArray("options")
                val pending = PendingQuestion(++questionId, request.getString("question"),
                    if (options == null) emptyList() else (0 until options.length()).map { options.getString(it) })
                changeMode(TaskStatus.WAITING_USER)
                _state.update { it.copy(pendingQuestion = pending) }
            } else changeMode(TaskStatus.TAKEOVER, request.optString("reason", "需要人工操作"))
        }
        return try {
            if (!question) future.get() else QuestionWaiter.await(future, {
                synchronized(control) {
                    if (interactionFuture === future && control.mode == TaskStatus.WAITING_USER)
                        changeMode(TaskStatus.PAUSED, QUESTION_TIMEOUT)
                }
            })
        } finally { synchronized(control) { if (interactionFuture === future) interactionFuture = null } }
    }

    private fun onFinished(json: String) = synchronized(control) { finishResult(json) }

    private fun finishResult(json: String) {
        val parsed = TaskResult.fromRunner(privacy.redactJson(json), runId, _state.value.instruction, _state.value.steps.size,
            (System.nanoTime() - startedNanos) / 1e9, control.mode == TaskStatus.STOPPED && !restartRequested)
        val previous = _state.value.result
        val result = if (parsed.status == TaskStatus.STOPPED && previous?.taskId == parsed.taskId)
            parsed.copy(elapsedSeconds = previous.elapsedSeconds) else parsed
        _state.update { it.copy(status = result.status, result = result,
            pendingConfirmation = null, pendingQuestion = null,
            resultSummary = "${result.statusLabel}，共 ${result.totalSteps} 步") }
        appContext?.let { context ->
            pendingHistorySaves[result.taskId] = (pendingHistorySaves[result.taskId] ?: 0) + 1
            persistence.execute {
                try {
                    TaskResultStore(context).save(result)
                } catch (error: Exception) {
                    Log.w(TAG, "cannot save task result: ${error.javaClass.simpleName}")
                    _state.update { state ->
                        if (state.result?.taskId != result.taskId) state else state.copy(
                            result = state.result?.copy(historyStatus = "partial", historyError = "result_file_write_failed"))
                    }
                } finally {
                    synchronized(control) {
                        val remaining = (pendingHistorySaves[result.taskId] ?: 1) - 1
                        if (remaining <= 0) pendingHistorySaves.remove(result.taskId)
                        else pendingHistorySaves[result.taskId] = remaining
                    }
                }
            }
            ResultSpeaker.speak(context, result, AppSettings(context).speakResults)
        }
    }

    private fun reply(status: String, answer: String = "") = JSONObject()
        .put("status", status).put("answer", answer).toString()
    const val QUESTION_TIMEOUT = "追问超过 5 分钟未回答，已暂停"
    private const val LOGIN_EXPIRED_MESSAGE = "登录已过期，请重新登录"
}
