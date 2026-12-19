package com.seetouch.app.overlay

import android.accessibilityservice.AccessibilityService
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowInsets
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.doOnLayout
import com.seetouch.app.R
import com.seetouch.app.settings.AppSettings
import com.seetouch.app.task.TaskController
import com.seetouch.app.task.TaskExecutionService
import com.seetouch.app.task.TaskUiState
import com.seetouch.app.ui.MainActivity
import com.seetouch.app.ui.VoiceReplyActivity
import org.json.JSONObject
import kotlin.math.abs

/** Idle entry point; a task launched here preserves the current application as its initial screen. */
class FloatingTaskEntry(private val service: AccessibilityService) {
    private val handler = Handler(Looper.getMainLooper())
    private val wm = service.getSystemService(WindowManager::class.java)
    private val visibility = OverlayVisibility()
    private val settings = AppSettings(service)
    private val accent = Color.rgb(112, 231, 201)
    private val surface = Color.rgb(25, 28, 38)
    private val surfaceRaised = Color.rgb(38, 42, 55)
    private var added = false
    private var entryFailureNoticeAt = 0L
    private var closed = false
    private var expanded = false
    private var starting = false
    private var voiceActive = false
    private var sessionId = 0L
    private var imeBottom = 0
    private var lastState = TaskUiState()

    private val input = EditText(service).apply {
        hint = "描述你想让手机完成的任务"
        setTextColor(Color.WHITE)
        setHintTextColor(Color.rgb(166, 171, 187))
        textSize = 15f
        gravity = Gravity.TOP or Gravity.START
        minLines = 2
        maxLines = 4
        minHeight = dp(72)
        setPadding(dp(16), dp(13), dp(16), dp(13))
        background = roundedBackground(surfaceRaised, 16, Color.argb(130, 104, 112, 137))
    }
    private val message = TextView(service).apply {
        setTextColor(Color.rgb(255, 190, 110))
        textSize = 12f
        setPadding(dp(4), dp(8), dp(4), 0)
        visibility = View.GONE
    }
    private val ball = ImageButton(service).apply {
        setImageResource(R.drawable.seetouch_orb)
        scaleType = ImageView.ScaleType.CENTER_CROP
        setPadding(0, 0, 0, 0)
        background = roundedBackground(Color.TRANSPARENT, 28)
        elevation = dp(8).toFloat()
        setOnClickListener { toggleExpanded() }
        contentDescription = "SeeTouch 悬浮球，点击输入任务，拖动移动"
    }
    private val headerLabels = LinearLayout(service).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER_VERTICAL
        setPadding(dp(10), 0, dp(4), 0)
        addView(TextView(service).apply {
            text = "SeeTouch"
            textSize = 15f
            setTextColor(Color.WHITE)
            setTypeface(null, Typeface.BOLD)
        })
        addView(TextView(service).apply {
            text = "从当前页面发起任务"
            textSize = 11f
            setTextColor(Color.rgb(166, 171, 187))
        })
    }
    private val collapseButton = iconButton(
        R.drawable.ic_overlay_collapse,
        "收起悬浮窗",
    ) { collapsePanel() }
    private val closeButton = iconButton(
        R.drawable.ic_overlay_close,
        "关闭悬浮球",
    ) { disableFloatingEntry() }
    private val header = LinearLayout(service).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        addView(ball, LinearLayout.LayoutParams(dp(52), dp(52)))
        addView(headerLabels, LinearLayout.LayoutParams(0, dp(52), 1f))
        addView(collapseButton, LinearLayout.LayoutParams(dp(48), dp(48)))
        addView(closeButton, LinearLayout.LayoutParams(dp(48), dp(48)))
    }
    private val voiceButton = actionButton("语音输入", R.drawable.ic_overlay_mic, primary = false) {
        beginVoice()
    }
    private val startButton = actionButton("开始任务", iconRes = null, primary = true) {
        startTask()
    }
    private val actions = LinearLayout(service).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        addView(voiceButton, LinearLayout.LayoutParams(dp(108), dp(50)).apply {
            marginEnd = dp(10)
        })
        addView(startButton, LinearLayout.LayoutParams(0, dp(50), 1f))
    }
    private val panel = LinearLayout(service).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(8), dp(6), dp(8), dp(8))
        addView(input, LinearLayout.LayoutParams(-1, -2))
        addView(message, LinearLayout.LayoutParams(-1, -2))
        addView(actions, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
    }
    private val root = LinearLayout(service).apply {
        orientation = LinearLayout.VERTICAL
        clipChildren = false
        clipToPadding = false
        addView(header, LinearLayout.LayoutParams(-1, dp(52)))
        addView(panel, LinearLayout.LayoutParams(-1, -2))
    }
    private val params = WindowManager.LayoutParams(
        dp(56),
        -2,
        WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
        WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
        PixelFormat.TRANSLUCENT,
    ).apply {
        gravity = Gravity.TOP or Gravity.LEFT
        x = 0
        y = dp(240)
        setTitle("SeeTouch task entry")
        setFitInsetsTypes(0)
    }

    init {
        installDrag()
        root.setOnApplyWindowInsetsListener { _, insets ->
            val bottom = insets.getInsets(WindowInsets.Type.ime()).bottom
            if (imeBottom != bottom) {
                imeBottom = bottom
                handler.post { position(false) }
            }
            insets
        }
    }

    fun render(state: TaskUiState) {
        lastState = state
        if (closed) return
        if (state.workerActive) {
            starting = false
            expanded = false
            hideKeyboard()
        }
        visibility.requested = settings.floatingEntryEnabled && !state.workerActive && !starting && !voiceActive
        if (!visibility.requested) {
            hide()
            return
        }

        val childVisibility = if (expanded) View.VISIBLE else View.GONE
        panel.visibility = childVisibility
        headerLabels.visibility = childVisibility
        collapseButton.visibility = childVisibility
        closeButton.visibility = childVisibility
        val inset = if (expanded) dp(8) else 0
        root.setPadding(inset, inset, inset, inset)
        root.background = if (expanded) {
            roundedBackground(surface, 24, Color.argb(100, 123, 132, 161))
        } else {
            roundedBackground(Color.TRANSPARENT, 28)
        }
        params.width = dp(if (expanded) 320 else 56)
        params.flags = if (expanded) {
            params.flags and WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE.inv()
        } else {
            params.flags or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
        }

        position(false)
        if (!visibility.visible) {
            hide()
            return
        }
        val wasAdded = added
        if (!added) {
            if (runCatching { wm.addView(root, params) }.isSuccess) added = true
            else {
                notifyEntryUnavailable()
                return
            }
        }
        applyVisibility()
        if (expanded && wasAdded) animatePanelIn()
        root.doOnLayout { position(false) }
    }

    /** addView 失败不能静默：提示用户，并在下次 render 时自动重试。 */
    private fun notifyEntryUnavailable() {
        val now = SystemClock.uptimeMillis()
        if (now - entryFailureNoticeAt < 10_000L) return
        entryFailureNoticeAt = now
        Log.w("FloatingTaskEntry", "addView failed: floating entry unavailable")
        runCatching {
            Toast.makeText(service, "悬浮球无法显示：请到权限中心重新开启无障碍服务后重试。", Toast.LENGTH_LONG).show()
        }
    }

    fun acceptsVoice(id: Long): Boolean = expanded && id == sessionId && !lastState.workerActive

    fun voiceDraft(id: Long, text: String?) {
        if (!acceptsVoice(id)) return
        voiceActive = false
        text?.let {
            input.setText(it)
            input.setSelection(input.text.length)
        }
        clearMessage()
        render(lastState)
    }

    private fun toggleExpanded() {
        if (expanded) {
            collapsePanel()
        } else {
            expanded = true
            sessionId++
            clearMessage()
            render(lastState)
        }
    }

    private fun collapsePanel() {
        hideKeyboard()
        expanded = false
        render(lastState)
    }

    private fun disableFloatingEntry() {
        hideKeyboard()
        root.animate().cancel()
        root.animate()
            .alpha(0f)
            .scaleX(0.92f)
            .scaleY(0.92f)
            .setDuration(140L)
            .withEndAction {
                settings.floatingEntryEnabled = false
                expanded = false
                root.alpha = 1f
                root.scaleX = 1f
                root.scaleY = 1f
                render(lastState)
                Toast.makeText(service, "悬浮球已关闭，可在 SeeTouch 设置中重新开启", Toast.LENGTH_SHORT).show()
            }
            .start()
    }

    private fun animatePanelIn() {
        panel.animate().cancel()
        panel.alpha = 0f
        panel.translationY = -dp(6).toFloat()
        panel.animate().alpha(1f).translationY(0f).setDuration(180L).start()
    }

    private fun beginVoice() {
        voiceActive = true
        clearMessage()
        hideKeyboard()
        render(lastState)
        runCatching {
            service.startActivity(
                Intent(service, VoiceReplyActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    .putExtra(VoiceReplyActivity.ENTRY_ID, sessionId),
            )
        }.onFailure {
            voiceActive = false
            showMessage("无法启动系统语音输入，请输入文字")
            render(lastState)
        }
    }

    private fun startTask() {
        val command = input.text.toString().trim()
        val error = when {
            command.isEmpty() || command.length > 500 -> "请输入 1–500 字的任务"
            TaskController.isRunning -> "请先结束当前任务"
            else -> settings.connectionError()
        }
        if (error != null) {
            showMessage(error)
            return
        }
        clearMessage()
        val config = JSONObject(settings.toTaskConfigJson()).put("start_from_current", true).toString()
        starting = true
        expanded = false
        hideKeyboard()
        render(lastState)
        MainActivity.hideIfVisible()
        VoiceReplyActivity.closeForResume()
        handler.postDelayed({
            runCatching { TaskExecutionService.start(service, command, config) }.onFailure {
                starting = false
                expanded = true
                showMessage("任务未能启动，请回到应用重试")
                render(lastState)
            }
        }, 250)
    }

    /** Called on main: remove the actual window, including its touch surface. */
    fun suppressForOperation(): Boolean {
        visibility.beginOperation()
        return runCatching {
            if (added) {
                wm.removeViewImmediate(root)
                added = false
            }
        }.isSuccess
    }

    fun restoreAfterOperation() {
        visibility.endOperation()
        render(lastState)
    }

    fun close() {
        closed = true
        hideKeyboard()
        hide()
    }

    private fun hide() {
        if (added) {
            runCatching { wm.removeViewImmediate(root) }
            added = false
        }
    }

    private fun applyVisibility() {
        root.visibility = if (!closed && visibility.visible) View.VISIBLE else View.GONE
    }

    private fun hideKeyboard() {
        service.getSystemService(InputMethodManager::class.java)
            .hideSoftInputFromWindow(root.windowToken, 0)
        input.clearFocus()
    }

    private fun showMessage(text: String) {
        message.text = text
        message.visibility = View.VISIBLE
    }

    private fun clearMessage() {
        message.text = ""
        message.visibility = View.GONE
    }

    private fun position(snap: Boolean) {
        val metrics = wm.currentWindowMetrics
        val bars = metrics.windowInsets.getInsetsIgnoringVisibility(
            WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout(),
        )
        val left = bars.left
        val right = metrics.bounds.width() - bars.right
        params.width = minOf(params.width, (right - left).coerceAtLeast(1))
        val bottom = metrics.bounds.height() - maxOf(bars.bottom, imeBottom)
        if (snap) {
            params.x = if (params.x + params.width / 2 < metrics.bounds.width() / 2) {
                left
            } else {
                right - params.width
            }
        }
        params.x = params.x.coerceIn(left, (right - params.width).coerceAtLeast(left))
        params.y = params.y.coerceIn(
            bars.top,
            (bottom - root.height.coerceAtLeast(dp(56))).coerceAtLeast(bars.top),
        )
        if (added) runCatching { wm.updateViewLayout(root, params) }
    }

    private fun installDrag() {
        var x = 0f
        var y = 0f
        var startX = 0
        var startY = 0
        var dragged = false
        val slop = ViewConfiguration.get(service).scaledTouchSlop
        ball.setOnTouchListener { view, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    x = event.rawX
                    y = event.rawY
                    startX = params.x
                    startY = params.y
                    dragged = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    if (abs(event.rawX - x) > slop || abs(event.rawY - y) > slop) dragged = true
                    if (dragged) {
                        params.x = startX + (event.rawX - x).toInt()
                        params.y = startY + (event.rawY - y).toInt()
                        position(false)
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (dragged) position(true) else view.performClick()
                    true
                }
                else -> true
            }
        }
    }

    private fun iconButton(iconRes: Int, description: String, action: () -> Unit) =
        ImageButton(service).apply {
            setImageResource(iconRes)
            imageTintList = ColorStateList.valueOf(Color.rgb(207, 211, 224))
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = rippleBackground(Color.TRANSPARENT, 24, Color.argb(45, 255, 255, 255))
            minimumWidth = dp(48)
            minimumHeight = dp(48)
            contentDescription = description
            setOnClickListener { action() }
        }

    private fun actionButton(
        caption: String,
        iconRes: Int?,
        primary: Boolean,
        action: () -> Unit,
    ) = Button(service).apply {
        text = caption
        textSize = 14f
        isAllCaps = false
        minHeight = dp(48)
        minimumHeight = dp(48)
        setPadding(dp(14), 0, dp(14), 0)
        setTextColor(if (primary) Color.rgb(15, 35, 32) else accent)
        setTypeface(null, Typeface.BOLD)
        iconRes?.let {
            setCompoundDrawablesWithIntrinsicBounds(it, 0, 0, 0)
            compoundDrawablePadding = dp(6)
            compoundDrawables.firstOrNull()?.setTint(accent)
        }
        background = rippleBackground(
            if (primary) accent else Color.argb(28, 112, 231, 201),
            15,
            if (primary) Color.argb(55, 0, 0, 0) else Color.argb(45, 112, 231, 201),
            if (primary) null else Color.argb(130, 112, 231, 201),
        )
        setOnClickListener { action() }
    }

    private fun roundedBackground(color: Int, radiusDp: Int, stroke: Int? = null) =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(radiusDp).toFloat()
            stroke?.let { setStroke(dp(1), it) }
        }

    private fun rippleBackground(color: Int, radiusDp: Int, ripple: Int, stroke: Int? = null) =
        RippleDrawable(
            ColorStateList.valueOf(ripple),
            roundedBackground(color, radiusDp, stroke),
            roundedBackground(Color.WHITE, radiusDp),
        )

    private fun dp(value: Int) = (value * service.resources.displayMetrics.density).toInt()
}
