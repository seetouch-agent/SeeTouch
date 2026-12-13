"""动作执行结果与效果校验。

设备层只负责“把动作发出去”;这里回答两个问题:
  1. 动作是否真的被派发(dispatched / status);
  2. 动作之后界面是否真的发生了变化(effect)。

校验只用现有的 UI 树和前台包名做前后对比,不额外调用 VLM,
所以不会增加每步的模型成本。结论会写进 trace 和下一步的 notes,
让模型知道“点了但没反应”,而不是继续重复同一个坐标。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .action import (
    ACTION_BACK,
    ACTION_CLICK,
    ACTION_ENTER,
    ACTION_HOME,
    ACTION_LONG_PRESS,
    ACTION_SCROLL,
    ACTION_TYPE,
    Action,
)


# 需要观察界面前后变化的动作(有明确的即时界面反馈)
EFFECT_OBSERVED_ACTIONS = frozenset(
    {ACTION_CLICK, ACTION_LONG_PRESS, ACTION_SCROLL, ACTION_BACK, ACTION_HOME, ACTION_ENTER}
)

# 执行状态
STATUS_OK = "ok"
STATUS_FAILED = "failed"
STATUS_REJECTED = "rejected"
STATUS_SKIPPED = "skipped"

# 效果状态
EFFECT_CHANGED = "changed"
EFFECT_VERIFIED = "verified"
EFFECT_UNCHANGED = "unchanged"
EFFECT_UNKNOWN = "unknown"
EFFECT_NOT_CHECKED = "not_checked"

_MASK_CHARS = set("•●*·")


@dataclass
class ActionResult:
    """一次动作执行的结构化结果。"""

    action_type: str
    status: str
    dispatched: bool
    effect: str = EFFECT_NOT_CHECKED
    latency_ms: int = 0
    error_code: str | None = None
    detail: str = ""
    foreground_before: str | None = None
    foreground_after: str | None = None

    @property
    def ok(self) -> bool:
        """动作是否被正常处理(执行成功或被控制流程接管)。"""
        return self.status in (STATUS_OK, STATUS_SKIPPED)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_masked(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped) and set(stripped) <= _MASK_CHARS


def evaluate_effect(
    action: Action,
    *,
    before_ctx: str,
    after_ctx: str,
    before_fg: str | None,
    after_fg: str | None,
    readback: str | None = None,
) -> tuple[str, str]:
    """比较动作前后的界面/前台应用/输入回读,返回 (effect, detail)。"""
    if action.type == ACTION_TYPE:
        expected = action.parameters.get("text")
        expected = expected.strip() if isinstance(expected, str) else ""
        if readback is None:
            return EFFECT_UNKNOWN, "输入框回读不可用"
        if _is_masked(readback):
            return EFFECT_UNKNOWN, "输入框内容被掩码,无法回读校验"
        if not expected:
            return EFFECT_UNKNOWN, "目标文本为空,无法比对"
        if expected in readback:
            return EFFECT_VERIFIED, ""
        return EFFECT_UNCHANGED, f"输入框内容为 {readback[:40]!r},未包含目标文本"

    # 界面变化优先;UI 树不可用时退化为前台应用比较
    if before_ctx and after_ctx:
        if before_ctx != after_ctx:
            return EFFECT_CHANGED, ""
        if before_fg is not None and after_fg is not None and before_fg != after_fg:
            return EFFECT_CHANGED, ""
        return EFFECT_UNCHANGED, ""
    if before_fg is not None and after_fg is not None:
        if before_fg != after_fg:
            return EFFECT_CHANGED, ""
        return EFFECT_UNCHANGED, ""
    return EFFECT_UNKNOWN, "缺少可比较的界面或前台应用信息"


def unchanged_note(action: Action) -> str:
    """给下一步模型看的中文反馈(写入 notes,进而进入历史摘要)。"""
    point = action.parameters.get("point")
    if action.type == ACTION_CLICK:
        return (
            f"点击 {point} 后界面无变化,可能点错位置或控件未响应;"
            f"下一步请重新观察界面控件,不要重复同一点击。"
        )
    if action.type == ACTION_LONG_PRESS:
        return (
            f"长按 {point} 后界面无变化,可能没有落在可长按的控件上;"
            f"下一步请重新确认目标位置。"
        )
    if action.type == ACTION_SCROLL:
        return (
            "滑动后界面无变化,可能已到列表边界或滑动距离不足;"
            "可尝试反向滑动或更换起点。"
        )
    if action.type == ACTION_BACK:
        return (
            "返回后界面无变化,可能已在最外层;"
            "继续返回可能退出应用,请改用其他方式。"
        )
    if action.type == ACTION_HOME:
        return (
            "回到桌面后界面无变化,可能已经在桌面或 HOME 未生效;"
            "下一步请重新观察当前界面。"
        )
    if action.type == ACTION_TYPE:
        return (
            "输入后未在焦点输入框读到目标文本,可能焦点不在输入框;"
            "下一步先点击输入框再输入。"
        )
    if action.type == ACTION_ENTER:
        return (
            "回车后界面无变化,可能焦点不在输入框或该输入框不支持回车提交;"
            "下一步请重新观察,改用界面上的搜索/发送按钮。"
        )
    return "上一步动作后界面无变化。"


def open_result(action: Action, latency_ms: int) -> ActionResult:
    """OPEN 由启动链路校验前台包名,这里只记录已完成派发。"""
    return ActionResult(
        action_type=action.type,
        status=STATUS_OK,
        dispatched=True,
        effect=EFFECT_VERIFIED,
        latency_ms=latency_ms,
        detail="已由应用启动链路校验前台包名",
    )
