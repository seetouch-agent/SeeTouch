"""Shared failure policy and restart checkpoints, independent of Android and models.

Checkpoints contain execution metadata only. Completed observations are read from
the existing HistoryStore; approvals and pending predictions are never restored.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .exceptions import DeviceError


CHECKPOINT_VERSION = 1
CHECKPOINT_NAME = "checkpoint.json"
RESUMABLE = frozenset({"RUNNING", "PAUSED", "WAITING_USER", "TAKEOVER", "INTERRUPTED", "ERROR"})
_ID = re.compile(r"[A-Za-z0-9_-]{1,120}\Z")


@dataclass(frozen=True)
class DeviceFailure:
    category: str
    reason: str
    retryable: bool = True
    dispatch_unknown: bool = False


_REASONS = {
    "device_disconnected": "设备连接已断开，请恢复连接后继续。",
    "accessibility_unavailable": "无障碍服务不可用，请重新启用服务后继续。",
    "screenshot_failed": "连续截屏失败，请检查无障碍服务后继续。",
    "gesture_failed": "连续设备操作失败，请检查目标界面与无障碍服务后继续。",
    "device_error": "设备暂时不可用，请检查连接与无障碍服务后继续。",
    "dispatch_unknown": "操作结果尚未确认，请手动检查当前界面后继续；不会重放该操作。",
    "target_app_crashed": "目标应用已停止运行。",
    "target_app_anr": "目标应用无响应。",
    "target_app_load_failed": "目标应用页面加载失败或显示网络错误页。",
    "network_error": "网络连接暂时不可用，请恢复网络后继续。",
    "model_auth": "模型认证失败，请修正模型设置后继续。",
    "model_quota": "模型额度不足，请修正模型设置后继续。",
    "model_error": "模型服务暂时不可用，请稍后继续。",
}


def classify_device_failure(error: Exception, phase: str = "capture") -> DeviceFailure:
    """Stable codes for #25/#32, with a conservative legacy-error fallback.

    A dispatch error is uncertain unless the adapter explicitly reports
    context['dispatched'] == False. It must never trigger an automatic replay.
    Error messages are inspected locally and are not returned in the UI payload.
    """
    code = str(getattr(error, "code", "")).lower()
    message = str(error).lower()
    aliases = {"devicenotfounderror": "device_disconnected", "device_offline": "device_disconnected",
               "service_unavailable": "accessibility_unavailable", "app_crashed": "target_app_crashed",
               "app_anr": "target_app_anr", "app_load_failed": "target_app_load_failed"}
    category = aliases.get(code, code)
    if category not in _REASONS:
        if (any(word in message for word in ("disconnected", "device offline", "device not found", "no device", "transport error"))
                or re.search(r"\bdevice\b.{0,160}\b(?:offline|not found|disconnected)\b", message)):
            category = "device_disconnected"
        elif any(word in message for word in ("accessibility", "无障碍", "service unavailable")):
            category = "accessibility_unavailable"
        else:
            category = "gesture_failed" if phase == "dispatch" else "screenshot_failed"
    context = getattr(error, "context", {}) or {}
    unknown = phase == "dispatch" and context.get("dispatched") is not False
    return DeviceFailure(category, _REASONS[category], dispatch_unknown=unknown)


@dataclass
class RecoveryPolicy:
    grace_seconds: float = 10.0
    max_device_failures: int = 3
    retry_delay_seconds: float = 0.25
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    _windows: dict[str, tuple[float, int]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self):
        limits = (self.grace_seconds, self.max_device_failures, self.retry_delay_seconds)
        if (not all(math.isfinite(value) for value in limits)
                or self.grace_seconds < 0 or self.max_device_failures < 1
                or self.retry_delay_seconds < 0):
            raise ValueError("Invalid recovery policy")

    def reset(self, category: str | None = None) -> None:
        if category is None:
            self._windows.clear()
        else:
            self._windows.pop(category, None)

    def failure(self, failure: DeviceFailure) -> tuple[bool, int]:
        now = self.clock()
        started, count = self._windows.get(failure.category, (now, 0))
        count += 1
        self._windows[failure.category] = (started, count)
        # A disconnected transport gets a full grace interval; failed capture
        # and gesture operations use the bounded consecutive-failure policy.
        pause = failure.dispatch_unknown or failure.category == "accessibility_unavailable"
        pause |= now - started >= self.grace_seconds
        if failure.category != "device_disconnected":
            pause |= count >= self.max_device_failures
        return pause, count

    def request(self, failure: DeviceFailure, count: int) -> dict:
        return {"type": "recovery_pause", "category": failure.category,
                "reason": _REASONS["dispatch_unknown"] if failure.dispatch_unknown else failure.reason,
                "failures": count, "grace_seconds": self.grace_seconds,
                "retryable": failure.retryable, "auto_resume": False,
                "dispatch_unknown": failure.dispatch_unknown}


def model_failure(code: str) -> DeviceFailure:
    category = {"permission_missing": "model_auth", "quota": "model_quota", "quota_exceeded": "model_quota",
                "network_error": "network_error", "timeout": "network_error"}.get(code, "model_error")
    return DeviceFailure(category, _REASONS[category], category not in {"model_auth", "model_quota"})


def _checkpoint_path(runs_dir: Path | str, task_id: str) -> Path:
    if not isinstance(task_id, str) or not _ID.fullmatch(task_id) or task_id == "latest":
        raise ValueError("Invalid checkpoint task identifier")
    root = Path(runs_dir).resolve()
    folder = root / task_id
    if folder.is_symlink() or (folder.exists() and folder.resolve() != folder):
        raise ValueError("Redirected checkpoint directory")
    path = folder / CHECKPOINT_NAME
    if path.is_symlink():
        raise ValueError("Redirected checkpoint file")
    return path


def write_checkpoint(runs_dir: Path | str, payload: dict) -> None:
    path = _checkpoint_path(runs_dir, payload["task_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(".checkpoint-" + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class ResumeCheckpoint:
    task_id: str
    instruction: str
    max_steps: int
    epoch: str
    status: str
    reason: str
    current_step: int
    updated_at: float
    parent_task_id: str | None = None
    inflight: dict | None = None
    version: int = CHECKPOINT_VERSION
    steps: list[dict] = field(default_factory=list, repr=False)
    events: list[dict] = field(default_factory=list, repr=False)
    dispatched_fingerprints: list[str] = field(default_factory=list, repr=False)
    target_package: str | None = None
    target_reopens: list[str] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict:
        # Deliberately excludes events, including historical confirmation data.
        return {key: value for key, value in asdict(self).items()
                if key not in {"steps", "events", "dispatched_fingerprints"}}


def load_resume_checkpoint(runs_dir: Path | str, task_id: str) -> ResumeCheckpoint:
    from ..history import HistoryStore

    path = _checkpoint_path(runs_dir, task_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != CHECKPOINT_VERSION or data.get("task_id") != task_id:
        raise ValueError("Unsupported or mismatched checkpoint")
    if data.get("status") not in RESUMABLE:
        raise ValueError("Task is not resumable")
    if not isinstance(data.get("instruction"), str) or not isinstance(data.get("epoch"), str):
        raise ValueError("Invalid checkpoint metadata")
    limit, step = data.get("max_steps"), data.get("current_step", 0)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100000:
        raise ValueError("Invalid checkpoint step limit")
    if isinstance(step, bool) or not isinstance(step, int) or not 0 <= step < limit:
        raise ValueError("Checkpoint has no remaining steps")
    stamp = float(data["updated_at"])
    if not math.isfinite(stamp):
        raise ValueError("Invalid checkpoint time")
    inflight = data.get("inflight")
    if inflight is not None and (not isinstance(inflight, dict) or
                                 not isinstance(inflight.get("action_type"), str)):
        raise ValueError("Invalid inflight metadata")
    fingerprints = data.get("dispatched_fingerprints") or []
    reopens = data.get("target_reopens") or []
    if not isinstance(fingerprints, list) or not all(isinstance(value, str) for value in fingerprints):
        raise ValueError("Invalid dispatched fingerprints")
    if not isinstance(reopens, list) or not all(isinstance(value, str) for value in reopens):
        raise ValueError("Invalid target recovery metadata")
    target = data.get("target_package")
    if target is not None and not isinstance(target, str):
        raise ValueError("Invalid target package")
    detail = HistoryStore(runs_dir).get_detail(task_id)
    task = detail.get("task")
    if not task or task.get("status") in {"COMPLETED", "STOPPED", "ABORTED"}:
        raise ValueError("History task is not resumable")
    if task.get("active"):
        raise ValueError("Cannot resume an active task")
    return ResumeCheckpoint(task_id=task_id, instruction=data["instruction"], max_steps=limit,
                            epoch=data["epoch"], status=data["status"], reason=str(data.get("reason", "")),
                            current_step=step, updated_at=stamp,
                            parent_task_id=data.get("parent_task_id"), inflight=inflight,
                            steps=detail["steps"], events=detail["events"],
                            dispatched_fingerprints=fingerprints, target_package=target,
                            target_reopens=reopens)


def list_resume_checkpoints(runs_dir: Path | str) -> list[dict]:
    root = Path(runs_dir)
    if not root.exists():
        return []
    found = []
    for folder in root.iterdir():
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        try:
            found.append(load_resume_checkpoint(root, folder.name).to_dict())
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return sorted(found, key=lambda item: item["updated_at"], reverse=True)


def detect_target_app_failure(ui_context: str) -> str | None:
    text = (ui_context or "").lower()
    if any(word in text for word in ("isn't responding", "is not responding", "无响应", "没有响应")):
        return "target_app_anr"
    if any(word in text for word in ("keeps stopping", "has stopped", "已停止运行", "屡次停止运行")):
        return "target_app_crashed"
    # A mention of networking in task/content prose is not an error page.
    # Require actual rendered UI nodes, an explicit error message, and either
    # a clickable retry control or a named error-page landmark.
    from .popups import parse_ui_nodes

    nodes = parse_ui_nodes(ui_context)
    error = re.compile(
        r"^(?:(?:页面|网页|内容|数据)?加载失败|网络(?:连接)?(?:失败|错误|异常)|"
        r"无法加载(?:页面|网页|内容)|network\s+(?:error|unavailable)|failed\s+to\s+load)"
        r"(?=$|[\s，,:：。.!！？?;；])", re.I)
    failed = [node for node in nodes if error.search(node.label.strip())]
    if failed:
        retry_label = re.compile(r"^(?:重试|点击重试|点按重试|重新加载|重新连接|retry|try again|reload|tap to retry)[.!。！]?$", re.I)
        retry_words = re.compile(r"重试|\b(?:retry|try again|reload)\b", re.I)
        retry = any(node.clickable and (retry_label.fullmatch(node.label.strip()) or
                    (node in failed and retry_words.search(node.label))) for node in nodes)
        landmark = any(re.search(r"(?:^|[/_.-])(?:error(?:_page|_message|_layout)?|network_error|load_failed)(?:$|[/_.-])",
                                 node.node_id, re.I) for node in failed)
        if retry or landmark:
            return "target_app_load_failed"
    return None


class RecoveryRequired(DeviceError):
    """Internal signal; never replay the prediction which caused the failure."""

    def __init__(self, failure: DeviceFailure):
        self.failure = failure
        super().__init__(failure.reason, code=failure.category)


class TargetAppRecoveryFailed(DeviceError):
    pass
