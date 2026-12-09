"""Session:管理一次任务执行的历史、产物落盘、统计。"""

from __future__ import annotations

import json
import logging
import time
import threading
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from PIL import Image

from ..core.action import Action, ActionOutput
from ..harness.ledger import same_action
from ..reasoning.base import StepRecord
from .task import Task
from .outcome import failure_code
from ..safety.privacy import CredentialRedactor


logger = logging.getLogger(__name__)


class CheckpointWriteError(RuntimeError):
    """A required restart record failed; this is not a device failure.

    Only stable metadata is exposed in the exception message. An action/result
    may be carried in memory so the Runner can report a real dispatched action.
    """

    def __init__(self, stage: str, *, action: Action | None = None,
                 dispatched: bool = False, execution_success: bool | None = False):
        super().__init__(f"checkpoint_write_failed ({stage}); task execution stopped")
        self.stage = stage
        self.action = action
        self.dispatched = dispatched
        self.execution_success = execution_success


@dataclass
class StepResult:
    """Runner 单步执行的完整可观测数据包。

    CLI 和调试器都通过此数据类获取每步结果。
    """

    step: int
    screenshot: Image.Image
    screenshot_path: Path | None
    prompt_text: str
    raw_output: str
    reasoning_content: str
    action: Action
    screen_summary: str
    action_summary: str
    execution_success: bool | None
    notes: list[str]
    usage: dict[str, Any] | None
    reasoning_time: float
    execution_time: float
    terminal: bool
    terminal_reason: str | None = None


@dataclass
class RunResult:
    task_id: str
    instruction: str
    total_steps: int
    completed: bool
    aborted_reason: str | None = None
    runs_dir: str = ""
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    elapsed_seconds: float = 0.0
    reason_code: str | None = None
    answer: str = ""
    answer_source_step: int | None = None
    answer_screenshot: str | None = None
    used_memory_ids: list[str] = field(default_factory=list)
    learned_memory_id: str | None = None
    learning_status: str = "disabled"
    memory_suggestions: list[dict] = field(default_factory=list)
    reasoner: str | None = None
    model_id: str | None = None
    terminal_reason: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    total_tokens: int = 0
    total_cached_tokens: int = 0
    history_status: str = "saved"
    history_error: str = ""
    epoch: str = ""
    parent_task_id: str | None = None
    status: str = ""


class Session:
    """一次任务执行的上下文。

    目录布局:
        <runs_dir>/<task_id>/
            step_001.png
            step_002.png
            ...
            trace.jsonl        # 每行一个 step record(JSON)
            summary.json       # 任务总结(任务完成或终止时写入)
    """

    def __init__(self, task: Task, base_dir: Path | str, metadata: dict[str, Any] | None = None):
        self.privacy = CredentialRedactor(task.instruction)
        self._io_lock = threading.RLock()
        self.task = replace(task, instruction=self.privacy.text(task.instruction))
        self.metadata = dict(metadata or {})
        self.phase_timings: dict[str, float] = {}
        self.dir = Path(base_dir) / task.task_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.trace_path = self.dir / "trace.jsonl"
        self.summary_path = self.dir / "summary.json"
        self.history: list[StepRecord] = []
        self._completed: bool = False
        self._aborted_reason: str | None = None
        self._interrupted = False
        self._start_ts: float = time.time()
        self._tokens_in: int = 0
        self._tokens_out: int = 0
        self._cached_tokens: int = 0
        self._pending_interactions: list[dict[str, Any]] = []
        self._screenshots: dict[int, Path] = {}
        self._answer = ""
        self._answer_source_step: int | None = None
        self._answer_screenshot: str | None = None
        self.used_memory_ids: list[str] = []
        self.learned_memory_id: str | None = None
        self.learning_status = "disabled"
        self.memory_suggestions: list[dict] = []
        self._history = None
        self._history_errors: list[str] = []
        self.epoch = uuid.uuid4().hex
        self.parent_task_id: str | None = None
        self.dispatched_fingerprints: set[str] = set()
        # 已批准但尚未派发的动作指纹与对应的批准范围摘要。仅存内存。
        self.approved_pending: dict[str, str] = {}
        self.target_package: str | None = None
        self.target_reopens: set[str] = set()
        self._checkpoint_status = "RUNNING"
        self._checkpoint_reason = ""
        # Latch failure for this execution epoch. A later best-effort state save
        # must not silently authorize more device actions after lost metadata.
        self.checkpoint_failed = False
        self._inflight: dict | None = None
        try:
            from ..history import HistoryStore

            self._history = HistoryStore(base_dir)
            self._history.start_task(
                self.task.task_id, self.task.instruction, self.metadata, self._start_ts
            )
        except Exception as exc:
            self._history_problem("history_database_unavailable", exc)
        self.checkpoint()

    def checkpoint(self, status: str | None = None, reason: str | None = None) -> bool:
        """Return whether this save succeeded; cleanup/state callers never raise.

        Persist only restart metadata, never a prediction, credential or approval.
        Failure is latched separately from the execution outcome for this epoch.
        """
        from .recovery import CHECKPOINT_VERSION, write_checkpoint
        with self._io_lock:
            if status:
                self._checkpoint_status = status
            if reason is not None:
                self._checkpoint_reason = reason
            payload = {"version": CHECKPOINT_VERSION, "task_id": self.task.task_id,
                       "instruction": self.task.instruction, "max_steps": self.task.max_steps,
                       "epoch": self.epoch, "parent_task_id": self.parent_task_id,
                       "status": self._checkpoint_status, "reason": self._checkpoint_reason,
                       "updated_at": time.time(), "current_step": max((r.step for r in self.history), default=0),
                       "inflight": self._inflight,
                       "target_package": self.target_package,
                       "target_reopens": sorted(self.target_reopens),
                       "dispatched_fingerprints": sorted(self.dispatched_fingerprints)}
            try:
                # Keep the session's own addressing and control fields intact.
                # Free text still uses the full storage redactor.
                text = self.privacy.artifact({"instruction": payload["instruction"], "reason": payload["reason"]})
                write_checkpoint(self.dir.parent, {**payload, **text})
            except Exception as exc:
                self.checkpoint_failed = True
                self._history_problem("checkpoint_write_failed", exc)
                return False
            return True

    def require_checkpoint(self, stage: str = "before_dispatch") -> None:
        """Fail closed at an execution boundary, without retrying an old action."""
        if self.checkpoint_failed:
            raise CheckpointWriteError(stage)

    def dispatch_started(self, action: Action, fingerprint: str | None = None) -> None:
        # Write ahead of the adapter call. A process death between this write
        # and the completed trace leaves an explicitly uncertain side effect.
        with self._io_lock:
            if self.checkpoint_failed:
                raise CheckpointWriteError("before_dispatch", action=action)
            previous = self._inflight
            already_recorded = fingerprint in self.dispatched_fingerprints
            self._inflight = {"action_type": action.type, "dispatched": "unknown"}
            if fingerprint:
                self.dispatched_fingerprints.add(fingerprint)
            if not self.checkpoint():
                # No adapter call has occurred. Keep any earlier uncertainty,
                # but do not claim this proposed action was dispatched.
                self._inflight = previous
                if fingerprint and not already_recorded:
                    self.dispatched_fingerprints.discard(fingerprint)
                raise CheckpointWriteError("before_dispatch", action=action)

    def dispatch_finished(self) -> bool:
        """Save a completed dispatch; callers retain its real execution result."""
        with self._io_lock:
            self._inflight = None
            return self.checkpoint()

    def restore_context(self, checkpoint) -> None:
        """Copy completed observations into a new run, never executable decisions."""
        self.parent_task_id = checkpoint.task_id
        self.target_package = checkpoint.target_package
        self.target_reopens.update(checkpoint.target_reopens)
        # Preserve a warning through repeated restarts before a new observation.
        # This contains no executable parameters and grants no old approval.
        self._inflight = ({"action_type": checkpoint.inflight["action_type"], "dispatched": "unknown"}
                          if checkpoint.inflight else None)
        for item in checkpoint.steps:
            action = Action(str(item.get("action_type", "WAIT")), dict(item.get("parameters") or {}))
            record = StepRecord(step=int(item["step"]), action=action,
                                screen_summary=str(item.get("screen_summary") or ""),
                                action_summary=str(item.get("action_summary") or ""),
                                execution_success=item.get("execution_success"),
                                notes=list(item.get("notes") or []) + ["historical_context_only"],
                                execution_result=item.get("execution"), app=str(item.get("app") or ""))
            self.history.append(record)
            self._accumulate_usage(item.get("usage"))
            self._append_trace(record, None, item.get("usage"),
                               ui_nodes_read=bool(item.get("ui_nodes_read", False)),
                               node_assist_used=bool(item.get("node_assist_used", False)))
        # Carry conservative duplicate warnings, never a previous approval.
        self.dispatched_fingerprints.update(checkpoint.dispatched_fingerprints)
        # Restore explicit task facts, never confirmation/takeover authority.
        for event in checkpoint.events:
            if event.get("type") == "user_answer" and isinstance(event.get("answer"), str):
                self.record_interaction({"type": "user_answer", "question": str(event.get("question") or ""),
                                         "answer": event["answer"], "historical_context": True})
        self.record_interaction({"type": "process_resumed", "parent_task_id": checkpoint.task_id,
                                 "epoch": self.epoch, "previous_epoch": checkpoint.epoch,
                                 "discarded_inflight": bool(checkpoint.inflight),
                                 "fresh_observation_required": True})
        self.checkpoint("RUNNING", "process_resumed")

    def _history_problem(self, code: str, exc: Exception) -> None:
        if code not in self._history_errors:
            self._history_errors.append(code)
        logger.warning("task history storage incomplete (%s): %s", code,
                       self.privacy.artifact(str(exc)))

    def _history_write(self, method: str, *args) -> None:
        if self._history is None:
            return
        try:
            outcome = getattr(self._history, method)(self.task.task_id, *args)
            if isinstance(outcome, dict) and outcome.get("ok") is False:
                raise OSError(outcome.get("error", "history write failed"))
        except Exception as exc:
            self._history_problem("history_database_write_failed", exc)

    # ----------------------- 保存产物 -----------------------

    def save_screenshot(self, step: int, image: Image.Image, attempt: int = 0) -> Path:
        suffix = f"_retry_{attempt}" if attempt else ""
        path = self.dir / f"step_{step:03d}{suffix}.png"
        image.save(path, format="PNG")
        self._screenshots[step] = path
        self._history_write("add_screenshot", step, attempt, str(path))
        return path

    def set_answer(self, parameters: dict[str, Any], current_step: int) -> None:
        self._answer = self.privacy.text(parameters.get("answer", parameters.get("text", "")) or "")
        if not self._answer:
            return
        source = parameters.get("source_step", current_step)
        # Never invent an evidence image for a missing/future source step.
        if source not in self._screenshots:
            self.record_interaction({"type": "invalid_answer_source", "step": current_step, "requested_step": source})
            return
        self._answer_source_step = source
        path = self._screenshots.get(source)
        self._answer_screenshot = str(path) if path else None

    def record_interaction(self, event: dict[str, Any]) -> None:
        """Questions/control boundaries only; never records a human's device operations."""
        with self._io_lock:
            record = self.privacy.clean({
                "timestamp": time.time(), "event_id": uuid.uuid4().hex, **event
            })
            self._pending_interactions.append(record)
            try:
                with (self.dir / "interactions.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(self.privacy.artifact(record), ensure_ascii=False) + "\n")
            except Exception as exc:
                self._history_problem("interaction_file_write_failed", exc)
            self._history_write("save_interaction", record)
            state = {"paused": "PAUSED", "running": "RUNNING", "waiting_user": "WAITING_USER",
                     "takeover_start": "TAKEOVER", "stopped": "STOPPED",
                     "user_stopped": "STOPPED", "interrupted": "INTERRUPTED"}.get(record.get("type"))
            if state:
                reason = str(record.get("reason") or "")
                changed = state != self._checkpoint_status or reason != self._checkpoint_reason
                if changed:
                    self.checkpoint(state, reason)
                if state == "INTERRUPTED" and changed:
                    self._history_write("set_task_state", state, "restart_requested")

    def record_step(
        self,
        step: int,
        action_out: ActionOutput,
        execution_success: bool | None,
        notes: list[str] | None = None,
        screenshot_path: Path | None = None,
        reasoning_time: float = 0.0,
        execution_time: float = 0.0,
        usage_already_counted: bool = False,
        ui_context: str = "",
        screen_unchanged_streak: int = 1,
        execution_result: dict[str, Any] | None = None,
        app: str = "",
        screen_geometry: tuple[int, int, int] | None = None,
        ui_nodes_read: bool = False,
        node_assist_used: bool = False,
    ) -> StepRecord:
        action_out = self.privacy.output(action_out)
        notes = self.privacy.clean(list(notes or []))
        if action_out.parse_error:
            snippet = " ".join((action_out.raw_output or "").split())[:160]
            notes.append(
                "上一次输出不是合法动作 JSON："
                f"{snippet}；下一步只输出一个 JSON 对象，不要解释。"
            )
        if not self.history and self.used_memory_ids:
            notes.append("本次匹配记忆：" + ", ".join(self.used_memory_ids))
        record = StepRecord(
            step=step,
            action=action_out.action,
            screen_summary=action_out.screen_summary,
            action_summary=action_out.action_summary,
            execution_success=execution_success,
            raw_output=action_out.raw_output,
            notes=notes,
            execution_result=self.privacy.clean(execution_result),
            app=app,
        )
        self.history.append(record)
        if not usage_already_counted:
            self._accumulate_usage(action_out.usage)
        self._append_trace(
            record, screenshot_path, action_out.usage,
            prompt_text=action_out.prompt_text,
            reasoning_time=reasoning_time,
            execution_time=execution_time,
            ui_context=ui_context,
            screen_unchanged_streak=screen_unchanged_streak,
            screen_geometry=screen_geometry,
            ui_nodes_read=ui_nodes_read,
            node_assist_used=node_assist_used,
        )
        self.dispatch_finished()
        return record

    # ----------------------- 状态 -----------------------

    def account_prediction(self, usage: dict[str, Any] | None) -> None:
        """Count received predictions, including those held/discarded after a pause."""
        self._accumulate_usage(usage)

    def consecutive_failures(self) -> int:
        count = 0
        for rec in reversed(self.history):
            if rec.execution_success is False:
                count += 1
            else:
                break
        return count

    def consecutive_identical_actions(self) -> int:
        """末尾连续多少步动作相同（坐标按手指宽度容差比较）。

        原实现把坐标向下取整到 20 的桶里再比字符串，跨桶边界时会漏判
        （例如 299 与 301 只差 2，却落进 280 和 300 两个桶）。这里改用
        :func:`seetouch.harness.ledger.same_action` 的距离比较，与账本共用一套判定。
        """
        if not self.history:
            return 0
        last = self.history[-1].action
        count = 0
        for rec in reversed(self.history):
            if same_action(last.type, last.parameters, rec.action.type, rec.action.parameters):
                count += 1
            else:
                break
        return count

    def mark_completed(self) -> None:
        self._completed = True
        self.checkpoint("COMPLETED", "completed")

    def mark_aborted(self, reason: str) -> None:
        self._aborted_reason = reason
        self.checkpoint("STOPPED" if reason == "user_stopped" else "ABORTED", reason)

    def mark_interrupted(self, reason: str = "process_interrupted") -> None:
        self._interrupted = True
        self._aborted_reason = "process_interrupted"
        self.checkpoint("INTERRUPTED", reason)
        self._history_write("set_task_state", "INTERRUPTED", reason)

    def close_history(self) -> None:
        """Release storage protection when the owner leaves the execution loop.

        Unexpected exceptions must not leave a dead worker protected forever.
        This changes the stored lifecycle only, not the returned execution result.
        """
        if not self.is_finished:
            self._history_write("set_task_state", "ERROR", "execution_interrupted")
            self.checkpoint("ERROR", "execution_interrupted")
        self._history_write("release_task")

    @property
    def is_finished(self) -> bool:
        return self._completed or self._aborted_reason is not None

    @property
    def terminal_reason(self) -> str | None:
        if self._completed:
            return "completed"
        return self._aborted_reason

    def summarize(self) -> RunResult:
        result = RunResult(
            task_id=self.task.task_id,
            instruction=self.task.instruction,
            total_steps=len(self.history),
            completed=self._completed,
            aborted_reason=self._aborted_reason,
            runs_dir=str(self.dir),
            total_input_tokens=self._tokens_in,
            total_output_tokens=self._tokens_out,
            elapsed_seconds=round(time.time() - self._start_ts, 2),
            reason_code=("checkpoint_write_failed" if self._aborted_reason == "checkpoint_write_failed"
                         else failure_code(self._aborted_reason)),
            answer=self._answer, answer_source_step=self._answer_source_step,
            answer_screenshot=self._answer_screenshot,
            used_memory_ids=self.used_memory_ids, learned_memory_id=self.learned_memory_id,
            learning_status=self.learning_status, memory_suggestions=self.memory_suggestions,
            reasoner=self.metadata.get("reasoner"),
            model_id=self.metadata.get("model_id"),
            terminal_reason=self.terminal_reason,
            started_at=self._start_ts,
            finished_at=time.time(),
            total_tokens=self._tokens_in + self._tokens_out,
            total_cached_tokens=self._cached_tokens,
            history_status="partial" if self._history_errors else "saved",
            history_error=", ".join(self._history_errors),
            epoch=self.epoch,
            parent_task_id=self.parent_task_id,
            status=("INTERRUPTED" if self._interrupted else "COMPLETED" if self._completed else
                    "RUNNING" if self._aborted_reason is None else
                    "STOPPED" if self._aborted_reason in {"user_stopped", "user_denied", "confirmation_timeout"}
                    else "ABORTED"),
        )
        summary_obj: dict[str, Any] = self.privacy.artifact(asdict(result))
        try:
            self.summary_path.write_text(
                json.dumps(summary_obj, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            self._history_problem("summary_file_write_failed", exc)
        summary_obj["history_status"] = "partial" if self._history_errors else "saved"
        summary_obj["history_error"] = ", ".join(self._history_errors)
        if self.is_finished:
            self._history_write("finish_task", summary_obj)
            self.close_history()
        result.history_status = "partial" if self._history_errors else "saved"
        result.history_error = ", ".join(self._history_errors)
        if self._history_errors:
            # Execution outcome and recording health are independent. Keep both visible.
            try:
                self.summary_path.write_text(
                    json.dumps(self.privacy.artifact(asdict(result)), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
        return result

    # ----------------------- 内部 -----------------------

    def _accumulate_usage(self, usage: dict[str, Any] | None) -> None:
        if not usage:
            return
        self._tokens_in += int(usage.get("input_tokens") or 0)
        self._tokens_out += int(usage.get("output_tokens") or 0)
        self._cached_tokens += int(usage.get("cached_tokens") or 0)

    def _append_trace(
        self,
        record: StepRecord,
        screenshot_path: Path | None,
        usage: dict[str, Any] | None,
        prompt_text: str = "",
        reasoning_time: float = 0.0,
        execution_time: float = 0.0,
        ui_context: str = "",
        screen_unchanged_streak: int = 1,
        screen_geometry: tuple[int, int, int] | None = None,
        ui_nodes_read: bool = False,
        node_assist_used: bool = False,
    ) -> None:
        line: dict[str, Any] = {
            "timestamp": time.time(),
            "task_id": self.task.task_id,
            "model_id": self.metadata.get("model_id"),
            "reasoner": self.metadata.get("reasoner"),
            "step": record.step,
            "app": record.app,
            "action_type": record.action.type,
            "parameters": record.action.parameters,
            "screen_summary": record.screen_summary,
            "action_summary": record.action_summary,
            "execution_success": record.execution_success,
            "notes": record.notes,
            "screenshot": str(screenshot_path) if screenshot_path else None,
            "usage": usage,
            "prompt_text": prompt_text,
            "reasoning_time": reasoning_time,
            "execution_time": execution_time,
            "phase_timings": dict(self.phase_timings),
            "ui_context": ui_context,
            "screen_unchanged_streak": screen_unchanged_streak,
            "screen_geometry": list(screen_geometry) if screen_geometry else None,
            "ui_nodes_read": bool(ui_nodes_read),
            "node_assist_used": bool(node_assist_used),
            "execution": record.execution_result,
            "interactions": self._pending_interactions[:],
            "historical_context": "historical_context_only" in record.notes,
            "epoch": self.epoch,
            "parent_task_id": self.parent_task_id,
        }
        with self._io_lock:
            line["interactions"] = self._pending_interactions[:]
            try:
                with self.trace_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(self.privacy.artifact(line), ensure_ascii=False) + "\n")
            except Exception as exc:
                self._history_problem("trace_file_write_failed", exc)
            self._history_write("save_step", self.privacy.clean(line))
            self._pending_interactions.clear()
