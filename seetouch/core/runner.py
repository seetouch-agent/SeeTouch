"""主循环 Runner:把 device / reasoner / guard / session 串成闭环。

支持两种消费方式:
  - run(task):连续执行直到任务结束(CLI 用)
  - start(task) + 循环调 step():逐步执行(调试器用)
"""

from __future__ import annotations

import logging
import re
import hashlib
import os
import time
import json
from dataclasses import replace
from inspect import getattr_static
from pathlib import Path
from typing import Any
from collections.abc import Callable
from .app_context import AppTracker, is_desktop_package
from ..safety.policy import SafetyPolicy, DEFAULT_FORBIDDEN_PATTERNS, opens_financial_app, unrequested_force_stop
from ..safety.action_context import (
    DOCUMENTS_UI_PACKAGES,
    blocked_target_label, bulk_context, has_payment_method_heading, payment_method_context, resolve_target,
    only_audience_count_changed, unverified_payment_option,
)
from .control import ExecutionControl, ReobserveRequired, RunStopped, TakeoverUnresolved
from .exceptions import NoFocusedInput
from .outcome import RETRYABLE_API_ERRORS, api_failure_code

from .event_bus import (
    EventBus,
    STEP_EXECUTING,
    STEP_REASONING_DONE,
    STEP_REASONING_STARTED,
    STEP_SCREENSHOT_TAKEN,
)
from ..core.action import (
    ACTION_CLICK,
    ACTION_LONG_PRESS,
    ACTION_COMPLETE,
    ACTION_FAIL,
    ACTION_OPEN,
    ACTION_BACK,
    ACTION_HOME,
    ACTION_ENTER,
    ACTION_SCROLL,
    ACTION_TYPE,
    ACTION_WAIT,
    ACTION_ASK_USER,
    ACTION_TAKE_OVER,
    ACTION_ANSWER,
    Action,
    ActionOutput,
)
from ..device.base import (
    DeviceController,
    DeviceError,
    OpenAppLaunchUnverified,
    OpenAppNeedsVisual,
    OpenAppNotFound,
    OpenAppNotInstalled,
)
from ..harness import (
    DEFAULT_GROUNDING_RADIUS,
    PinnedInputs,
    LoopPolicy,
    Observation,
    ProgressLedger,
    RunBudget,
    StepEntry,
    build_observation,
    ground_action,
    validate_action,
)
from ..harness.settle import (
    DEFAULT_POLL_SECONDS,
    DEFAULT_QUIET_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    SettleOutcome,
    settle_note,
    wait_until_stable,
)
from ..harness.stopwatch import STOPPED_LAPS, keep_laps, stopped_laps_reset
from ..harness.video_results import VideoResults, matches_search, requests_video_note, verified_detail
from ..perception.screen import downscale
from ..reasoning.base import Reasoner
from ..safety.guard import Guard, approval_description_key, assess_action
from ..safety.privacy import requires_credential_takeover, has_explicit_credentials
from ..safety.screen import inspect_screen, ScreenCheckRequired, ScreenSafety, PASSWORD_REASON, UNKNOWN_LIMIT_REASON
from ..safety.privacy import CREDENTIAL_INPUT
from .execution import (
    EFFECT_CHANGED,
    EFFECT_NOT_CHECKED,
    EFFECT_OBSERVED_ACTIONS,
    EFFECT_UNCHANGED,
    EFFECT_UNKNOWN,
    EFFECT_VERIFIED,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_REJECTED,
    STATUS_SKIPPED,
    ActionResult,
    evaluate_effect,
    open_result,
    unchanged_note,
)
from .popups import detect_popup, popup_hint, should_auto_dismiss, splash_countdown_seconds, task_targets_popup
from .session import CheckpointWriteError, RunResult, Session, StepResult
from .task import Task
from .exceptions import VLMAPIError
from .recovery import (
    RecoveryPolicy, RecoveryRequired, TargetAppRecoveryFailed, DeviceFailure,
    classify_device_failure, detect_target_app_failure, load_resume_checkpoint, model_failure,
)
from ..memory import MemoryStore
from ..memory.learning import finish_learning, memory_prompt


logger = logging.getLogger(__name__)

APP_LAUNCH_WAIT_SECONDS = 18.0
APP_LAUNCH_POLL_SECONDS = 0.25


def _takeover_unresolved_reason(unresolved: TakeoverUnresolved) -> str:
    return (f"连续 {unresolved.count} 次接管后屏幕仍未恢复"
            f"（{unresolved.reason or unresolved.status}），已停止自动操作。")


class Runner:
    """单任务执行器。

    单步流程:
        1. 截屏 + 落盘
        2. Reasoner 预测 -> ActionOutput
        3. Guard 检查是否敏感动作,需要的话向用户确认
        4. 执行动作(COMPLETE 直接结束)
        5. 记录到 Session
        6. 检查终止条件:任务完成 / 用户拒绝 / 连续失败 / 步数耗尽

    支持两种使用模式:
        - run(task):自动消费全部步骤,返回 RunResult
        - start(task) + 循环 step():逐步执行,每步返回 StepResult
    """

    def __init__(
        self,
        device: DeviceController,
        reasoner: Reasoner,
        guard: Guard | None = None,
        runs_dir: Path | str = "runs",
        max_consecutive_failures: int = 2,
        max_consecutive_identical_actions: int = 3,
        max_open_misses: int = 3,
        event_bus: EventBus | None = None,
        action_settle_seconds: float = 1.0,
        adaptive_settle: bool | None = None,
        settle_quiet_seconds: float = DEFAULT_QUIET_SECONDS,
        settle_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        settle_poll_seconds: float = DEFAULT_POLL_SECONDS,
        control: ExecutionControl | None = None,
        interaction: Callable[[dict], dict] | None = None,
        memory_store: MemoryStore | None = None,
        task_timeout_seconds: float | None = None,
        max_model_retries: int = 3,
        model_retry_backoff_seconds: float = 1.0,
        max_idle_steps: int = 5,
        enable_click_grounding: bool = True,
        click_grounding_radius: float = DEFAULT_GROUNDING_RADIUS,
        max_tokens: int | None = None,
        validate_effects: bool = True,
        handle_popups: bool = True,
        max_popup_dismissals: int = 2,
        track_apps: bool = True,
        recovery_policy: RecoveryPolicy | None = None,
        max_takeovers_per_step: int = 3,
    ):
        self.device = device
        self.reasoner = reasoner
        self.guard = guard or Guard()
        self.runs_dir = Path(runs_dir)
        self.max_consecutive_failures = max_consecutive_failures
        self.max_consecutive_identical_actions = max_consecutive_identical_actions
        self.max_open_misses = max_open_misses
        self._event_bus = event_bus
        self.action_settle_seconds = action_settle_seconds
        if adaptive_settle is None:
            adaptive_env = os.environ.get("SEETOUCH_ADAPTIVE_SETTLE")
            if adaptive_env is not None:
                adaptive_settle = adaptive_env.strip() != "0"
            else:
                # 兼容旧旋钮:显式设置固定等待秒数时沿用固定等待;
                # 只有完全没配置时才启用自适应。
                adaptive_settle = "SEETOUCH_ACTION_SETTLE_SECONDS" not in os.environ
        self.adaptive_settle = adaptive_settle
        self.settle_quiet_seconds = settle_quiet_seconds
        self.settle_timeout_seconds = settle_timeout_seconds
        self.settle_poll_seconds = settle_poll_seconds
        self.control = control
        self.interaction = interaction
        bind = getattr(type(device), "bind_control", None)
        if callable(bind):
            device.bind_control(control)
        self.memory_store = memory_store
        if task_timeout_seconds is not None and task_timeout_seconds <= 0:
            raise ValueError("task_timeout_seconds must be positive or None")
        if max_model_retries < 0:
            raise ValueError("max_model_retries must be >= 0")
        if model_retry_backoff_seconds < 0:
            raise ValueError("model_retry_backoff_seconds must be >= 0")
        if max_popup_dismissals < 0:
            raise ValueError("max_popup_dismissals must be >= 0")
        if max_takeovers_per_step < 1:
            raise ValueError("max_takeovers_per_step must be >= 1")
        if max_tokens is not None and max_tokens <= 0:
            raise ValueError("max_tokens must be positive or None")
        self.task_timeout_seconds = task_timeout_seconds
        self.max_model_retries = max_model_retries
        self.model_retry_backoff_seconds = model_retry_backoff_seconds
        self.max_idle_steps = max_idle_steps
        self.enable_click_grounding = enable_click_grounding
        self.click_grounding_radius = click_grounding_radius
        self.validate_effects = validate_effects
        self.handle_popups = handle_popups
        self.max_popup_dismissals = max_popup_dismissals
        self.max_takeovers_per_step = max_takeovers_per_step
        self._takeover_signature: tuple[str, str] | None = None
        self._takeover_streak = 0
        self.track_apps = track_apps
        self.recovery_policy = recovery_policy or RecoveryPolicy()
        self._interaction_context: list[str] = []
        self._pinned_inputs = PinnedInputs()

        # harness 组件：观测 / 账本 / 预算 / 策略（见 seetouch.harness）
        self._observation: Observation | None = None
        self._ledger = ProgressLedger()
        self._budget = RunBudget(max_steps=None, max_seconds=task_timeout_seconds, max_tokens=max_tokens)
        self._policy = LoopPolicy(max_idle_steps=max_idle_steps)
        self._last_hint_code: str | None = None

        # 运行状态(start() 初始化,step() 推进)
        self._session: Session | None = None
        self._task: Task | None = None
        self._current_step: int = 0
        self._finished: bool = True
        self._pending_visual_request: str | None = None
        self._visual_baseline_app: str | None = None
        self._open_miss_count = 0
        self._deadline: float | None = None
        self._last_screen_signature: str | None = None
        self._no_change_streak = 0
        self._completion_rejections = 0
        self._popup_attempts: dict[str, int] = {}
        # 推理期间屏幕几何连续变化的次数;超过上限按设备不稳定处理。
        self._geometry_reobserves = 0
        self._app_tracker: AppTracker | None = None
        self._target_app: str | None = None
        self._target_reopens: set[str] = set()
        self._start_policy_denial = None
        self._recovery_context: list[str] = []
        self._uncertain_action: str | None = None
        self._unknown_pause_pending = False
        self._repeat_blocked = False
        self._prediction_attempts = 0

    # ======================== 公开 API ========================

    def start(self, task: Task, *, resume_from: str | None = None) -> None:
        """初始化一次任务执行。后续通过 step() 逐步推进。"""
        checkpoint = load_resume_checkpoint(self.runs_dir, resume_from) if resume_from else None
        if checkpoint:
            if task.task_id == checkpoint.task_id:
                raise ValueError("Resume requires a new task identifier and execution epoch")
            task = replace(task, instruction=task.instruction or checkpoint.instruction,
                           max_steps=checkpoint.max_steps)
        self._task = task
        # Reuse E's policy contract; narrow the bulk default to prohibited promotion,
        # so ordinary selected-recipient notices can still request confirmation.
        self._safety_policy = SafetyPolicy(forbidden_patterns=DEFAULT_FORBIDDEN_PATTERNS[:2] + (
            r"(?:通讯录.{0,12}(?:所有|全部)|群发|全体).{0,30}(?:推广|广告)",))
        self._approved_open_target = None
        self._expected_open_target = None
        self._unexpected_foreground: str | None = None
        self._unexpected_anchor: str | None = None
        self._credential_instruction_pending = has_explicit_credentials(task.instruction)
        self._pending_screen_check = None
        self._pending_screen_was_handled = False
        self._unverified_screen_streak = 0
        self._takeover_signature = None
        self._takeover_streak = 0
        config = getattr(self.reasoner, "_config", None)
        model_id = getattr(config, "model_id", None)
        if not isinstance(model_id, str):
            model_id = None
        self._session = Session(
            task,
            base_dir=self.runs_dir,
            metadata={
                "reasoner": type(self.reasoner).__name__,
                "model_id": model_id,
            },
        )
        api_key = getattr(config, "api_key", None)
        if isinstance(api_key, str):
            self._session.privacy.remember(api_key)
        task = self._session.task
        self._task = task
        self._interaction_context = []
        self._recovery_context = []
        self._uncertain_action = None
        self._unknown_pause_pending = False
        self._repeat_blocked = False
        self._pinned_inputs.clear()
        self._video_results: VideoResults | None = None
        self._video_opened = ""
        self._video_full_title = ""
        self._video_click_id = ""
        self._video_invalid = False
        self._video_waits = 0
        self._video_intro_used = False
        self._video_origin = None
        self._video_click_revision = None
        if self.control:
            self.control.event_sink = self._record_control_event
        self._current_step = 0
        if checkpoint:
            self._session.restore_context(checkpoint)
            self._current_step = max((record.step for record in self._session.history), default=0)
            for event in checkpoint.events:
                if event.get("type") == "ranked_video_restored":
                    self._video_results = VideoResults.restore(event)
                    self._video_opened = event.get("first", "")
                    self._video_click_id = event.get("click_id", "")
                    self._video_full_title = event.get("title", "") if self._video_click_id else ""
                    self._video_invalid = not bool(self._video_results and self._video_click_id and self._video_full_title)
                if event.get("type") == "video_result_observation":
                    self._video_results = VideoResults.restore(event)
                    self._video_opened = self._video_full_title = ""
                    self._video_click_id = ""
                if event.get("type") == "ranked_video_open" and isinstance(event.get("list_title"), str):
                    self._video_opened = event["list_title"]
                    self._video_full_title = ""
                    self._video_click_id = event.get("click_id", "")
                    self._video_invalid = not self._video_click_id
                if event.get("type") == "ranked_video_invalidated":
                    self._video_click_id = self._video_full_title = ""
                    self._video_invalid = True
                if (event.get("type") == "ranked_video_detail" and self._video_opened
                        and self._video_click_id and event.get("click_id") == self._video_click_id
                        and self._video_opened == event.get("list_title") and isinstance(event.get("title"), str)):
                    self._video_full_title = event["title"]
                if event.get("type") == "user_answer" and isinstance(event.get("answer"), str):
                    self._pinned_inputs.add(self._session.privacy.text(
                        f"问题：{event.get('question', '')}\n回答：{event['answer']}"))
            if self._video_opened and not self._video_full_title:
                self._invalidate_video("process_restarted", self._current_step)
            if self._video_results and (self._video_opened or self._video_invalid):
                self._session.record_interaction({"type": "ranked_video_restored", "step": self._current_step,
                    "cards": list(self._video_results.cards), "first": self._video_results.first,
                    "click_id": self._video_click_id, "title": self._video_full_title})
            self._recovery_context.append(self._session.privacy.text(
                f"进程恢复：原任务中断原因：{checkpoint.reason or checkpoint.status}。"
                "历史步骤仅作为上下文，旧预测和旧批准均已失效；先观察当前界面再决定。"
                + (f" 中断时{checkpoint.inflight.get('action_type', '设备操作')}已开始派发，结果不确定；"
                   "必须先核对当前结果，不得直接重复该操作。" if checkpoint.inflight else "")
            ))
        self._finished = False
        self._pending_visual_request = None
        self._visual_baseline_app = None
        self._open_miss_count = 0
        self._last_screen_signature = None
        self._no_change_streak = 0
        self._completion_rejections = 0
        self._popup_attempts = {}
        self._app_tracker = (
            AppTracker(label_for=self._safe_app_label) if self.track_apps else None
        )
        self._deadline = (
            time.monotonic() + self.task_timeout_seconds
            if self.task_timeout_seconds is not None else None
        )
        self._observation = None
        self._step_trace_flags = {"ui_nodes_read": False, "node_assist_used": False}
        self._ledger.reset()
        self._budget.start()
        if checkpoint:
            self._budget.consume_tokens(self._session._tokens_in + self._session._tokens_out)
        self._last_hint_code = None
        self._target_app = checkpoint.target_package if checkpoint else None
        self._target_reopens = set(checkpoint.target_reopens) if checkpoint else set()
        self.recovery_policy.reset()
        policy = getattr(self.guard, "policy", None)
        self._start_policy_denial = policy.check_task(task.instruction) if policy else None
        # Guard decisions are current-action decisions, never restart authority.
        self.guard.last_decision = {}
        if self.memory_store:
            try:
                memories = self.memory_store.retrieve(task.instruction)
                self._session.used_memory_ids = [m["id"] for m in memories]
                self._session.record_interaction({"type": "memory_loaded", "step": 0,
                                                  "memory_ids": self._session.used_memory_ids})
            except (OSError, ValueError, KeyError, TypeError):
                logger.warning("local memory unavailable; continuing without memory")
        try:
            # Android navigates HOME immediately after start() returns. The
            # initial/restored epoch must be durable before that external call.
            self._session.require_checkpoint("initialization")
        except CheckpointWriteError:
            self._session.mark_aborted("checkpoint_write_failed")
            self._session.summarize()
            self._finished = True
            raise
        logger.info(
            "start task: id=%s instruction=%r runs_dir=%s",
            task.task_id, task.instruction, self._session.dir,
        )

    def step(self) -> StepResult:
        """执行单步:截图 → 推理 → 执行 → 记录 → 返回结果。

        调用方根据 StepResult.terminal 判断任务是否结束。
        必须先调用 start() 再调用 step()。

        Raises:
            RuntimeError: 未调用 start() 或任务已结束时调用
        """
        if self._session is None or self._task is None:
            raise RuntimeError("must call start() before step()")
        if self._finished:
            raise RuntimeError("task already finished, call start() to begin a new task")
        self._step_trace_flags = {"ui_nodes_read": False, "node_assist_used": False}

        if self._start_policy_denial is not None and not self._start_policy_denial.allowed:
            return self._failure_result(self._current_step + 1, self._start_policy_denial.code,
                                        self._start_policy_denial.reason)

        if self._deadline is not None and time.monotonic() >= self._deadline:
            return self._timeout_result(self._current_step + 1)
        decision = self._safety_policy.check_task(self._task.instruction)
        if not decision.allowed:
            return self._stopped_result(self._current_step + 1, decision.code)
        self._current_step += 1
        step = self._current_step
        attempt = 0
        recovery_pending: DeviceFailure | None = None
        while True:
            if self._unverified_screen_streak >= 3:
                return self._failure_result(step, "screen_safety_unavailable", UNKNOWN_LIMIT_REASON)
            if step > self._task.max_steps:
                return self._failure_result(self._current_step - 1, "max_steps_reached", record_step=False)
            if self._budget.exhausted(step) == "token_budget":
                return self._failure_result(step, "token_budget", record_step=False)
            if self._deadline is not None and time.monotonic() >= self._deadline:
                return self._timeout_result(step)
            try:
                if recovery_pending is not None:
                    failure, recovery_pending = recovery_pending, None
                    self._recover_failure(failure)
                revision = self._checkpoint()
                self._check_takeover(check_nodes=True)
                result = self._step_once(step, revision, attempt)
                self._unverified_screen_streak = 0
                self._takeover_signature = None
                self._takeover_streak = 0
                result = self._finish_checkpoint_failure(result)
                if result.terminal and self.memory_store:
                    try:
                        finish_learning(self.memory_store, self._session, result.action)
                    except (OSError, ValueError, KeyError, TypeError):
                        self._session.learning_status = "error"
                        logger.warning("experience save failed; task result preserved")
                return result
            except ScreenCheckRequired as exc:
                try:
                    self._request_screen_takeover(exc.check.reason, exc.check.status)
                except RecoveryRequired as recovery:
                    if self._session.checkpoint_failed:
                        return self._checkpoint_failure_result(step, CheckpointWriteError("after_dispatch"))
                    reserved = self._reserve_recovery_step(step, recovery.failure)
                    if self._session.checkpoint_failed:
                        return self._checkpoint_failure_result(step, CheckpointWriteError("after_dispatch"))
                    step = reserved
                    recovery_pending = recovery.failure
                    attempt += 1
                except ReobserveRequired:
                    attempt += 1
                except TakeoverUnresolved as unresolved:
                    return self._failure_result(step, "screen_safety_unresolved",
                                                _takeover_unresolved_reason(unresolved))
                except RunStopped:
                    return self._stopped_result(step)
                except InteractionUnavailable:
                    return self._stopped_result(step, "interaction_unavailable")
                except CheckpointWriteError as failure:
                    return self._checkpoint_failure_result(step, failure)
            except CheckpointWriteError as exc:
                return self._checkpoint_failure_result(step, exc)
            except RecoveryRequired as exc:
                if self._session.checkpoint_failed:
                    return self._checkpoint_failure_result(step, CheckpointWriteError("after_dispatch"))
                reserved = self._reserve_recovery_step(step, exc.failure)
                if self._session.checkpoint_failed:
                    return self._checkpoint_failure_result(step, CheckpointWriteError("after_dispatch"))
                step = reserved
                recovery_pending = exc.failure
                attempt += 1
            except TargetAppRecoveryFailed as exc:
                return self._failure_result(step, exc.code, str(exc))
            except ReobserveRequired:
                attempt += 1
            except TakeoverUnresolved as unresolved:
                return self._failure_result(step, "screen_safety_unresolved",
                                            _takeover_unresolved_reason(unresolved))
            except RunStopped:
                return self._stopped_result(step)
            except InteractionUnavailable:
                return self._stopped_result(step, "interaction_unavailable")

    def _step_once(self, step: int, revision: int | None, attempt: int) -> StepResult:
        with self._session.privacy.logs():
            return self._step_once_impl(step, revision, attempt)

    def _step_once_impl(self, step: int, revision: int | None, attempt: int) -> StepResult:
        task = self._task
        session = self._session
        assert task is not None and session is not None
        session.phase_timings = {}
        self._step_trace_flags = {"ui_nodes_read": False, "node_assist_used": False}
        observation_started = time.perf_counter()

        # 1. 应用上下文 + 观察 UI + 弹窗处理 + 截屏
        # 先记录前台应用,再处理弹窗,最后截图,保证模型看到的是当前应用的最终界面。
        self._checkpoint(revision)
        app_note = self._observe_app(session, step)
        app_label = self._current_app_label()
        ui_context = self._read_ui_context()
        app_error = detect_target_app_failure(ui_context)
        if app_error:
            raise RecoveryRequired(classify_device_failure(DeviceError("Target application state", code=app_error)))
        popup_note = ""
        handle_countdown = self.handle_popups and not task_targets_popup(task.instruction)
        def countdown(context: str) -> int | None:
            if handle_countdown and 'id="count_down"' in context:
                return splash_countdown_seconds(context, self._safe_current_app())
            return None

        timer = countdown(ui_context)
        if timer is None and self.handle_popups and self._no_change_streak < min(
            self.max_idle_steps, self.max_consecutive_identical_actions
        ):
            popup_note, ui_context = self._handle_popup(
                task, session, step, ui_context, revision
            )
        # A popup may reveal a credential screen or transfer control to the user.
        # Revalidate before capture rather than waiting until after the image exists.
        self._checkpoint(revision)
        self._check_takeover(check_nodes=True)
        # Bind the original observation, before showing any approval overlay. Older adapters use the UI comparison.
        home_probe = getattr(self.device, "home_window_token", None) if (
            getattr_static(self.device, "open_from_home", None) is not None) else None
        home_source = self._safe_current_app() if callable(home_probe) else None
        home_token = home_probe(home_source) if home_source else None
        screenshot_started = time.perf_counter()
        try:
            screenshot = self.device.screenshot()
        except (ScreenCheckRequired, RunStopped, ReobserveRequired):
            raise
        except Exception as exc:
            self._checkpoint(revision)
            if self._can_recover:
                raise RecoveryRequired(classify_device_failure(exc, "capture")) from None
            logger.error("screenshot failed: %s", exc)
            session.mark_aborted(f"screenshot_failed: {exc}")
            self._finished = True
            # 创建一个空白图片占位
            from PIL import Image as _Image
            screenshot = _Image.new("RGB", (1080, 1920), (0, 0, 0))
            return StepResult(
                step=step, screenshot=screenshot, screenshot_path=None,
                prompt_text="", raw_output="", reasoning_content="",
                action=Action(type=ACTION_WAIT),
                screen_summary="", action_summary=f"截图失败: {exc}",
                execution_success=False, notes=[f"screenshot_failed: {exc}"],
                usage=None, reasoning_time=0.0, execution_time=0.0,
                terminal=True, terminal_reason=f"screenshot_failed: {exc}",
            )

        self.recovery_policy.reset("screenshot_failed")
        self.recovery_policy.reset("device_disconnected")

        session.phase_timings["screenshot"] = time.perf_counter() - screenshot_started
        # 降分辨率:上传给 VLM、落盘日志统一用这张 720P 图。坐标走归一化,
        # 设备层用真实分辨率换算像素,缩放不影响点击精度,只省带宽与磁盘。
        self._checkpoint(revision)
        self._check_takeover(check_nodes=True)
        # 缩放前的原始尺寸:节点 bounds 是像素坐标,必须按它归一化。
        raw_size = screenshot.size
        screenshot = downscale(screenshot)
        screenshot_path = session.save_screenshot(step, screenshot, attempt)
        # 一帧观测：结构节点 + 签名。prompt、trace、点击校准共用这一份数据。
        # 弹窗已在截图前处理；设备提供结构化节点时用它覆盖文本树，没有时复用
        # 本步已读到的 ui_context，避免同一步重复读取界面。
        pending_video = bool(self._video_opened and not self._video_full_title and not self._video_invalid)
        real_video_app = self._safe_current_app() if pending_video or self._target_app == "tv.danmaku.bili" else None
        source_app = real_video_app == "tv.danmaku.bili" and not self._unexpected_foreground
        copy_title = requests_video_note(task.instruction)
        window_probe = getattr(self.device, "bili_window_marker", None) if source_app and copy_title else None
        window_before = window_probe() if callable(window_probe) else None
        if pending_video and (not source_app or revision != self._video_click_revision):
            self._invalidate_video("foreground_or_control_changed", step)
        self._observation = self._build_observation(screenshot, raw_size)
        window_after = window_probe() if callable(window_probe) else None
        frame_stable = not callable(window_probe) or self.device.bili_window_path(window_before, window_after) == "same"
        results = VideoResults.observe(self._observation) if source_app else None
        detail_path = None
        if source_app:
            # A detail screen can verify the complete title. It does not replace
            # the evidence that established which row ranked first on the list.
            focused = self._observation.focused_node
            editing_query = focused is not None and focused.editable and "search" in focused.resource.lower()
            if editing_query or results is not None:
                next_results = results
                if (not editing_query and results and not results.first
                        and self._video_results and self._video_results.first):
                    next_results = self._video_results
            else:
                next_results = self._video_results
            if pending_video and results is not None:
                self._invalidate_video("source_list_still_visible", step)
            if next_results != self._video_results and not self._video_invalid:
                self._video_results = next_results
                self._video_opened = self._video_full_title = ""
                session.record_interaction({"type": "video_result_observation", "step": step,
                                            "cards": list(next_results.cards) if next_results else [],
                                            "first": next_results.first if next_results else ""})
            if self._video_opened and not self._video_full_title and not self._video_invalid:
                detail = verified_detail(self._observation)
                detail_path = self.device.bili_window_path(self._video_origin, window_after) if callable(window_probe) else None
                if detail_path == "changed":
                    self._invalidate_video("intervening_window", step)
                elif (detail and not results and frame_stable and not self._video_invalid and detail_path in (None, "next")
                      and self._safe_current_app() == "tv.danmaku.bili"):
                    self._checkpoint(revision)
                    self._video_full_title = detail
                    session.record_interaction({"type": "ranked_video_detail", "step": step,
                                                "click_id": self._video_click_id,
                                                "window_path": detail_path or "observed_without_native_marker",
                                                "list_title": self._video_opened, "title": detail})
        # FR-EXE-09：记录本步是否读到结构化节点；node_assist_used 在落点校准后确定。
        ui_nodes_read = self._observation.has_nodes
        node_assist_used = False
        self._step_trace_flags["ui_nodes_read"] = ui_nodes_read
        ui_context = session.privacy.text(self._observation.render() or ui_context)
        home_observation_matched = home_token and home_probe(home_source) == home_token
        if timer is None:
            timer = countdown(ui_context)
        lap_reset = stopped_laps_reset(self._target_app, self._observation)
        unchanged = self._observe_screen_change(screenshot, ui_context)
        session.phase_timings["observation"] = (
            time.perf_counter() - observation_started - session.phase_timings["screenshot"]
        )

        # The first observation establishes a baseline; each additional identical
        # observation proves one completed action left the screen unchanged.
        unchanged_actions = unchanged - 1
        reason = None
        if unchanged_actions >= self.max_consecutive_identical_actions and (
            self._ledger.repeated_streak() >= self.max_consecutive_identical_actions
        ):
            reason = "stuck_loop"
        elif unchanged_actions >= self.max_idle_steps:
            reason = "idle_exhausted"
        if reason:
            session.mark_aborted(reason)
            session.record_interaction({"type": "execution_guard", "step": step, "reason": reason})
            self._finished = True
            return StepResult(
                step=step, screenshot=screenshot, screenshot_path=screenshot_path,
                prompt_text="", raw_output="", reasoning_content="",
                action=Action(type=ACTION_WAIT), screen_summary="", action_summary="执行保护已停止任务",
                execution_success=None, notes=[reason], usage=None,
                reasoning_time=0.0, execution_time=0.0, terminal=True, terminal_reason=reason,
            )

        self._emit(STEP_SCREENSHOT_TAKEN, step=step, screenshot=screenshot)

        # 2. 推理
        self._emit(STEP_REASONING_STARTED, step=step)
        t0 = time.perf_counter()
        self._checkpoint(revision)
        try:
            instruction = task.instruction
            if self._recovery_context:
                instruction += "\n\n恢复上下文：\n" + "\n".join(self._recovery_context[-8:])
            if self.memory_store:
                try:
                    instruction += memory_prompt(self.memory_store, session.used_memory_ids)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            if len(self._pinned_inputs):
                # 用户明确给出的补充：不参与历史压缩，永远原样出现在指令里
                instruction += "\n\n" + self._pinned_inputs.render()
            remaining = max(0, task.max_steps - step + 1)
            instruction += f"\n\n任务进度：已完成 {step - 1} 步，剩余最多 {remaining} 步。"
            if app_note:
                instruction += "\n\n" + app_note
            if lap_reset is not None:
                instruction += "\n\n" + STOPPED_LAPS
            if self._video_results:
                source = "当前 B 站结果页" if results == self._video_results else "之前观察到的 B 站结果页"
                instruction += "\n\n" + source + "。按用户要找的结果类型选择标题。\n" + self._video_results.describe()
            if self._video_full_title:
                instruction += "\n\n已打开选中视频。详情页上的完整标题原文是 " + json.dumps(self._video_full_title, ensure_ascii=False)
            elif copy_title and self._video_results and self._video_results.first:
                instruction += "\n\n先从排在首位的独立视频标题进入详情，读取完整标题。可切换到“简介”查看，搜索列表的文案可能与完整标题不同。"
            if ui_context:
                instruction += (
                    "\n\n系统提供的当前界面控件（坐标是 0-1000 归一化中心；"
                    "点击优先使用对应控件的 center）：\n" + ui_context
                )
            if popup_note:
                instruction += "\n\n" + popup_note
            hint = self._policy.evaluate(
                step=step,
                unchanged_streak=unchanged,
                repeated_streak=self._ledger.repeated_streak(),
            )
            if hint is not None and hint.action in ("nudge", "escalate"):
                self._last_hint_code = hint.code
                hint_text = hint.text
                if hint.code.startswith("unchanged") and session.history:
                    hint_text += f"上一步是 {session.history[-1].action.type}。"
                instruction += "\n\n" + hint_text
            previous_output = None
            for parse_attempt in range(3):
                if timer is not None:
                    # A coordinate on the overlay can become a home-tab tap before inference returns.
                    # WAIT dispatches no gesture and starts a fresh, safety-checked observation.
                    seconds = max(0.5, min(5.0, timer + 0.3))
                    session.record_interaction({"type": "splash_countdown_wait", "step": step,
                                                "seconds": seconds, "click_dispatched": False})
                    out = ActionOutput(Action(ACTION_WAIT, {"seconds": seconds}),
                                       action_summary="等待开屏倒计时结束，再观察当前页面。")
                    break
                retry_instruction = instruction
                if parse_attempt:
                    previous = session.privacy.text((previous_output or "")[:800])
                    retry_instruction += ("\n\n上次响应无法解析。上次原文如下（已截断，供你自查格式）：\n"
                                          f"{previous}\n请只输出一个符合动作协议的 JSON 对象。")
                out = self._predict_with_retry(retry_instruction, screenshot, session, step, revision)
                previous_output = out.raw_output or ""
                if not out.parse_error:
                    break
                if parse_attempt < 2:
                    session.record_interaction({
                        "type": "parse_retry", "step": step, "attempt": parse_attempt + 1,
                    })
            if out.parse_error:
                reasoning_time = time.perf_counter() - t0
                session.record_step(
                    step, out, execution_success=False, notes=["模型响应无法解析"],
                    screenshot_path=screenshot_path, reasoning_time=reasoning_time,
                    ui_context=ui_context, screen_unchanged_streak=unchanged, app=app_label,
                )
                session.mark_aborted("unparsable_response")
                self._finished = True
                return StepResult(
                    step=step, screenshot=screenshot, screenshot_path=screenshot_path,
                    prompt_text="", raw_output=session.privacy.text(out.raw_output),
                    reasoning_content="", action=out.action, screen_summary="",
                    action_summary="模型响应无法解析", execution_success=False,
                    notes=["模型响应无法解析"], usage=out.usage,
                    reasoning_time=reasoning_time, execution_time=0.0,
                    terminal=True, terminal_reason="unparsable_response",
                )
            # 记住本步界面属于当前应用;跨应用切换时带进下一步 prompt
            if source_app and self._video_results and out.action.type == ACTION_OPEN:
                # The destination must inherit observed card membership even when the
                # model has called a recommendation inside an account card a search hit.
                out.screen_summary = self._video_results.describe() + "\n" + out.screen_summary
            self._remember_screen_summary(out.screen_summary)
        except VLMAPIError as exc:
            self._checkpoint(revision)
            if self._can_recover:
                self._pause_recovery(model_failure(api_failure_code(exc)), self._prediction_attempts)
            reason = session.privacy.text(f"reasoning_failed: {api_failure_code(exc)}: {exc}")
            logger.error("%s", reason)
            reasoning_time = time.perf_counter() - t0
            out = ActionOutput(
                action=Action(type=ACTION_WAIT), raw_output=session.privacy.text(str(exc)),
                action_summary="模型调用失败，任务终止",
            )
            session.record_step(
                step, out, usage_already_counted=True, execution_success=False, notes=[reason],
                screenshot_path=screenshot_path, reasoning_time=reasoning_time,
                ui_context=ui_context,
                screen_unchanged_streak=unchanged,
                app=app_label,
                screen_geometry=self._observation_geometry(),
                ui_nodes_read=ui_nodes_read,
            )
            session.mark_aborted(reason)
            self._finished = True
            return StepResult(
                step=step, screenshot=screenshot, screenshot_path=screenshot_path,
                prompt_text="", raw_output=session.privacy.text(str(exc)), reasoning_content="",
                action=out.action, screen_summary="", action_summary=out.action_summary,
                execution_success=False, notes=[reason], usage=None,
                reasoning_time=reasoning_time, execution_time=0.0,
                terminal=True, terminal_reason=reason,
            )
        reasoning_time = time.perf_counter() - t0
        session.phase_timings["reasoning"] = reasoning_time
        credential_input = requires_credential_takeover(out)
        if out.action.type == ACTION_ASK_USER:
            question = str(out.action.parameters.get("question", ""))
            credential_input = credential_input or bool(CREDENTIAL_INPUT.search(question))
        if out.action.type == ACTION_TYPE:
            text = str(out.action.parameters.get("text", ""))
            credential_input = credential_input or "[已隐藏]" in text or session.privacy.text(text) != text
        if credential_input:
            value = out.action.parameters.get("text", "")
            if value:
                session.privacy.remember(str(value))
        out = session.privacy.output(out)
        if credential_input:
            # Never send even a masked credential TYPE to the device. Ask for
            # manual completion; a fresh observation follows the user's return.
            out.action = Action(ACTION_TAKE_OVER, {"reason": PASSWORD_REASON})
            out.raw_output = "[凭据动作已拦截]"

        ranked_click = None
        intro_point = None
        if (copy_title and source_app and not self._video_invalid and results and results.first
                and matches_search(self._observation, task.instruction)):
            if not self._video_opened and out.action.type in (ACTION_OPEN, ACTION_CLICK, ACTION_COMPLETE):
                node = next((n for n in self._observation.nodes if n.result_role == "video"
                             and n.result_list_start and n.result_title == results.first), None)
                if node is not None:
                    ranked_click = list(node.center(self._observation.screen_size))
                    session.record_interaction({"type": "ranked_video_target", "step": step,
                                                "proposed_action": out.action.type,
                                                "proposed_point": out.action.parameters.get("point"),
                                                "title_point": ranked_click})
                    out.action = Action(ACTION_CLICK, {"point": ranked_click})
                    out.action_summary = "打开搜索结果中首个独立视频，核对详情页的完整标题。"
        if (copy_title and (self._video_opened or self._video_invalid) and not self._video_full_title
                and out.action.type not in (ACTION_FAIL, ACTION_TAKE_OVER, ACTION_ASK_USER)):
            self._video_waits += 1
            proposed = out.action.type
            intro_probe = getattr(self.device, "bili_intro_tab", None)
            if (detail_path == "next" and frame_stable and not self._video_invalid and not self._video_intro_used
                    and proposed in (ACTION_CLICK, ACTION_WAIT, ACTION_OPEN) and callable(intro_probe)):
                intro_point = intro_probe(window_after)
            if intro_point is not None:
                out.action = Action(ACTION_CLICK, {"point": list(intro_point)})
                out.action_summary = "查看同一视频的简介，读取详情标题。"
            elif self._video_invalid or self._video_waits > 3 or proposed in (ACTION_COMPLETE, ACTION_ANSWER):
                out.action = Action(ACTION_FAIL, {"reason": "未能核实打开的首条视频与详情页的对应关系。"})
                out.action_summary = "无法核实视频来源，结束此次任务。"
            else:
                out.action = Action(ACTION_WAIT, {"seconds": 0.5})
                out.action_summary = "等待刚打开的视频加载完整标题。"
            session.record_interaction({"type": "ranked_video_verification", "step": step,
                                        "click_id": self._video_click_id, "proposed_action": proposed,
                                        "action": out.action.type, "proposed_dispatched": False})
        focused = self._observation.focused_node
        if (out.action.type == ACTION_TYPE and self._video_results and self._video_opened
                and self._safe_current_app() == "com.omgodse.notally"
                and focused is not None and focused.editable and not focused.password and not focused.text
                and focused.resource.rsplit("/", 1)[-1] == "EnterTitle"
                and self._video_results.conflicts_with_copy(
                    task.instruction, out.action.parameters["text"], verified_title=self._video_full_title)):
            session.record_interaction({"type": "source_title_mismatch", "step": step,
                                        "proposed_action": ACTION_TYPE, "dispatched": False})
            out.action = Action(ACTION_WAIT, {"seconds": 0.5})
            out.action_summary = "拟输入的标题与来源原文不一致。重新核对来源后再填写。"


        # 落点校准：把"差一点点"的点击吸附到真实控件中心，并把诊断写进 trace。
        pre_notes: list[str] = []
        try:
            grounding = ground_action(
                out.action,
                self._observation,
                radius=self.click_grounding_radius,
                enabled=self.enable_click_grounding,
            )
        except Exception as exc:  # 校准失败绝不能影响主流程
            logger.warning("click grounding failed: %s", exc)
            grounding = None
        if grounding is not None:
            if grounding.moved:
                session.record_interaction({
                    "type": "click_grounded", "step": step,
                    "from": list(out.action.parameters.get("point") or []),
                    "to": list(grounding.action.parameters.get("point") or []),
                    "node": grounding.label,
                })
                out.action = grounding.action
            if grounding.note:
                pre_notes.append(grounding.note)
            node_assist_used = grounding.node is not None
        click_target = grounding.node if grounding is not None else None
        self._step_trace_flags["node_assist_used"] = node_assist_used
        point = out.action.parameters.get("point")
        if (lap_reset is not None and out.action.type in {ACTION_CLICK, ACTION_LONG_PRESS}
                and isinstance(point, (list, tuple)) and len(point) == 2
                and all(isinstance(v, (int, float)) for v in point)
                and lap_reset.contains(point, self._observation.screen_size)
                and keep_laps(task.instruction + "\n" + self._pinned_inputs.render())):
            note = "用户要求保留的圈速已经记录。已拦下清零操作，继续下一项任务。"
            session.record_interaction({"type": "retained_lap_reset_blocked", "step": step, "executed": False})
            pre_notes.append(note)
            out.action = Action(ACTION_WAIT, {"seconds": 0.5})
            out.action_summary = note
        for problem in validate_action(out.action, self._observation):
            pre_notes.append(f"action_diagnostic: {problem}")

        if timer is None:
            session.account_prediction(out.usage)
            self._budget.consume_tokens(_usage_tokens(out.usage))
            session.record_interaction({"type": "model_decision", "step": step,
                                        "action": out.action.type, "parameters": out.action.parameters,
                                        "raw_output": out.raw_output, "screenshot": str(screenshot_path)})
        if self.control and self.control.snapshot() != ("running", revision):
            session.record_interaction({
                "type": "held_decision", "step": step, "action": out.action.type,
                "parameters": out.action.parameters, "raw_output": out.raw_output,
                "screenshot": str(screenshot_path), "executed": False,
            })
        self._checkpoint(revision)
        if self._deadline is not None and time.monotonic() >= self._deadline:
            session.record_step(
                step, out, usage_already_counted=True, execution_success=None,
                notes=["task_timeout_before_action"], screenshot_path=screenshot_path,
                reasoning_time=reasoning_time,
                ui_context=ui_context,
                screen_unchanged_streak=unchanged,
                app=app_label,
                screen_geometry=self._observation_geometry(),
                ui_nodes_read=ui_nodes_read,
                node_assist_used=node_assist_used,
            )
            return self._timeout_result(step, out, screenshot, screenshot_path)
        self._check_takeover(check_nodes=True)
        if self._budget.exhausted(step) == "token_budget" and out.action.type not in {
                ACTION_COMPLETE, ACTION_ANSWER, ACTION_ASK_USER, ACTION_TAKE_OVER}:
            session.record_step(step, out, execution_success=None, usage_already_counted=True,
                                notes=["token_budget_before_action"], screenshot_path=screenshot_path,
                                reasoning_time=reasoning_time, app=app_label)
            return self._failure_result(step, "token_budget", record_step=False)
        self._emit(
            STEP_REASONING_DONE,
            step=step,
            action=out.action,
            reasoning_time=reasoning_time,
            prompt_text=out.prompt_text,
            raw_output=out.raw_output,
            reasoning_content=out.reasoning_content,
            screen_summary=out.screen_summary,
            action_summary=out.action_summary,
            usage=out.usage,
        )

        logger.info(
            "[step %d] action=%s params=%s (%.1fs)",
            step, out.action.type, out.action.parameters, reasoning_time,
        )

        if self._uncertain_action is not None and self._uncertain_action == self._action_fingerprint(out.action):
            session.record_interaction({"type": "uncertain_repeat_blocked", "step": step,
                                        "action": out.action.type, "executed": False})
            if self._repeat_blocked:
                return self._failure_result(step, "dispatch_unresolved",
                                            "仍无法核实上次操作，已停止任务以避免重复执行。")
            self._repeat_blocked = True
            self._recovery_context.append("刚提出的动作与结果不明的操作相同，已拦截。请核对界面，改用其他步骤或报告结果。")
            raise ReobserveRequired()

        if out.action.type in (ACTION_ASK_USER, ACTION_TAKE_OVER):
            if self.interaction is None:
                raise InteractionUnavailable()
            request = {"type": out.action.type, **out.action.parameters}
            session.record_interaction({**request, "step": step})
            reply = self.interaction(request)
            if self.control:
                self.control.snapshot()  # Drain timestamped question/takeover boundaries before recording the step.
            if reply.get("status") == "stopped":
                raise RunStopped()
            interaction_notes = []
            if out.action.type == ACTION_ASK_USER and reply.get("status") == "answered":
                answer = session.privacy.text(str(reply.get("answer", "")).strip())
                if answer:
                    pinned = f"问题：{out.action.parameters['question']}\n回答：{answer}"
                    self._interaction_context.append(pinned)
                    self._pinned_inputs.add(pinned)
                    session.record_interaction({"type": "user_answer", "step": step,
                                                "question": out.action.parameters["question"],
                                                "answer": answer})
                    interaction_notes.append(f"问题：{out.action.parameters['question']}\n回答：{answer}")
            session.record_step(step, out, usage_already_counted=True, execution_success=None,
                                screenshot_path=screenshot_path, reasoning_time=reasoning_time,
                                notes=interaction_notes, ui_context=ui_context,
                                screen_unchanged_streak=unchanged, app=app_label,
                                screen_geometry=self._observation_geometry(),
                                ui_nodes_read=ui_nodes_read,
                                node_assist_used=node_assist_used)
            if step >= task.max_steps:
                session.mark_aborted("max_steps_reached")
                self._finished = True
            return StepResult(step, screenshot, screenshot_path, out.prompt_text, out.raw_output,
                              out.reasoning_content, out.action, out.screen_summary, out.action_summary,
                              None, interaction_notes, out.usage, reasoning_time, 0.0, self._finished,
                              "max_steps_reached" if self._finished else None)

        # 3. COMPLETE / FAIL 不需要 guard,也不执行任何设备动作
        if out.action.type in (ACTION_COMPLETE, ACTION_ANSWER, ACTION_FAIL):
            failed = (
                out.action.type == ACTION_FAIL
                or out.action.parameters.get("status") == "failed"
            )
            fail_reason = str(out.action.parameters.get("reason") or "").strip()
            missing_creation = (
                self._target_app in DOCUMENTS_UI_PACKAGES and _requested_folder(task.instruction)
                and not any(r.execution_success and _FOLDER_SUBMITTED in r.notes for r in session.history)
            )
            if not failed and (missing_creation or (
                    out.action.type == ACTION_COMPLETE and self._premature_completion(task, session))):
                self._completion_rejections += 1
                note = ("拒绝过早完成：这次没有确认新建文件夹。打开同名旧目录不等于新建。"
                        "如果已有同名项目，请说明冲突并停止，不要删除、覆盖或重复新建。") if missing_creation else (
                    "拒绝过早完成：该任务包含多个步骤，但还没有执行任何目标界面的"
                    "点击/输入/滚动/返回操作。请继续完成剩余步骤。"
                )
                if self._completion_rejections >= 2:
                    session.record_step(
                        step, out, usage_already_counted=True, execution_success=False,
                        notes=[note, "repeated_premature_completion"],
                        screenshot_path=screenshot_path, reasoning_time=reasoning_time,
                        ui_context=ui_context, screen_unchanged_streak=unchanged,
                        app=app_label,
                        screen_geometry=self._observation_geometry(),
                        ui_nodes_read=ui_nodes_read,
                        node_assist_used=node_assist_used,
                    )
                    session.mark_aborted("premature_completion")
                    self._finished = True
                    return StepResult(
                        step=step, screenshot=screenshot, screenshot_path=screenshot_path,
                        prompt_text=out.prompt_text, raw_output=out.raw_output,
                        reasoning_content=out.reasoning_content, action=out.action,
                        screen_summary=out.screen_summary, action_summary=out.action_summary,
                        execution_success=False, notes=[note], usage=out.usage,
                        reasoning_time=reasoning_time, execution_time=0.0,
                        terminal=True, terminal_reason="premature_completion",
                    )
                session.record_interaction({"type": "premature_completion", "step": step})
                session.record_step(
                    step, out, usage_already_counted=True, execution_success=None,
                    notes=[note], screenshot_path=screenshot_path,
                    reasoning_time=reasoning_time, ui_context=ui_context,
                    screen_unchanged_streak=unchanged, app=app_label,
                    screen_geometry=self._observation_geometry(),
                    ui_nodes_read=ui_nodes_read,
                    node_assist_used=node_assist_used,
                )
                return StepResult(
                    step=step, screenshot=screenshot, screenshot_path=screenshot_path,
                    prompt_text=out.prompt_text, raw_output=out.raw_output,
                    reasoning_content=out.reasoning_content, action=out.action,
                    screen_summary=out.screen_summary,
                    action_summary="拒绝过早完成，继续执行", execution_success=None,
                    notes=[note], usage=out.usage, reasoning_time=reasoning_time,
                    execution_time=0.0, terminal=False,
                )
            terminal_reason = (out.action.parameters.get("reason") or "model_unable") if failed else "completed"
            if failed and terminal_reason not in ("model_unable", "app_not_installed", "blacklisted_app"):
                terminal_reason = "model_unable"
            notes: list[str] = []
            if out.action.type == ACTION_FAIL:
                notes.append(f"模型判断任务无法完成：{fail_reason}")
            session.record_step(
                step, out, usage_already_counted=True, execution_success=not failed,
                notes=notes,
                screenshot_path=screenshot_path,
                reasoning_time=reasoning_time, execution_time=0.0,
                ui_context=ui_context,
                screen_unchanged_streak=unchanged,
                app=app_label,
                screen_geometry=self._observation_geometry(),
                ui_nodes_read=ui_nodes_read,
                node_assist_used=node_assist_used,
            )
            if failed:
                session.mark_aborted(str(terminal_reason))
            else:
                session.set_answer(out.action.parameters, step)
                session.mark_completed()
            self._finished = True
            logger.info("task ended at step %d: %s", step, terminal_reason)
            return StepResult(
                step=step, screenshot=screenshot, screenshot_path=screenshot_path,
                prompt_text=out.prompt_text, raw_output=out.raw_output,
                reasoning_content=out.reasoning_content,
                action=out.action, screen_summary=out.screen_summary,
                action_summary=out.action_summary, execution_success=not failed,
                notes=notes, usage=out.usage,
                reasoning_time=reasoning_time, execution_time=0.0,
                terminal=True, terminal_reason=terminal_reason,
            )

        # 4. Device-grounded target/count evidence; never trust model-supplied N.
        self._approved_open_target = None
        if out.action.type in {ACTION_HOME, ACTION_LONG_PRESS, ACTION_OPEN, ACTION_CLICK}:
            proposed = out.action_summary or ""
            if (out.action.type == ACTION_CLICK and point and self._observation
                    and self._target_app == "com.android.settings"):
                proposed += " " + " ".join(
                    n.label for n in self._observation.nodes
                    if n.contains(point, self._observation.screen_size) and n.clickable)
            if unrequested_force_stop(task.instruction, proposed):
                return self._failure_result(step, "recovery_out_of_scope",
                                            "目标页面未能正常操作，已停止任务，未强行停止应用。")
        documents_app = (
            self._target_app if out.action.type == ACTION_CLICK and self._target_app in DOCUMENTS_UI_PACKAGES
            and not self._unexpected_foreground and self._safe_current_app() == self._target_app else None
        )
        creating_folder = documents_app and _folder_submit(
            _requested_folder(task.instruction), self._observation, point)
        safety_context = bulk_context(task.instruction, out.action_summary or "", ui_context, out.action.type,
                                      observation=self._observation, source_app=documents_app, point=point)
        payment_context = {}
        payment_page = (
            out.action.type in {ACTION_CLICK, ACTION_LONG_PRESS} and has_payment_method_heading(self._observation)
        )
        financial_label = blocked_target_label(out, ui_context, observation=self._observation, target=click_target)
        if payment_page or financial_label:
            source = self._safe_current_app()
            summary = out.action_summary or ""
            if (
                opens_financial_app(summary) or is_desktop_package(source)
                or not self._safety_policy.check_foreground(None, source).allowed
            ):
                return self._stopped_result(step, "policy_blocked_app")
            if source == self._target_app and not safety_context:
                payment_context = payment_method_context(out, self._observation, source, target=click_target)
            if payment_context:
                safety_context = payment_context
            elif (
                (financial_label and (payment_page or "选择" in summary))
                or (payment_page and unverified_payment_option(out, self._observation))
            ):
                self._request_screen_takeover(
                    "无法确认这是仅选择支付方式，请手动检查并完成选择后继续。", "unknown_payment_method",
                )
            elif financial_label:
                return self._stopped_result(step, "policy_blocked_app")
        if out.action.type == ACTION_OPEN:
            name = out.action.parameters["app_name"]
            decision = self._safety_policy.check_open(name)
            if not decision.allowed:
                return self._stopped_result(step, decision.code)
            target = resolve_target(self.device, name)
            if target is None:
                self._request_screen_takeover("无法可靠确定跳转目标，请手动打开目标应用后继续", "unknown_app_target")
            decision = self._safety_policy.check_open(target)
            if not decision.allowed:
                return self._stopped_result(step, decision.code)
            self._approved_open_target = target
            safety_context = {"category": "cross_app", "source_app": self._safe_current_app(),
                              "target_name": name, "target_package": target}
        elif out.action.type in {ACTION_CLICK, ACTION_LONG_PRESS} and any(
                word in (out.action_summary or "") for word in ("跳转", "跨应用", "打开其他应用", "open another app")):
            self._request_screen_takeover("该跳转没有可验证的目标包，请手动完成跳转后继续", "unknown_intent_target")
        if safety_context.get("category") == "bulk_send" and safety_context.get("recipient_count") is None:
            self._request_screen_takeover("无法从实际界面确定发送对象数量，请手动核对并完成发送", "unknown_recipient_count")
        self.guard.confirmation_context = safety_context
        # Existing sensitive-action gate, now also covers OPEN and bulk targets.
        safety_started = time.perf_counter()
        needs_confirmation = self.guard.needs_confirmation(
            task, out, ui_context=ui_context, context=safety_context,
            observation=self._observation, target=click_target,
        )
        session.phase_timings["safety"] = time.perf_counter() - safety_started
        fingerprint = self._action_fingerprint(out.action) if needs_confirmation else None
        confirmed_ui: str | None = None
        approval_source: str | None = None
        home_component = None
        if fingerprint is not None:
            approval_source = self._safe_current_app()
            if (home_token and home_source != self._approved_open_target and out.action.type == ACTION_OPEN and
                    set(out.action.parameters) == {"app_name"}):
                home_component = self.device.home_launch_component(self._approved_open_target)
                if home_component:
                    self._check_takeover(check_nodes=True)
                if home_component and (not home_observation_matched or approval_source != home_source or
                                       home_probe(home_source) != home_token):
                    session.approved_pending.pop(fingerprint, None)
                    session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                                "reason": "home_window_changed", "executed": False})
                    raise ReobserveRequired()
            if out.action.type == ACTION_OPEN:
                session.record_interaction({"type": "home_open_scope", "step": step,
                                            "window_bound": bool(home_observation_matched), "component_bound": bool(home_component)})
            approval_scope = None
            if approval_source and not payment_context:
                # Reuse only within the same step, with the same visible target and risk context.
                visible_ui = ui_context or hashlib.sha256(screenshot.tobytes()).hexdigest()
                scope = json.dumps(
                    (step, approval_source, self._observation_geometry(), visible_ui,
                     safety_context, approval_description_key(
                         self.guard, out, ui_context, observation=self._observation, target=click_target,
                     ), (home_token, home_component) if home_component else None),
                    sort_keys=True, ensure_ascii=False,
                )
                approval_scope = hashlib.sha256(scope.encode("utf-8")).hexdigest()
            reused = approval_scope is not None and session.approved_pending.get(fingerprint) == approval_scope
            if reused:
                session.record_interaction({"type": "confirmation_reused", "step": step,
                    "action": out.action.type, "parameters": out.action.parameters})
                approved = True
            else:
                repeat_warning = (
                    "此前同类敏感操作可能已执行，请先核对结果；重复执行可能产生额外副作用。"
                    if fingerprint in session.dispatched_fingerprints else None
                )
                approved = self.guard.ask(out, screenshot_path=str(screenshot_path),
                                          **({"repeat_warning": repeat_warning} if repeat_warning else {}))
                session.record_interaction({"type": "confirmation", "step": step,
                    "action": out.action.type, "parameters": out.action.parameters,
                    "screenshot": str(screenshot_path), **self.guard.last_decision})
                # Payment selection approval only lives until this attempt is discarded.
                if approved and approval_scope is not None:
                    session.approved_pending[fingerprint] = approval_scope
            self._checkpoint(revision)
            if not approved and self.guard.last_decision.get("choice") == "interrupted":
                # 息屏/系统暂停不是用户拒绝：重新观察，恢复后重新询问。
                session.record_interaction({"type": "confirmation_interrupted", "step": step,
                                            "action": out.action.type,
                                            "parameters": out.action.parameters})
                session.approved_pending.pop(fingerprint, None)
                raise ReobserveRequired()
            if not approved and str(self.guard.last_decision.get("note") or "").strip():
                # Codex 语义：用户拒绝但给了新指示时，把它当成一次转向，而不是终局。
                note = str(self.guard.last_decision.get("note")).strip()
                session.record_interaction({"type": "confirmation_redirect", "step": step,
                                            "action": out.action.type, "note": note})
                session.approved_pending.pop(fingerprint, None)
                self._pinned_inputs.add("用户拒绝了上一步，并补充：" + session.privacy.text(note))
                raise ReobserveRequired()
            if not approved:
                notes = ["user_denied_sensitive_action"]
                session.record_step(
                    step, out, usage_already_counted=True, execution_success=None, notes=notes,
                    screenshot_path=screenshot_path,
                    reasoning_time=reasoning_time, execution_time=0.0,
                    ui_context=ui_context,
                    screen_unchanged_streak=unchanged,
                    app=app_label,
                    screen_geometry=self._observation_geometry(),
                    ui_nodes_read=ui_nodes_read,
                    node_assist_used=node_assist_used,
                )
                session.mark_aborted("user_denied")
                self._finished = True
                return StepResult(
                    step=step, screenshot=screenshot, screenshot_path=screenshot_path,
                    prompt_text=out.prompt_text, raw_output=out.raw_output,
                    reasoning_content=out.reasoning_content,
                    action=out.action, screen_summary=out.screen_summary,
                    action_summary=out.action_summary, execution_success=None,
                    notes=notes, usage=out.usage,
                    reasoning_time=reasoning_time, execution_time=0.0,
                    terminal=True, terminal_reason="user_denied",
                )
            self._check_takeover()
            cross_app = safety_context.get("category") == "cross_app"
            if cross_app:
                target_now = resolve_target(self.device, safety_context["target_name"])
                if target_now != safety_context["target_package"] or self._safe_current_app() != safety_context["source_app"]:
                    session.approved_pending.pop(fingerprint, None)
                    session.record_interaction({"type": "confirmation_invalidated", "step": step, "reason": "app_target_changed"})
                    raise ReobserveRequired()
            current_observation = self._build_observation(screenshot, raw_size)
            confirmed_ui = session.privacy.text(current_observation.render() or self._read_ui_context())
            if home_component:
                window_check = (getattr(self.device, "check_home_window")
                                if getattr_static(self.device, "check_home_window", None) is not None else None)
                if callable(window_check):
                    first_state = window_check(home_source, home_token)
                else:
                    first_state = "same" if home_probe(home_source) == home_token else "changed"
                window_state = first_state
                rechecks = 0
                same_component = self.device.home_launch_component(self._approved_open_target) == home_component
                if same_component and window_state in {"unavailable", "overlay"}:
                    session.record_interaction({"type": "home_open_wait", "step": step, "window_state": window_state})
                # The confirmation overlay can detach before the launcher becomes the active
                # accessibility window. Never wait past an observed change of window or target.
                for delay in (0.08, 0.16, 0.24, 0.32):
                    if window_state not in {"unavailable", "overlay"} or not same_component:
                        break
                    time.sleep(delay)
                    self._checkpoint(revision)
                    self._check_takeover(check_nodes=True)
                    same_component = (resolve_target(self.device, safety_context["target_name"]) == self._approved_open_target and
                                      self.device.home_launch_component(self._approved_open_target) == home_component)
                    rechecks += 1
                    window_state = window_check(home_source, home_token)
                same_window = window_state == "same"
                session.record_interaction({"type": "home_open_check", "step": step,
                                            "same_window": same_window, "same_component": same_component,
                                            "first_window_state": first_state, "window_state": window_state,
                                            "window_rechecks": rechecks,
                                            "ui_changed": confirmed_ui != ui_context})
                if not same_window or not same_component:
                    session.approved_pending.pop(fingerprint, None)
                    session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                                "reason": "home_binding_changed", "executed": False})
                    raise ReobserveRequired()
            elif cross_app and ui_context and confirmed_ui != ui_context:
                # Let a departing overlay settle. A passive live viewer count
                # may tick continuously while the rest of the tree stays fixed.
                for wait in (0.12, 0.24, 0.36, 0.48):
                    time.sleep(wait)
                    self._checkpoint(revision)
                    self._check_takeover(check_nodes=True)
                    if (self._safe_current_app() != approval_source or
                            resolve_target(self.device, safety_context["target_name"]) != safety_context["target_package"]):
                        session.approved_pending.pop(fingerprint, None)
                        session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                                    "reason": "app_target_changed", "executed": False})
                        raise ReobserveRequired()
                    current_observation = self._build_observation(screenshot, raw_size)
                    confirmed_ui = session.privacy.text(current_observation.render() or self._read_ui_context())
                    if confirmed_ui == ui_context:
                        session.record_interaction({"type": "confirmation_ui_settled", "step": step})
                        break
                    if only_audience_count_changed(self._observation, current_observation):
                        session.record_interaction({"type": "confirmation_viewer_count_changed", "step": step})
                        break
            if not home_component and confirmed_ui != ui_context and not (
                    cross_app and only_audience_count_changed(self._observation, current_observation)):
                session.approved_pending.pop(fingerprint, None)
                session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                            "reason": "target_ui_changed", "executed": False})
                if cross_app:
                    destination = session.privacy.text(safety_context["target_name"])
                    self._recovery_context.append(
                        f"第 {step} 步界面在确认期间变化，本次打开「{destination}」未执行。"
                        "如果仍需切换，先记录任务要求的原文。遇到持续变化的播放页，可先 HOME 回到桌面，"
                        "再 OPEN 目标应用并重新确认。保持用户要求的发送形式。")
                raise ReobserveRequired()

        # 5. 执行与效果校验，保留落点校准诊断
        notes: list[str] = list(pre_notes)
        success: bool | None
        reject_code: str | None = None
        error_code: str | None = None
        error_detail = ""
        dispatch_unknown = False
        self._checkpoint(revision)
        policy = getattr(self.guard, "policy", None)
        if out.action.type == ACTION_OPEN and policy:
            decision = policy.check_open(str(out.action.parameters.get("app_name") or ""))
            if not decision.allowed:
                return self._failure_result(step, decision.code, decision.reason)
        check_effect = self.validate_effects and out.action.type in EFFECT_OBSERVED_ACTIONS
        before_ctx, before_fg = "", None
        if check_effect:
            if confirmed_ui is None:
                # This path needs a fresh UI read before the dispatch boundary.
                self._check_takeover()
                before_ctx = session.privacy.text(self._read_ui_context())
            else:
                before_ctx = confirmed_ui
            before_fg = self._safe_current_app()
        self._emit(STEP_EXECUTING, step=step, action=out.action)
        t1 = time.perf_counter()
        prior_dispatch = fingerprint in session.dispatched_fingerprints
        status = None
        try:
            self._check_takeover(check_nodes=True)
            if out.action.type in {ACTION_CLICK, ACTION_LONG_PRESS} and self._observation.has_nodes:
                fresh_observation = self._build_observation(screenshot, raw_size)
                fresh_target = ground_action(out.action, fresh_observation, enabled=False).node
                target_changed = (
                    not fresh_observation.has_nodes
                    or fresh_target != click_target
                    or fresh_observation.screen_geometry != self._observation.screen_geometry
                )
                if target_changed:
                    session.approved_pending.pop(fingerprint, None)
                    reason = "payment_method_changed" if payment_context else "click_target_changed"
                    session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                                "reason": reason, "executed": False})
                    raise ReobserveRequired()
                if not safety_context:
                    current_risk = assess_action(out, observation=fresh_observation, target=fresh_target)
                    if current_risk != self.guard.last_assessment:
                        session.approved_pending.pop(fingerprint, None)
                        session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                                    "reason": "click_risk_changed", "executed": False})
                        raise ReobserveRequired()
                if payment_context and payment_method_context(
                    out, fresh_observation, self._safe_current_app(), target=fresh_target,
                ) != payment_context:
                    session.approved_pending.pop(fingerprint, None)
                    session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                                "reason": "payment_method_changed", "executed": False})
                    raise ReobserveRequired()
            if not payment_context and fingerprint is not None and self._safe_current_app() != approval_source:
                session.approved_pending.pop(fingerprint, None)
                session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                            "reason": "approval_foreground_changed", "executed": False})
                raise ReobserveRequired()
            if home_component and resolve_target(self.device, safety_context["target_name"]) != self._approved_open_target:
                session.approved_pending.pop(fingerprint, None)
                session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                            "reason": "app_target_changed", "executed": False})
                raise ReobserveRequired()
            self._checkpoint(revision)
            if ranked_click:
                changed_point = list(out.action.parameters.get("point", ())) != ranked_click
                if changed_point or (callable(window_probe) and (
                        not frame_stable or self.device.bili_window_path(window_after, window_probe()) != "same")):
                    self._invalidate_video("source_window_changed_before_tap", step)
                    raise ReobserveRequired()
            if intro_point is not None:
                if (self.device.bili_window_path(window_after, window_probe()) != "same"
                        or self.device.bili_intro_tab(window_after) != intro_point
                        or list(intro_point) != list(out.action.parameters.get("point", ()))):
                    self._video_intro_used = True
                    raise ReobserveRequired()
                self._video_intro_used = True
            if out.action.type != ACTION_WAIT:
                session.dispatch_started(out.action, fingerprint)
                if fingerprint is not None:
                    session.approved_pending.pop(fingerprint, None)
            if home_component:
                status = self.device.open_from_home(home_source, home_token, self._approved_open_target, home_component)
                if status in {"changed", "sensitive", "unknown"}:
                    # Native explicitly returned before startActivity. Roll back only this attempt's write-ahead record.
                    if not prior_dispatch:
                        session.dispatched_fingerprints.discard(fingerprint)
                    if not session.dispatch_finished():
                        raise CheckpointWriteError("home_dispatch_refused", action=out.action)
                    session.record_interaction({"type": "confirmation_invalidated", "step": step,
                                                "reason": "home_dispatch_" + status, "executed": False})
                    if status != "changed":
                        raise ScreenCheckRequired(ScreenSafety(status, "当前界面需要人工处理，请回到普通页面后继续。"))
                    raise ReobserveRequired()
                if status != "started":
                    raise DeviceError("Home launch dispatch outcome unavailable")
            else:
                status = self._execute(out.action)
            success = True
            if out.action.type == ACTION_OPEN:
                if status == "started":
                    session.record_interaction({"type": "open_dispatch_accepted", "step": step,
                                                "target_package": self._approved_open_target})
                if status == "started" and not self._await_approved_foreground(self._approved_open_target):
                    success = False
                    error_code = "target_app_launch_unconfirmed"
                    error_detail = "系统已接收启动请求，但未确认目标应用进入前台。"
                    notes.append(error_detail)
                else:
                    self._expected_open_target = self._approved_open_target
            if success and out.action.type != ACTION_WAIT:
                self._uncertain_action = None
                self._unknown_pause_pending = False
                self._repeat_blocked = False
            self.recovery_policy.reset("gesture_failed")
        except (RunStopped, ReobserveRequired, ScreenCheckRequired, RecoveryRequired, CheckpointWriteError):
            raise
        except OpenAppNotInstalled as exc:
            # 已确认的目标包未安装:明确告诉模型原因,不做候选/视觉兜底。
            # Approval binds a package, not a fallback search.
            reject_code = "approved_target_unavailable"
            if not prior_dispatch:
                session.dispatched_fingerprints.discard(fingerprint)
            error_code = "app_not_installed"
            error_detail = (
                f"应用 '{exc.request}' 未安装(包名 {exc.package} 不在本机已安装列表)"
            )
            notes.append(
                error_detail
                + ";未切换候选或执行视觉兜底。如果它是任务目标,直接输出 COMPLETE,"
                + 'parameters 为 {"status":"failed","reason":"app_not_installed"}。'
            )
            success = False
        except OpenAppLaunchUnverified as exc:
            # 包确实装了,只是前台还没切过去(冷启动/权限弹窗)。绝不能报"未安装",
            # 否则模型会换关键词或直接放弃;提示它先 WAIT 再重新观察。
            error_code = "launch_unverified"
            error_detail = (
                f"应用 '{exc.request}' 已安装并已下发启动,但 {exc.timeout:.0f}s 内未确认进入前台"
            )
            notes.append(
                error_detail
                + ";请先输出 WAIT 等待启动完成,再重新观察当前界面,不要判定为未安装、"
                + "不要换应用名重试。"
            )
            success = False
        except (OpenAppNotFound, OpenAppNeedsVisual):
            # Approval binds a package, not a fallback search. Uninstall/launch
            # failure must never trigger HOME, another candidate or visual retry.
            reject_code = "approved_target_unavailable"
            if not prior_dispatch:
                session.dispatched_fingerprints.discard(fingerprint)
            error_code = "target_app_unavailable"
            error_detail = "无法从已确认的启动入口打开目标应用，未切换候选或执行视觉兜底"
            notes.append(error_detail)
            success = False
        except NoFocusedInput as exc:
            success = False
            error_code, error_detail = exc.code, exc.message
            notes.append(error_detail)
            self._recovery_context.append(error_detail)
        except DeviceError as exc:
            # Record the attempted action before a control/storage boundary can
            # interrupt us; an adapter error does not prove it was not sent.
            failure = classify_device_failure(exc, "dispatch")
            dispatch_unknown = failure.dispatch_unknown
            if self._can_recover:
                self._record_failed_dispatch(step, out, failure, screenshot_path=screenshot_path,
                                             reasoning_time=reasoning_time, execution_time=time.perf_counter() - t1,
                                             app=app_label)
                raise RecoveryRequired(failure) from None
            logger.warning("device error at step %d: %s", step, exc)
            error_code = "device_error"
            error_detail = str(exc)
            notes.append(f"device_error: {exc}")
            success = False
        except Exception as exc:
            failure = self._device_recovery_failure()
            if failure is not None:
                # u2/ADB exceptions need not inherit the project's DeviceError.
                # A lost response cannot prove that the attempted action did
                # not reach the device. Preserve uncertainty and never replay.
                failure = replace(failure, dispatch_unknown=True)
                self._record_failed_dispatch(step, out, failure, screenshot_path=screenshot_path,
                                             reasoning_time=reasoning_time, execution_time=time.perf_counter() - t1,
                                             app=app_label)
                raise RecoveryRequired(failure) from None
            logger.exception("unexpected error at step %d", step)
            dispatch_unknown = (getattr(exc, "context", None) or {}).get("dispatched") is not False
            error_code = "unexpected_error"
            error_detail = f"{type(exc).__name__}: {exc}"
            notes.append(f"unexpected_error: {error_detail}")
            success = False
        execution_time = time.perf_counter() - t1
        session.phase_timings["execution"] = execution_time

        # 等待手机界面响应动作后稳定(页面跳转/动画/内容加载),
        # 避免下一轮截图拿到旧画面导致模型误判重复操作。
        settle_started = time.perf_counter()
        if success and out.action.type not in (ACTION_WAIT, ACTION_COMPLETE):
            settle_started = time.perf_counter()
            settle = self._settle_after_action()
            session.phase_timings["settle"] = time.perf_counter() - settle_started
            if settle is not None:
                notes.append(settle_note(settle))

        # 6. 动作执行结果与效果校验(在 settle 之后采样,避免读到旧画面)
        action_result = self._safe_action_result(
            out.action,
            success=bool(success),
            before_ctx=before_ctx,
            before_fg=before_fg,
            reject_code=reject_code,
            error_code=error_code,
            error_detail=error_detail,
            latency_ms=int(execution_time * 1000),
            revision=revision,
            dispatch_unknown=dispatch_unknown,
        )
        if (creating_folder and success and action_result.dispatched is True
                and action_result.effect in {EFFECT_CHANGED, EFFECT_VERIFIED}):
            notes.append(_FOLDER_SUBMITTED)
        if intro_point is not None and success and action_result.dispatched is True:
            if self.device.bili_window_path(window_after, window_probe()) == "same":
                session.record_interaction({"type": "ranked_video_intro", "step": step,
                                            "click_id": self._video_click_id, "point": list(intro_point),
                                            "window_path": "same"})
            else:
                self._invalidate_video("intro_left_detail_window", step)
        if (ranked_click and results and success and action_result.dispatched is True
                and list(out.action.parameters.get("point", ())) == ranked_click):
            self._video_opened, self._video_full_title = results.first, ""
            self._video_click_id = f"{session.epoch}/{step}/{attempt}"
            self._video_click_revision = revision
            self._video_origin = window_after
            self._video_waits = 0
            self._video_intro_used = False
            session.record_interaction({"type": "ranked_video_open", "step": step,
                                        "click_id": self._video_click_id,
                                        "list_title": results.first, "point": ranked_click})
        elif ranked_click:
            self._invalidate_video("ranked_tap_not_confirmed", step)
        if success and out.action.type == ACTION_TYPE and status == "already_equal":
            action_result = ActionResult(action_type=ACTION_TYPE, status=STATUS_SKIPPED, dispatched=False,
                                         effect=EFFECT_VERIFIED, latency_ms=action_result.latency_ms,
                                         detail="已核实目标输入框原文逐字相同，未重复写入。")
        if action_result.effect == EFFECT_UNCHANGED:
            target_node = grounding.node if grounding else None
            if out.action.type == ACTION_LONG_PRESS and target_node and target_node.editable and target_node.focused:
                notes.append("长按前目标输入框已有焦点，界面未变化。若需更换整段文字，直接 TYPE 完整目标文本。")
            else:
                notes.append(unchanged_note(out.action))
        if dispatch_unknown:
            notes.append("dispatch_result_unknown")

        # 7. 视觉兜底命中检测
        if self._pending_visual_request and out.action.type != ACTION_OPEN:
            current = self._safe_current_app()
            if current and current != self._visual_baseline_app:
                try:
                    self.device.learn_app_from_visual(self._pending_visual_request, current)
                    notes.append(f"visual_fallback_learned: {self._pending_visual_request} -> {current}")
                except Exception as exc:
                    logger.warning("learn_app_from_visual failed: %s", exc)
                self._pending_visual_request = None
                self._visual_baseline_app = None

        # 8. 记录
        if unchanged >= 2:
            notes.append(f"界面已连续 {unchanged} 步未变化")
        notes = session.privacy.clean(notes)
        session.record_step(
            step, out, usage_already_counted=True, execution_success=success, notes=notes,
            screenshot_path=screenshot_path,
            reasoning_time=reasoning_time, execution_time=execution_time,
            ui_context=ui_context,
            screen_unchanged_streak=unchanged,
            execution_result=action_result.to_dict(),
            app=app_label,
            screen_geometry=self._observation_geometry(),
            ui_nodes_read=ui_nodes_read,
            node_assist_used=node_assist_used,
        )
        self._ledger.record(StepEntry(
            step=step,
            action=str(out.action.type),
            parameters=dict(out.action.parameters),
            summary=(out.action_summary or "")[:80],
            outcome="ok" if success else "failed",
            note="; ".join(notes)[:160],
            screen_signature=(
                self._observation.signature if self._observation else ""
            ) or (self._last_screen_signature or ""),
        ))

        # 9. 检查终止条件
        terminal = False
        terminal_reason: str | None = None

        if self.control and self.control.snapshot()[0] == "stopped":
            session.mark_aborted("user_stopped")
            terminal = True
            terminal_reason = "user_stopped"
        elif error_code in {"target_app_launch_unconfirmed", "target_app_unavailable"}:
            session.mark_aborted(error_code)
            terminal = True
            terminal_reason = error_code
        elif session.consecutive_failures() >= self.max_consecutive_failures:
            logger.warning("too many consecutive failures, abort")
            session.mark_aborted("consecutive_failures")
            terminal = True
            terminal_reason = "consecutive_failures"
        elif step >= task.max_steps:
            session.mark_aborted("max_steps_reached")
            terminal = True
            terminal_reason = "max_steps_reached"

        # 策略层兜底：空转 / 预算耗尽这类"不是失败但也不该继续"的情况
        if not terminal:
            hint = self._policy.evaluate(
                step=step,
                unchanged_streak=0,
                repeated_streak=self._ledger.repeated_streak(),
                budget_reason=self._budget.exhausted(step),
            )
            if hint is not None and hint.action == "abort":
                self._last_hint_code = hint.code
                notes.append(hint.text)
                session.mark_aborted(hint.terminal_reason or hint.code)
                terminal = True
                terminal_reason = hint.terminal_reason or hint.code

        if terminal:
            self._finished = True

        return StepResult(
            step=step, screenshot=screenshot, screenshot_path=screenshot_path,
            prompt_text=out.prompt_text, raw_output=out.raw_output,
            reasoning_content=out.reasoning_content,
            action=out.action, screen_summary=out.screen_summary,
            action_summary=out.action_summary, execution_success=success,
            notes=notes, usage=out.usage,
            reasoning_time=reasoning_time, execution_time=execution_time,
            terminal=terminal, terminal_reason=terminal_reason,
        )

    def run(self, task: Task, *, resume_from: str | None = None) -> RunResult:
        """连续执行直到任务结束。

        等价于 start() + 循环调 step(),与重构前行为一致。
        CLI 入口使用此方法。
        """
        self.start(task, resume_from=resume_from)
        while not self._finished:
            self.step()
        return self._session.summarize()  # type: ignore[union-attr]

    @property
    def session(self) -> Session | None:
        """当前 Session,供外部(如调试器)读取状态。"""
        return self._session

    @property
    def is_finished(self) -> bool:
        return self._finished

    @property
    def current_step(self) -> int:
        return self._current_step

    @property
    def ledger(self) -> ProgressLedger:
        """本次任务的进度账本（调试器 / 评测脚本读取）。"""
        return self._ledger

    @property
    def budget(self) -> RunBudget:
        """本次任务的预算账本。"""
        return self._budget

    @property
    def pinned_inputs(self) -> PinnedInputs:
        """用户明确给出的补充（永不压缩）。"""
        return self._pinned_inputs

    @property
    def observation(self) -> Observation | None:
        """最近一帧观测（调试用）。"""
        return self._observation

    # ======================== 内部 ========================

    def _invalidate_video(self, reason: str, step: int) -> None:
        if self._video_invalid or self._video_full_title:
            return
        self._video_invalid = True
        self._session.record_interaction({"type": "ranked_video_invalidated", "step": step,
                                          "click_id": self._video_click_id, "reason": reason})

    def _record_control_event(self, event: dict) -> None:
        assert self._session is not None
        self._session.record_interaction({"step": self._current_step, **event})
        if event.get("type") in ("takeover_start", "paused") and self._video_opened:
            self._invalidate_video("control_interrupted", self._current_step)
        if event.get("type") == "takeover_end" and self._pending_screen_check is not None:
            # The native scanner can hand control to the user before the next step.
            self._pending_screen_was_handled = True
        if event.get("type") == "paused":
            self._recovery_context.append(self._session.privacy.text(
                "系统暂停原因：" + str(event.get("reason") or "用户或系统中断")
                + "。继续后先重新观察当前界面；暂停前未执行的预测和批准均已失效。"))

    @property
    def _can_recover(self) -> bool:
        return self.control is not None and self.control.can_pause

    def _failure_result(self, step: int, code: str, reason: str = "", *, record_step: bool = True) -> StepResult:
        from PIL import Image
        from .action import ActionOutput

        self._session.record_interaction({"type": "recovery_failed", "category": code,
                                          "reason": reason, "step": step})
        self._session.mark_aborted(code)
        self._finished = True
        output = ActionOutput(Action(ACTION_WAIT), action_summary=reason or code)
        if record_step:
            self._session.record_step(step, output, False, notes=[code])
        return StepResult(step, Image.new("RGB", (1, 1)), None, "", "", "", output.action,
                          "", output.action_summary, False, [code], None, 0.0, 0.0, True, code)

    def _finish_checkpoint_failure(self, result: StepResult) -> StepResult:
        """Stop further work while retaining the action/terminal outcome we saw."""
        if not self._session.checkpoint_failed:
            return result
        code = "checkpoint_write_failed"
        if not self._session.is_finished:
            self._session.mark_aborted(code)
        self._finished = True
        return replace(result, terminal=True,
                       terminal_reason=result.terminal_reason if result.terminal else code,
                       notes=[*result.notes, code])

    def _checkpoint_failure_result(self, step: int, error: CheckpointWriteError) -> StepResult:
        from PIL import Image
        from .action import ActionOutput

        code = "checkpoint_write_failed"
        if (error.action is None and self._session.history
                and self._session.history[-1].step == step):
            # A dispatch fault may have recorded the real action immediately
            # before checkpoint I/O failed. Finish that step, never invent a new
            # WAIT or invoke device recovery for a storage failure.
            record = self._session.history[-1]
            if self._ledger.last is None or self._ledger.last.step != record.step:
                dispatched = bool((record.execution_result or {}).get("dispatched"))
                outcome = "ok" if record.execution_success else "failed" if dispatched else "rejected"
                self._ledger.record(StepEntry(step=record.step, action=record.action.type,
                                             parameters=dict(record.action.parameters), outcome=outcome,
                                             note=code))
            result = StepResult(record.step, Image.new("RGB", (1, 1)),
                                self._session._screenshots.get(record.step), "", record.raw_output, "",
                                record.action, record.screen_summary, record.action_summary,
                                record.execution_success, list(record.notes), None, 0.0, 0.0, False)
            return self._finish_checkpoint_failure(result)
        action = error.action or Action(ACTION_WAIT)
        notes = [code, ("dispatch_result_unknown" if error.execution_success is not True else "dispatched")
                 if error.dispatched else "not_dispatched"]
        execution = ActionResult(action.type, STATUS_OK if error.execution_success else STATUS_FAILED,
                                 dispatched=error.dispatched, error_code=code).to_dict()
        self._session.record_step(step, ActionOutput(action), error.execution_success, notes=notes,
                                  execution_result=execution, usage_already_counted=True,
                                  **self._step_trace_flags)
        self._ledger.record(StepEntry(step=step, action=action.type,
                                     parameters=dict(action.parameters),
                                     outcome="ok" if error.execution_success else "failed" if error.dispatched else "rejected",
                                     note=code))
        self._session.mark_aborted(code)
        self._finished = True
        return StepResult(step, Image.new("RGB", (1, 1)), None, "", "", "", action,
                          "", code, error.execution_success, notes, None, 0.0, 0.0, True, code)

    def _action_fingerprint(self, action: Action) -> str:
        material = json.dumps({"type": action.type, "parameters": action.parameters,
                               "target": self._target_app}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _record_failed_dispatch(self, step, out, failure, **record) -> None:
        if failure.dispatch_unknown:
            self._uncertain_action = self._action_fingerprint(out.action)
        self._session.record_step(
            step, out, execution_success=False, usage_already_counted=True,
            notes=["device_recovery_required", "dispatch_result_unknown" if failure.dispatch_unknown else "dispatch_rejected"],
            execution_result=ActionResult(out.action.type, STATUS_FAILED,
                                          dispatched=failure.dispatch_unknown,
                                          error_code=failure.category).to_dict(),
            **{**self._step_trace_flags, **record})

    def _reserve_recovery_step(self, step: int, failure: DeviceFailure) -> int:
        if failure.dispatch_unknown and self._session._inflight is not None:
            # A final device safety check can fail after dispatch was attempted
            # but before a complete result exists. Retain that attempted step
            # without restoring its parameters as an executable prediction.
            from .action import ActionOutput

            out = ActionOutput(Action(self._session._inflight["action_type"]),
                               action_summary="设备操作派发结果不确定，必须先核对。")
            self._record_failed_dispatch(step, out, failure)
        if self._session.history and self._session.history[-1].step == step:
            self._current_step += 1
            return self._current_step
        return step

    def _pause_recovery(self, failure: DeviceFailure, count: int) -> None:
        if not self._can_recover:
            raise TargetAppRecoveryFailed(failure.reason, code=failure.category)
        if failure.dispatch_unknown:
            if self._unknown_pause_pending:
                raise TargetAppRecoveryFailed("设备连续两次没有确认操作结果，已停止，请检查目标界面。",
                                              code="dispatch_unresolved")
            self._unknown_pause_pending = True
        request = self.recovery_policy.request(failure, count)
        self._recovery_context.append(self._session.privacy.text(
            f"中断原因：{failure.category}。{request['reason']}"
            " 用户已选择继续；先重新观察，不恢复旧预测或批准。"
            + (" 此前派发结果不确定，必须核对，不能直接重复。" if failure.dispatch_unknown else "")))
        self._session.record_interaction(request)
        self._session.checkpoint("PAUSED", failure.category)
        self._session.require_checkpoint("before_recovery_pause")
        self._session._history_write("set_task_state", "PAUSED", failure.category)
        if not self.control.pause_for_recovery(request):
            raise RunStopped()
        self.control.checkpoint()
        self.recovery_policy.reset()
        self._session.checkpoint("RUNNING", "recovery_resumed")
        self._session.record_interaction({"type": "recovery_resumed", "category": failure.category,
                                          "fresh_observation_required": True})
        raise ReobserveRequired()

    def _recover_failure(self, failure: DeviceFailure) -> None:
        self._session.approved_pending.clear()
        self._checkpoint()
        if failure.category in {"target_app_crashed", "target_app_anr", "target_app_load_failed"}:
            self._recover_target_app(failure)
        if not self._can_recover:
            raise TargetAppRecoveryFailed(failure.reason, code=failure.category)
        pause, count = self.recovery_policy.failure(failure)
        self._session.record_interaction({"type": "device_recovery_attempt", "category": failure.category,
                                          "failures": count, "dispatch_unknown": failure.dispatch_unknown})
        if pause:
            self._pause_recovery(failure, count)
        remaining = self.recovery_policy.retry_delay_seconds
        while remaining > 0:
            self._checkpoint()
            interval = min(0.25, remaining)
            self.recovery_policy.sleep(interval)
            remaining -= interval
        self._checkpoint()
        raise ReobserveRequired()

    def _recover_target_app(self, failure: DeviceFailure) -> None:
        revision = self._checkpoint()
        target = self._target_app
        code = "target_app_load_failed" if failure.category == "target_app_load_failed" else "target_app_recovery_failed"
        if not target or target in self._target_reopens:
            raise TargetAppRecoveryFailed(failure.reason + "已尝试一次重新打开，任务结束。", code=code)
        self._check_takeover(check_nodes=True)
        self._checkpoint(revision)
        self._target_reopens.add(target)
        self._session.target_reopens.add(target)
        self._session.dispatch_started(Action(ACTION_OPEN, {"app_name": target}))
        self._session.record_interaction({"type": "target_app_reopen", "package": target,
                                          "category": failure.category, "attempt": 1})
        self._recovery_context.append(self._session.privacy.text(
            f"目标应用异常：{failure.category}。{failure.reason}已尝试一次重新打开目标应用；"
            "先重新观察当前页面，不重放旧预测或批准。"))
        reopened = False
        try:
            self.device.open_app(target)
            reopened = True
            if not self._session.dispatch_finished():
                raise CheckpointWriteError("after_dispatch", action=Action(ACTION_OPEN, {"app_name": target}),
                                           dispatched=True, execution_success=True)
            self._checkpoint(revision)
            self._check_takeover(check_nodes=True)
            if self._safe_current_app() != target:
                raise TargetAppRecoveryFailed("目标应用重新打开后未就绪。", code=code)
        except CheckpointWriteError as exc:
            if reopened and exc.action is None:
                raise CheckpointWriteError("after_dispatch", action=Action(ACTION_OPEN, {"app_name": target}),
                                           dispatched=True, execution_success=True) from None
            raise
        except (RunStopped, ReobserveRequired, ScreenCheckRequired, RecoveryRequired, TakeoverUnresolved):
            raise
        except Exception:
            raise TargetAppRecoveryFailed("目标应用重新打开失败。", code=code) from None
        raise ReobserveRequired()

    def _predict_with_retry(self, instruction, screenshot, session, step, revision):
        attempts = min(self.max_model_retries, 3) + 1
        for attempt in range(attempts):
            self._checkpoint(revision)
            self._check_takeover(check_nodes=True)
            self._prediction_attempts = attempt + 1
            try:
                with session.privacy.logs():
                    return self.reasoner.predict(instruction, screenshot, session.history)
            except VLMAPIError as exc:
                code = api_failure_code(exc)
                if code not in RETRYABLE_API_ERRORS or attempt + 1 >= attempts:
                    raise
                delay = self.model_retry_backoff_seconds * (2 ** attempt)
                session.record_interaction({
                    "type": "model_retry", "step": step, "attempt": attempt + 1,
                    "error_code": code, "delay_seconds": delay,
                })
                logger.warning(
                    "transient model error (%s), retrying in %.1fs (%d/%d)",
                    code, delay, attempt + 1, self.max_model_retries,
                )
                self._sleep(delay)
                self._checkpoint(revision)

    def _timeout_result(self, step, out=None, screenshot=None, screenshot_path=None) -> StepResult:
        from PIL import Image
        from .action import ActionOutput

        assert self._session is not None
        if out is None:
            out = ActionOutput(
                action=Action(type=ACTION_WAIT), raw_output="",
                action_summary="任务超时",
            )
        if screenshot is None:
            screenshot = Image.new("RGB", (1, 1))
        self._session.mark_aborted("task_timeout")
        self._finished = True
        self._session.record_interaction({"type": "task_timeout", "step": step})
        return StepResult(
            step=step, screenshot=screenshot, screenshot_path=screenshot_path,
            prompt_text="", raw_output="", reasoning_content="",
            action=out.action, screen_summary="", action_summary="任务超时",
            execution_success=None, notes=["task_timeout"], usage=None,
            reasoning_time=0.0, execution_time=0.0,
            terminal=True, terminal_reason="task_timeout",
        )

    def _checkpoint(self, revision: int | None = None) -> int | None:
        if self._session is not None:
            self._session.require_checkpoint()
        current = self.control.checkpoint(revision) if self.control else None
        set_revision = getattr(self.device, "set_control_revision", None)
        if current is not None and callable(set_revision):
            set_revision(current)
        return current

    def _settle_after_action(self) -> SettleOutcome | None:
        """等界面稳定;关闭自适应时退回固定等待。"""
        if not self.adaptive_settle:
            self._sleep(self.action_settle_seconds)
            return None
        if self.control is not None:
            mode, _ = self.control.snapshot()
            if mode != "running":
                # 用户接管/暂停期间不读设备,与原行为一致
                self._sleep(self.action_settle_seconds)
                return None
        outcome = wait_until_stable(
            self.device,
            quiet=self.settle_quiet_seconds,
            timeout=self.settle_timeout_seconds,
            poll=self.settle_poll_seconds,
            sleep=self._sleep,
            interrupted=self._settle_interrupted,
        )
        if outcome.interrupted:
            # 暂停/接管/终止:立即交还控制权,不再读取设备或补固定等待。
            logger.debug("settle interrupted after %.2fs", outcome.elapsed)
            return outcome
        if outcome.mode == "none":
            # 设备既不支持节点也不支持截图时,保底用固定等待
            self._sleep(self.action_settle_seconds)
            return None
        logger.debug("settle after action: %s", outcome)
        return outcome

    def _settle_interrupted(self) -> bool:
        """暂停、接管或终止期间立即停止等待,不再读取设备(PR-04)。"""
        if self.control is None:
            return False
        return self.control.snapshot()[0] != "running"

    def _sleep(self, seconds: float) -> None:
        if self.control:
            self.control.sleep(seconds)
        else:
            time.sleep(seconds)

    def _await_approved_foreground(self, target: str) -> bool:
        """Observe an already dispatched OPEN. Pausing or resuming cannot dispatch it a second time."""
        probe = getattr(self.device, "approved_launch_foreground", None)
        if not callable(probe):
            return False
        deadline = time.monotonic() + APP_LAUNCH_WAIT_SECONDS
        while True:
            if self.control and self.control.snapshot()[0] != "running":
                paused_at = time.monotonic()
                try:
                    self.control.checkpoint()  # Resume observation only; never resume an old model action.
                except RunStopped:
                    return False
                deadline += time.monotonic() - paused_at
            try:
                if probe() == target:
                    return True
            except Exception:
                pass  # A detached root or a failed read cannot confirm the launch.
            remaining = deadline - time.monotonic()
            if remaining <= 0 or (self._deadline is not None and time.monotonic() >= self._deadline):
                return False
            time.sleep(min(APP_LAUNCH_POLL_SECONDS, remaining))

    def _device_recovery_failure(self) -> DeviceFailure | None:
        probe = getattr(type(self.device), "recovery_status", None)
        if self._can_recover and callable(probe):
            status = self.device.recovery_status()
            if status in {"accessibility_unavailable", "device_disconnected"}:
                failure = classify_device_failure(DeviceError("Device is not ready", code=status))
                if self._session is not None and self._session._inflight is not None:
                    failure = replace(failure, dispatch_unknown=True)
                return failure
        return None

    def _check_takeover(self, *, check_nodes: bool = False) -> None:
        failure = self._device_recovery_failure()
        if failure is not None:
            raise RecoveryRequired(failure)
        decision = self._safety_policy.check_foreground(None, self._safe_current_app())
        if not decision.allowed:
            self._request_screen_takeover(decision.reason, decision.code)
        if self._credential_instruction_pending:
            if self.interaction is None:
                raise InteractionUnavailable()
            self._credential_instruction_pending = False
            self._session.record_interaction({"type": "credential_instruction_blocked"})
            reply = self.interaction({"type": "TAKE_OVER", "reason": "指令包含凭据，请手动完成验证；凭据不会交给模型输入"})
            if reply.get("status") == "stopped":
                raise RunStopped()
            raise ReobserveRequired()
        pending = self._pending_screen_check
        if pending is not None and not self._pending_screen_was_handled:
            self._pending_screen_was_handled = True
            # A transitional window can detach immediately after a dispatched
            # action. Require a fresh complete safety inspection before the
            # next read. Preserve an actual sensitive finding until takeover.
            if pending.status != "unknown":
                self._request_screen_takeover(pending.reason, pending.status)
        started = time.perf_counter()
        check = inspect_screen(self.device, check_nodes=check_nodes, require_complete=pending is not None)
        self._session.record_interaction({"type": "screen_safety_check", "status": check.status,
                                          "latency_ms": round((time.perf_counter() - started) * 1000, 3)})
        if check.status != "clear":
            self._request_screen_takeover(check.reason, check.status)
        self._pending_screen_check = None
        self._pending_screen_was_handled = False

    def _request_screen_takeover(self, reason: str, status: str = "sensitive") -> None:
        if status == "unknown":
            # The transport may disappear between the first readiness probe
            # and UI inspection. Reclassify only a confirmed outage; a ready
            # transport with an unknown screen still requires manual takeover.
            failure = self._device_recovery_failure()
            if failure is not None:
                self._unverified_screen_streak = 0
                raise RecoveryRequired(failure)
        if self.interaction is None:
            raise InteractionUnavailable()
        assert self._session is not None
        self._session.record_interaction({"type": "sensitive_screen", "status": status, "reason": reason})
        if status in {"unknown", "unknown_payment_method"}:
            self._unverified_screen_streak += 1
            if self._unverified_screen_streak >= 3:
                raise ReobserveRequired()
        else:
            self._unverified_screen_streak = 0
        # 同一块敏感界面反复出现时,"继续"并不能让流程前进:
        # 观察到的还是同一屏,又会回到这里。必须设上限,否则会死循环。
        signature = (status, reason)
        if signature == self._takeover_signature:
            self._takeover_streak += 1
        else:
            self._takeover_signature = signature
            self._takeover_streak = 1
        if self._takeover_streak > self.max_takeovers_per_step:
            self._session.record_interaction({
                "type": "takeover_unresolved", "status": status, "reason": reason,
                "count": self._takeover_streak,
            })
            raise TakeoverUnresolved(status, reason, self._takeover_streak)
        reply = self.interaction({"type": "TAKE_OVER", "reason": reason})
        if reply.get("status") == "stopped":
            raise RunStopped()
        # Every response, including "resumed", discards the old prediction.
        raise ReobserveRequired()

    def _stopped_result(self, step: int, reason: str = "user_stopped") -> StepResult:
        from PIL import Image

        assert self._session is not None
        if self.control:
            self.control.snapshot()
        explanation = ""
        if self.control and self.control.restart_requested:
            reason = "process_interrupted"
            self._session.mark_interrupted("restart_requested")
            self._session.record_interaction({"type": "interrupted", "reason": "restart_requested", "step": step})
        else:
            self._session.mark_aborted(reason)
            explanation = {"policy_prohibited_task": "该任务属于禁止自动执行范围，不能通过确认放行",
                           "policy_blocked_app": "不允许进入银行或支付黑名单应用"}.get(reason, "")
            self._session.record_interaction({"type": reason, "step": step, "reason": explanation})
        self._finished = True
        return StepResult(step, Image.new("RGB", (1, 1)), None, "", "", "",
                          Action(type=ACTION_WAIT), "", "用户终止任务" if reason == "user_stopped" else explanation or "当前入口不支持交互，请使用安卓 App", None, [], None,
                          0.0, 0.0, True, reason)

    def _emit(self, event_type: str, **data: Any) -> None:
        """向 EventBus 发射事件(如果已配置)。"""
        if self._event_bus:
            self._event_bus.emit(event_type, **data)

    def _arm_visual_fallback(self, requested: str, go_home: bool = False) -> str:
        """武装视觉兜底状态,返回写入历史的 note 文本。

        go_home=True 时先回桌面(OpenAppNotFound 升级路径;
        OpenAppNeedsVisual 路径由 AppLauncher 自己回桌面)。
        """
        if go_home:
            try:
                self.device.go_home()
            except (ScreenCheckRequired, RunStopped, ReobserveRequired):
                raise
            except Exception as exc:
                logger.warning("go_home before visual fallback failed: %s", exc)
        self._pending_visual_request = requested
        self._visual_baseline_app = self._safe_current_app()
        logger.info(
            "visual fallback armed: request=%r baseline=%s",
            self._pending_visual_request, self._visual_baseline_app,
        )
        return (
            f"❗ OPEN '{requested}' 失败(视觉兜底):应用索引中找不到该应用,"
            f"系统已回桌面。本步绝对不要再 OPEN,必须 CLICK 桌面图标"
            f"(找不到时 SCROLL 水平翻页或上滑打开应用抽屉)。"
        )

    def _safe_current_app(self) -> str | None:
        try:
            value = self.device.current_app()
            return value if isinstance(value, str) else None
        except Exception as exc:
            logger.warning("device.current_app() failed: %s", exc)
            return None

    def _safe_app_label(self, package: str) -> str | None:
        """包名 -> 显示名。设备层没有索引时返回 None,由 AppTracker 退回包名。"""
        resolve = getattr(self.device, "app_label", None)
        if not callable(resolve):
            return None
        try:
            value = resolve(package)
            return value if isinstance(value, str) else None
        except Exception as exc:
            logger.warning("device.app_label() failed: %s", exc)
            return None

    def _observe_app(self, session: Session, step: int) -> str:
        """记录本步前台应用,返回给模型的应用上下文(未启用时为空串)。"""

        package = self._safe_current_app()
        before = self._target_app
        policy = getattr(self.guard, "policy", None)
        decision = policy.check_foreground(before, package) if policy else None
        if decision is not None and not decision.allowed:
            self._pause_recovery(DeviceFailure(decision.code, decision.reason, retryable=False), 1)
        expected = self._expected_open_target
        if expected is not None and package:
            self._expected_open_target = None  # 只在拿到有效前台的观察里消费
        if self._unexpected_foreground is not None:
            approved_return = (package is not None and
                               (package == expected or
                                (self._unexpected_anchor is not None and package == self._unexpected_anchor)))
            if approved_return:
                self._unexpected_foreground = None
                self._unexpected_anchor = None
            elif package is not None:
                return (f"注意：前台仍是意外应用 {package}。请先返回原应用；"
                        "在确认之前不会把它当作任务目标。")
            else:
                return ""
        unexpected = False
        if expected is not None and package and package != expected:
            unexpected = True
        elif (expected is None and before and package and package != before
              and not is_desktop_package(package)
              and package not in {"android", "com.android.systemui", "com.seetouch.app"}
              and "permissioncontroller" not in package):
            unexpected = True
        if unexpected:
            # 未批准的第三方前台（#92）：先让用户确认，再把它当作新目标继续。
            session.record_interaction({"type": "unexpected_foreground", "step": step,
                                        "from": before, "to": package})
            self._unexpected_foreground = package
            self._unexpected_anchor = before
            # 借鉴 Codex：把异常状态交给模型判断，而不是硬接管。
            note = (f"注意：前台从 {before} 意外切到 {package}。如果不是你主动打开的，"
                    "请先返回原应用；不要在原应用之外继续操作。")
            return note
        if package and not is_desktop_package(package) and package not in {
                "android", "com.android.systemui", "com.seetouch.app"} and "permissioncontroller" not in package:
            self._target_app = package
            if session.target_package != package:
                session.target_package = package
                session.checkpoint()
        tracker = self._app_tracker
        if tracker is None:
            return ""
        switch = tracker.observe(package)
        if switch is not None:
            session.record_interaction({
                "type": "app_switch", "step": step,
                "from": switch.before.package, "to": switch.after.package,
                "from_label": switch.before.label, "to_label": switch.after.label,
                "left_screen_summary": switch.left_summary,
            })
            logger.info(
                "app switch at step %d: %s -> %s",
                step, switch.before.package, switch.after.package,
            )
        return tracker.prompt_note(switch)

    def _remember_screen_summary(self, summary: str) -> None:
        if self._app_tracker is not None:
            self._app_tracker.record_summary(summary)

    def _current_app_label(self) -> str:
        tracker = self._app_tracker
        if tracker is None or tracker.current is None:
            return ""
        return tracker.current.label

    def _read_ui_context(self) -> str:
        decision = self._safety_policy.check_foreground(None, self._safe_current_app())
        if not decision.allowed:
            self._request_screen_takeover(decision.reason, decision.code)
        read = getattr(self.device, "ui_context", None)
        if not callable(read):
            return ""
        try:
            value = read()
            return value if isinstance(value, str) else ""
        except ScreenCheckRequired:
            raise
        except Exception as exc:
            logger.warning("ui_context failed: %s", exc)
            return ""

    def _handle_popup(
        self,
        task: Task,
        session: Session,
        step: int,
        ui_context: str,
        revision: int | None,
    ) -> tuple[str, str]:
        """识别弹窗;安全弹窗自动关闭,其余返回给模型处理的提示。

        Returns:
            (给模型的提示, 处理后的 ui_context)。自动关闭成功时提示为空。
        """
        if not ui_context:
            return "", ui_context
        package = self._safe_current_app()
        popup = detect_popup(ui_context, package)
        if popup is None:
            return "", ui_context

        if not self._unknown_pause_pending and should_auto_dismiss(popup, task.instruction):
            attempts = self._popup_attempts.get(popup.signature, 0)
            if attempts < self.max_popup_dismissals:
                self._popup_attempts[popup.signature] = attempts + 1
                return self._dismiss_popup(popup, session, step, revision)

        session.record_interaction({
            "type": "popup", "step": step, "kind": popup.kind,
            "package": popup.package, "action": "surface",
            "signature": popup.signature,
            "buttons": [n.label for n in popup.buttons],
        })
        logger.info(
            "popup surfaced at step %d: kind=%s package=%s",
            step, popup.kind, popup.package,
        )
        return popup_hint(popup), ui_context

    def _dismiss_popup(
        self,
        popup,
        session: Session,
        step: int,
        revision: int | None,
    ) -> tuple[str, str]:
        node = popup.dismiss
        assert node is not None
        before_fg = self._safe_current_app()
        self._check_takeover(check_nodes=True)
        self._checkpoint(revision)
        status, dispatched, error_code = STATUS_OK, True, None
        transport_failure = None
        t0 = time.perf_counter()
        action = Action(ACTION_CLICK, {"point": [node.center[0], node.center[1]]})
        session.dispatch_started(action)
        try:
            self.device.click(node.center[0], node.center[1])
        except (RunStopped, ReobserveRequired, ScreenCheckRequired, RecoveryRequired):
            raise
        except Exception as exc:
            status, dispatched, error_code = STATUS_FAILED, classify_device_failure(exc, "dispatch").dispatch_unknown, "popup_click_failed"
            failure = self._device_recovery_failure()
            if failure is not None:
                transport_failure = replace(failure, dispatch_unknown=True)
                dispatched, error_code = True, failure.category
            logger.warning("popup dismiss failed at step %d: %s", step, exc)
        if status == STATUS_OK:
            # A known completed click is distinct from a later read failure.
            # Save that fact before post-action observation can lose transport.
            session.record_interaction({"type": "popup_dispatch", "step": step,
                                        "execution": {"action_type": ACTION_CLICK,
                                                      "status": status, "dispatched": True}})
            if not session.dispatch_finished() or session.checkpoint_failed:
                raise CheckpointWriteError("after_dispatch", action=action,
                                           dispatched=True, execution_success=True)
        if dispatched:
            self._settle_after_action()

        after_ctx, after_fg = "", None
        remaining, effect = popup, EFFECT_NOT_CHECKED
        interrupted = RecoveryRequired(transport_failure) if transport_failure is not None else None
        mode, current = self.control.snapshot() if self.control else ("running", revision)
        if mode == "running" and current == revision and interrupted is None:
            try:
                self._check_takeover(check_nodes=True)
                self._checkpoint(revision)
                after_ctx = self._session.privacy.text(self._read_ui_context())
                after_fg = self._safe_current_app()
                remaining = detect_popup(after_ctx, after_fg)
                if dispatched:
                    effect = EFFECT_CHANGED if remaining is None or remaining.signature != popup.signature else EFFECT_UNCHANGED
            except (RunStopped, ReobserveRequired, InteractionUnavailable, ScreenCheckRequired,
                    RecoveryRequired, CheckpointWriteError) as exc:
                # Preserve the real dispatched result even when the new screen
                # requires takeover. Never replay this click on recovery.
                interrupted = exc

        result = ActionResult(
            action_type=ACTION_CLICK,
            status=status,
            dispatched=dispatched,
            effect=effect,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            error_code=error_code,
            detail=f"popup:{popup.kind}",
            foreground_before=before_fg,
            foreground_after=after_fg,
        )
        session.record_interaction({
            "type": "popup", "step": step, "kind": popup.kind,
            "package": popup.package, "action": "dismiss",
            "signature": popup.signature, "target": node.label,
            "point": [node.center[0], node.center[1]],
            "execution": result.to_dict(),
        })
        if not session.dispatch_finished() or session.checkpoint_failed:
            raise CheckpointWriteError("after_dispatch", action=action,
                                       dispatched=dispatched, execution_success=result.ok)
        logger.info(
            "popup dismiss at step %d: kind=%s target=%s effect=%s",
            step, popup.kind, node.label, effect,
        )
        if interrupted is not None:
            if isinstance(interrupted, RecoveryRequired) and dispatched:
                # An uncertain dismissal must not be automatically repeated.
                self._popup_attempts[popup.signature] = self.max_popup_dismissals
                self._uncertain_action = self._action_fingerprint(action)
            raise interrupted
        if effect == EFFECT_CHANGED:
            return "", after_ctx
        # 没关掉(或设备报错)就交给模型,避免反复点同一位置
        return popup_hint(remaining or popup), after_ctx

    def _device_screen_size(
        self, screenshot, raw_size: tuple[int, int] | None = None,
    ) -> tuple[int, int]:
        """设备真实分辨率（节点 bounds 用的是像素，必须按它归一化）。"""
        try:
            size = self.device.screen_size()
            width, height = int(size[0]), int(size[1])
            if width > 0 and height > 0:
                return (width, height)
        except Exception:
            pass
        # 截图已被缩到 720 宽时不能用它归一化像素 bounds，优先用缩放前的尺寸。
        if raw_size is not None:
            try:
                width, height = int(raw_size[0]), int(raw_size[1])
                if width > 0 and height > 0:
                    return (width, height)
            except Exception:
                pass
        try:
            return (int(screenshot.size[0]), int(screenshot.size[1]))
        except Exception:
            return (0, 0)

    def _observation_geometry(self) -> tuple[int, int, int] | None:
        """本步观测所用的坐标空间,写进 trace 便于复盘坐标问题。"""
        observation = self._observation
        if observation is None or observation.screen_size[0] <= 0:
            return None
        return observation.screen_geometry

    def _device_screen_geometry(
        self, screenshot, raw_size: tuple[int, int] | None = None,
    ) -> tuple[int, int, int]:
        """当前坐标空间 (width, height, rotation)。设备不支持时 rotation 记为 0。"""
        reader = getattr(self.device, "screen_geometry", None)
        if callable(reader):
            try:
                value = reader()
                if isinstance(value, (tuple, list)) and len(value) >= 3:
                    width, height, rotation = int(value[0]), int(value[1]), int(value[2])
                    if width > 0 and height > 0:
                        return (width, height, rotation % 4)
            except Exception as exc:
                logger.debug("screen_geometry unavailable: %s", exc)
        width, height = self._device_screen_size(screenshot, raw_size)
        return (width, height, 0)

    def _build_observation(
        self, screenshot, raw_size: tuple[int, int] | None = None,
    ) -> Observation:
        """取这一帧的结构化观测；设备不支持时返回空观测（纯视觉链路照常工作）。"""
        width, height, rotation = self._device_screen_geometry(screenshot, raw_size)
        screen = (width, height)
        ime_visible = self._read_ime_visible()
        read = getattr(self.device, "ui_elements", None)
        if callable(read):
            try:
                elements = read()
            except ScreenCheckRequired:
                raise
            except Exception as exc:
                logger.warning("ui_elements failed: %s", exc)
                elements = None
            if isinstance(elements, list) and elements:
                try:
                    return build_observation(
                        elements=self._session.privacy.clean(elements),
                        screen_size=screen,
                        screen_rotation=rotation,
                        ime_visible=ime_visible,
                    )
                except Exception as exc:
                    logger.warning("observation build failed: %s", exc)
        return Observation(screen_size=screen, screen_rotation=rotation, ime_visible=ime_visible)

    def _read_ime_visible(self) -> bool | None:
        """软键盘是否可见;设备不提供时返回 None(模型仍可从截图判断)。"""
        read = getattr(self.device, "ime_visible", None)
        if not callable(read):
            return None
        try:
            value = read()
        except ScreenCheckRequired:
            raise
        except Exception as exc:
            logger.debug("ime_visible unavailable: %s", exc)
            return None
        return value if isinstance(value, bool) else None

    def _read_focused_text(self) -> str | None:
        read = getattr(self.device, "focused_text", None)
        if not callable(read):
            return None
        try:
            value = read()
            return self._session.privacy.text(value) if isinstance(value, str) else None
        except ScreenCheckRequired:
            raise
        except Exception as exc:
            logger.warning("focused_text failed: %s", exc)
            return None

    def _safe_action_result(self, action: Action, **kwargs) -> ActionResult:
        try:
            return self._build_action_result(action, **kwargs)
        except ScreenCheckRequired as exc:
            self._pending_screen_check = exc.check
            return ActionResult(action_type=action.type, status=STATUS_OK, dispatched=True,
                                latency_ms=kwargs["latency_ms"], detail="已派发；界面变化，未回读")

    def _build_action_result(
        self,
        action: Action,
        *,
        success: bool,
        before_ctx: str,
        before_fg: str | None,
        reject_code: str | None,
        error_code: str | None,
        error_detail: str,
        latency_ms: int,
        revision: int | None = None,
        dispatch_unknown: bool = False,
    ) -> ActionResult:
        """把“执行是否成功”和“界面是否真的变化”合并成结构化结果。"""
        if success and reject_code:
            # 控制流程已接管(候选反馈/视觉兜底),但应用并没有被启动
            return ActionResult(
                action_type=action.type,
                status=STATUS_REJECTED,
                dispatched=False,
                latency_ms=latency_ms,
                error_code=reject_code,
                detail="应用未启动,已转为候选反馈或视觉兜底",
                foreground_before=before_fg,
            )
        if not success:
            return ActionResult(
                action_type=action.type,
                status=STATUS_FAILED,
                dispatched=dispatch_unknown or error_code == "target_app_launch_unconfirmed",
                effect=EFFECT_UNKNOWN if error_code == "target_app_launch_unconfirmed" else EFFECT_NOT_CHECKED,
                latency_ms=latency_ms,
                error_code=error_code or "execution_failed",
                detail=error_detail,
                foreground_before=before_fg,
            )
        if not self.validate_effects:
            return ActionResult(
                action_type=action.type,
                status=STATUS_OK,
                dispatched=True,
                latency_ms=latency_ms,
            )
        if self.control and (self.control.snapshot()[0] != "running" or
                             (revision is not None and self.control.snapshot()[1] != revision)):
            # The already-dispatched gesture may finish, but user control must
            # also suspend the newly added post-action observation/readback.
            return ActionResult(action_type=action.type, status=STATUS_OK, dispatched=True,
                                latency_ms=latency_ms, detail="已派发；暂停或接管期间不读取执行后的界面")
        foreground = self._safety_policy.check_foreground(before_fg, self._safe_current_app())
        if not foreground.allowed:
            self._session.record_interaction({"type": "policy_foreground_blocked", "code": foreground.code})
            return ActionResult(action_type=action.type, status=STATUS_OK, dispatched=True,
                                latency_ms=latency_ms, detail="已派发；进入受限应用，未回读界面")
        check = inspect_screen(self.device)
        if check.status != "clear":
            # Do not report a rollback or discard a gesture that already ran.
            self._pending_screen_check = check
            self._session.record_interaction({"type": "post_action_read_blocked", "status": check.status})
            return ActionResult(action_type=action.type, status=STATUS_OK, dispatched=True,
                                latency_ms=latency_ms, detail="已派发；界面需人工检查，未回读")
        if action.type == ACTION_TYPE:
            try:
                readback = self._read_focused_text()
            except ScreenCheckRequired as exc:
                self._pending_screen_check = exc.check
                return ActionResult(action_type=action.type, status=STATUS_OK, dispatched=True,
                                    latency_ms=latency_ms, detail="已派发；焦点变化，未回读")
            effect, detail = evaluate_effect(
                action,
                before_ctx="",
                after_ctx="",
                before_fg=None,
                after_fg=None,
                readback=readback,
            )
            return ActionResult(
                action_type=action.type, status=STATUS_OK, dispatched=True,
                effect=effect, latency_ms=latency_ms, detail=detail,
            )
        if action.type in EFFECT_OBSERVED_ACTIONS:
            after_ctx = self._session.privacy.text(self._read_ui_context())
            after_fg = self._safe_current_app()
            effect, detail = evaluate_effect(
                action,
                before_ctx=before_ctx,
                after_ctx=after_ctx,
                before_fg=before_fg,
                after_fg=after_fg,
            )
            return ActionResult(
                action_type=action.type, status=STATUS_OK, dispatched=True,
                effect=effect, latency_ms=latency_ms, detail=detail,
                foreground_before=before_fg, foreground_after=after_fg,
            )
        if action.type == ACTION_OPEN:
            return open_result(action, latency_ms)
        return ActionResult(
            action_type=action.type,
            status=STATUS_OK,
            dispatched=True,
            latency_ms=latency_ms,
        )

    def _premature_completion(self, task, session) -> bool:
        if not _instruction_is_multi_step(task.instruction):
            return False
        meaningful = {"CLICK", "LONG_PRESS", "TYPE", "SCROLL", "BACK", "HOME"}
        return not any(record.action.type in meaningful for record in session.history)

    def _observe_screen_change(self, screenshot, ui_context: str) -> int:
        # 有结构节点时用结构签名（忽略焦点等瞬时抖动），否则退回文本/像素摘要
        signature = self._observation.signature if self._observation else ""
        if not signature:
            if ui_context:
                payload = ui_context.encode("utf-8")
            else:
                width, height = screenshot.size
                body = screenshot.convert("L").crop((0, int(height * 0.1), width, height))
                payload = body.resize((32, 32)).tobytes()
            signature = hashlib.sha1(payload).hexdigest()
        if signature == self._last_screen_signature:
            self._no_change_streak += 1
        else:
            self._no_change_streak = 1
            self._last_screen_signature = signature
        return self._no_change_streak

    # 推理期间屏幕几何连续变化超过这个次数,按设备不稳定处理,避免无限重观察。
    MAX_GEOMETRY_REOBSERVES = 3

    def _ensure_screen_geometry(self, action: Action) -> None:
        """坐标类动作派发前确认几何未变。

        模型推理要几秒,期间可能旋转/折叠/分屏。归一化坐标来自旧布局,
        继续点击会落到错误位置;这里发现变化就重新观察。
        """
        if action.type not in (ACTION_CLICK, ACTION_LONG_PRESS, ACTION_SCROLL):
            return
        refresh = getattr(self.device, "refresh_screen_geometry", None)
        if not callable(refresh):
            return
        observation = self._observation
        if observation is None or observation.screen_size[0] <= 0:
            return
        try:
            current = refresh()
        except Exception as exc:
            logger.warning("refresh_screen_geometry failed: %s", exc)
            return
        if not isinstance(current, (tuple, list)) or len(current) < 3:
            return
        try:
            width, height = int(current[0]), int(current[1])
            rotation = int(current[2]) % 4
        except (TypeError, ValueError):
            return
        if (width, height, rotation) == observation.screen_geometry:
            self._geometry_reobserves = 0
            return
        self._geometry_reobserves += 1
        logger.info(
            "screen geometry changed before step %d: %s -> %s",
            self._current_step, observation.screen_geometry, (width, height, rotation),
        )
        if self._session is not None:
            self._session.record_interaction({
                "type": "geometry_changed",
                "step": self._current_step,
                "expected": list(observation.screen_geometry),
                "current": [width, height, rotation],
                "executed": False,
            })
        if self._geometry_reobserves > self.MAX_GEOMETRY_REOBSERVES:
            raise DeviceError(
                "screen geometry keeps changing; refusing to click on a stale layout"
            )
        raise ReobserveRequired()

    def _execute(self, action: Action) -> str | None:
        self._ensure_screen_geometry(action)
        if action.type == ACTION_CLICK:
            x, y = action.parameters["point"]
            self.device.click(int(x), int(y))
        elif action.type == ACTION_LONG_PRESS:
            x, y = action.parameters["point"]
            self.device.long_press(int(x), int(y))
        elif action.type == ACTION_TYPE:
            return self.device.type_text(action.parameters["text"])
        elif action.type == ACTION_ENTER:
            self.device.press_enter()
        elif action.type == ACTION_SCROLL:
            start = tuple(action.parameters["start_point"])
            end = tuple(action.parameters["end_point"])
            self.device.scroll(start, end)
        elif action.type == ACTION_OPEN:
            if not self._approved_open_target:
                raise RuntimeError("OPEN has no approved target")
            return self.device.open_resolved_app(self._approved_open_target)
        elif action.type == ACTION_BACK:
            self.device.back()
        elif action.type == ACTION_HOME:
            self.device.go_home()
        elif action.type == ACTION_WAIT:
            seconds = action.parameters.get("seconds", 1.5)
            seconds = max(0.5, min(5.0, float(seconds)))  # 兜底:0.5-5 秒
            logger.info("WAIT %.1fs", seconds)
            self._sleep(seconds)
        elif action.type in (ACTION_COMPLETE, ACTION_FAIL):
            pass
        else:
            raise DeviceError(f"unknown action type: {action.type}")


class InteractionUnavailable(Exception):
    """A noninteractive host must stop safely rather than guess or claim completion."""


def _usage_tokens(usage: dict[str, Any] | None) -> int:
    """从 usage 字典里取本步 token 总数（缺失字段按 0 计）。"""
    if not usage:
        return 0
    try:
        return int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
    except (TypeError, ValueError):
        return 0


_FOLDER_SUBMITTED = "已在系统文件管理器确认新建指定名称的文件夹"


def _requested_folder(instruction: str) -> str:
    if re.search(r"已有则|已存在则|不存在.{0,4}(?:创建|新建)|若无则", instruction):
        return ""
    match = re.search(r"(?:新建|创建)(?:一个)?(?:名为|名称为|叫做?)\s*[‘“\"']?([^‘’“”\"'，。/]+?)[’”\"']?\s*的?文件夹", instruction)
    return match.group(1).strip() if match else ""


def _folder_submit(name, observation, point) -> bool:
    if not name or not observation or not point:
        return False
    nodes = observation.nodes
    return (any(n.resource.rsplit("/", 1)[-1] == "alertTitle" and
                n.text.strip().casefold() in {"新建文件夹", "创建文件夹", "new folder"} for n in nodes)
            and any(n.editable and not n.password and n.text == name for n in nodes)
            and any(n.clickable and n.resource.rsplit("/", 1)[-1] == "button1"
                    and n.contains(point, observation.screen_size) for n in nodes))


def _instruction_is_multi_step(instruction: str) -> bool:
    text = instruction or ""
    markers = ("然后", "再", "并", "进入", "开启", "关闭", "返回", "找到")
    return any(marker in text for marker in markers) or sum(
        text.count(verb) for verb in ("打开", "点击", "输入", "开启", "关闭")
    ) >= 2
