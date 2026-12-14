"""Execution-time checks. Task wording never grants permission for an action.

点击安全判定绑定派发落点命中的控件，并结合该控件所在弹窗的提示。
模型风险等级保留为独立的确认依据。
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from ..core.action import ACTION_CLICK, ACTION_LONG_PRESS, ActionOutput
from ..core.task import Task
from ..harness.nodes import UiNode
from ..harness.observation import Observation
from .policy import SafetyPolicy


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RiskAssessment:
    required: bool
    source: str = ""
    reason: str = ""
    category: str = ""
    target_label: str = ""


_RISK_LEVELS = {"low", "medium", "high"}
_LABELS = {
    "payment": {"立即支付", "确认支付", "立即付款", "确认付款", "付款", "支付", "确认转账",
                "转账", "立即转账", "pay", "payment", "transfer"},
    "order": {"提交订单", "确认下单", "下单", "立即购买", "确认购买", "购买", "结算", "place order"},
    "delete": {"删除", "确认删除", "清空", "清除", "清除数据", "卸载", "确认卸载",
               "移除", "确认移除", "注销", "注销账号", "确认注销", "delete", "remove", "uninstall"},
    "send": {"发送", "发送消息", "确认发送", "确认发送消息", "转发", "发布", "发表", "send", "forward", "publish"},
    "account": {"退出登录", "退出账号", "log out", "logout", "sign out"},
}
_GENERIC_CONFIRM = {
    "确定", "确认", "ok", "yes", "同意", "允许", "continue", "好", "好的", "是", "继续", "submit",
}
_CONSEQUENCES = {
    "payment": "可能产生扣款、转账或余额变化",
    "order": "可能提交订单、产生费用或预约服务",
    "send": "内容可能发送给他人或公开发布",
    "delete": "内容可能被删除，且无法恢复",
    "account": "可能退出当前账号",
}
_UNKNOWN_CONSEQUENCE = "当前操作的具体后果无法确认，请核对目标后再决定"
_ACTION_PREFIX = re.compile(r"^(?:点击|点按|长按|轻触|click\s+|tap\s+|press\s+)(?:一下)?")
_DIALOG_PROMPT = re.compile(
    r"^(?:(?:请)?确认|确定|是否|你确定|are you sure|do you want|confirm)", re.I,
)
_DELETE_WARNING = re.compile(r"^(?:删除后|此操作).*?(?:无法恢复|不可撤销)|^(?:永久删除|无法恢复|不可撤销)")
_BOUNDS_LABEL = re.compile(r'(?:text|desc)="([^"]*)"')
_CENTER = re.compile(r"center=\[(\d+),\s*(\d+)\]")
_ANDROID_DIALOG_BUTTONS = {"button1", "button2", "button3"}
_ANDROID_DIALOG_COPY = {"alertTitle", "message"}


def _label(text: str) -> str:
    text = text.strip().casefold()
    text = re.sub(r"(?:按钮|[（(]\s*\d+\s*[）)]|[¥￥$]\s*\d[\d.,]*)$", "", text)
    return text.strip()


def _label_category(text: str) -> str:
    label = _label(text)
    if re.fullmatch(r"(?:确认|立即|永久|彻底)?删除(?:这[张条个份]|此|该|所选|选中的|全部|所有).+", label):
        return "delete"
    if label.startswith(("发送给", "发送消息给", "发送短信给", "转发给", "send to ", "forward to ")):
        return "send"
    return next((category for category, labels in _LABELS.items() if label in labels), "")


def _prompt_category(text: str) -> str:
    text = text.strip().casefold()
    if _DELETE_WARNING.search(text) or (
        text.endswith(("？", "?")) and text.startswith(("删除", "要删除", "永久删除"))
    ):
        return "delete"
    if text.startswith(("发送给", "将发送给", "send to ")):
        return "send"
    if not _DIALOG_PROMPT.match(text):
        return ""
    return next((category for category, labels in _LABELS.items()
                 if any(label in text for label in labels)), "")


def _action_category(summary: str) -> str:
    # The model may explicitly propose a sensitive action even on visual-only
    # devices. A word in its explanation of the page is not an action proposal.
    intent = _ACTION_PREFIX.sub("", summary.strip().casefold()).lstrip("「“\"").rstrip("」”\"")
    return _label_category(intent)


def _legacy_labels(ui_context: str, point) -> tuple[str, ...]:
    """Find labels on the exact reported click point for text-only adapters."""
    if not isinstance(point, (tuple, list)) or len(point) != 2:
        return ()
    labels = []
    for row in ui_context.splitlines():
        center = _CENTER.search(row)
        if center and tuple(map(int, center.groups())) == tuple(point) and "click" in row.split("flags=")[-1]:
            labels.extend(_BOUNDS_LABEL.findall(row))
    return tuple(labels)


def _inside(inner: UiNode, outer: UiNode) -> bool:
    left, top, right, bottom = inner.bounds
    return (outer.bounds[0] <= left < right <= outer.bounds[2]
            and outer.bounds[1] <= top < bottom <= outer.bounds[3])


def _dialog_copy(observation: Observation, target: UiNode) -> tuple[str, ...]:
    """Associate dialog copy using the container or standard Android dialog roles."""
    same_app = tuple(node for node in observation.nodes
                     if node.package == target.package)
    dialogs = [node for node in same_app
               if node.dialog_container and _inside(target, node)]
    dialog = min(dialogs, key=lambda node: node.width * node.height, default=None)
    return tuple(
        text for node in same_app if node != target and not node.actionable
        and node.width > 0 and node.height > 0
        and ((dialog is not None and _inside(node, dialog))
             or (dialog is None and target.resource.rsplit("/", 1)[-1] in _ANDROID_DIALOG_BUTTONS
                 and node.resource.rsplit("/", 1)[-1] in _ANDROID_DIALOG_COPY))
        for text in (node.text, node.desc) if text
    )


def _visible_copy(ui_context: str) -> tuple[str, ...]:
    return tuple(text for row in ui_context.splitlines()
                 for text in (_BOUNDS_LABEL.findall(row) if "center=[" in row else (row,)))


def _click_assessment(
    out: ActionOutput,
    ui_context: str,
    observation: Observation | None,
    target: UiNode | None,
) -> RiskAssessment | None:
    if out.action.type not in {ACTION_CLICK, ACTION_LONG_PRESS}:
        return None

    has_nodes = observation is not None and observation.has_nodes
    labels = (target.text, target.desc) if target else (
        () if has_nodes else _legacy_labels(ui_context, out.action.parameters.get("point"))
    )
    categories = {category for text in labels if (category := _label_category(text))}
    if len(categories) == 1:
        category = next(iter(categories))
        label = next(text.strip() for text in labels if _label_category(text) == category)
        return RiskAssessment(True, "device_boundary", label, category, label)
    if categories:
        return RiskAssessment(True, "device_boundary", "目标控件显示了多种敏感后果")

    generic = any(_label(text) in _GENERIC_CONFIRM for text in labels)
    unidentified = not any(text.strip() for text in labels) and not (target and target.editable)
    if not (generic or unidentified):
        return None

    dialog_categories = set()
    if observation is not None and target is not None:
        dialog_categories = {category for text in _dialog_copy(observation, target)
                             if (category := _prompt_category(text) or _label_category(text))}
    if out.action.type == ACTION_CLICK and len(dialog_categories) == 1:
        category = next(iter(dialog_categories))
        label = next((text.strip() for text in labels if text.strip()), "")
        return RiskAssessment(True, "device_boundary", "目标所在弹窗提示敏感后果", category, label)

    # A sensitive prompt elsewhere cannot establish what this click will do.
    # If the target is ambiguous, still stop for confirmation using neutral copy.
    if observation is not None and has_nodes:
        visible = (text for node in observation.nodes if not node.actionable
                   and (not target or not node.package or node.package == target.package)
                   for text in (node.text, node.desc))
        possible_consequence = any(_prompt_category(text) for text in visible)
    else:
        possible_consequence = any(
            _prompt_category(text) or (generic and _label_category(text)) for text in _visible_copy(ui_context)
        )
    if dialog_categories or possible_consequence:
        return RiskAssessment(True, "device_boundary", "无法将风险提示与当前点击目标可靠对应")
    return None


def assess_action(
    out: ActionOutput,
    ui_context: str = "",
    *,
    observation: Observation | None = None,
    target: UiNode | None = None,
) -> RiskAssessment:
    """Apply device evidence and the model's risk rating to the action to be dispatched."""
    device = _click_assessment(out, ui_context, observation, target)
    if device is not None:
        return device
    risk = str(getattr(out, "risk", "medium") or "medium").strip().lower()
    if risk not in _RISK_LEVELS:
        risk = "medium"
    reason = out.risk_reason or f"risk={risk}"
    category = (_action_category(out.action_summary or "")
                if out.action.type in {ACTION_CLICK, ACTION_LONG_PRESS} else "")
    return RiskAssessment(risk == "high" or bool(category), "model", reason, category)


def action_is_sensitive(out: ActionOutput) -> bool:
    return assess_action(out).required


def _default_cli_prompt(message: str) -> bool:
    """默认 CLI 询问:任何非空且以 y/Y 开头的回答视为同意,其它(含空)视为拒绝。"""
    try:
        answer = input(message).strip()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.lower().startswith("y")


class Guard:
    """Confirm the current action independently of the original instruction."""

    def __init__(self, prompt_fn: Callable[[str], bool] | None = None,
                 request_fn: Callable[[dict], dict | bool] | None = None,
                 *, policy: SafetyPolicy | None = None):
        self._prompt = prompt_fn or _default_cli_prompt
        self._request = request_fn
        self.last_decision: dict = {}
        self.confirmation_context: dict = {}
        self.last_assessment = RiskAssessment(False)
        self.policy = policy if policy is not None else SafetyPolicy()

    def needs_confirmation(
        self, task: Task, out: ActionOutput, *, ui_context: str = "", context: dict | None = None,
        observation: Observation | None = None, target: UiNode | None = None,
    ) -> bool:
        self.confirmation_context = context or {}
        if self.confirmation_context:
            category = str(self.confirmation_context.get("category") or "")
            self.last_assessment = RiskAssessment(True, "device_context", category, category)
        else:
            self.last_assessment = assess_action(out, ui_context, observation=observation, target=target)
        return self.last_assessment.required

    def ask(self, out: ActionOutput, *, screenshot_path: str | None = None,
            repeat_warning: str | None = None) -> bool:
        """向用户呈现动作并询问是否放行。同意返回 True。"""
        params_str = ", ".join(f"{k}={v}" for k, v in out.action.parameters.items())
        lines = [
            "",
            "============== 敏感动作待确认 ==============",
            f"动作类型:{out.action.type}",
            f"参数:    {params_str}",
        ]
        if out.action_summary:
            lines.append(f"操作描述:{out.action_summary}")
        if out.screen_summary:
            lines.append(f"界面状态:{out.screen_summary}")
        if screenshot_path:
            lines.append(f"截图路径:{screenshot_path}")
        if repeat_warning:
            lines.append(f"重复操作提醒:{repeat_warning}")
        lines.append("继续执行?[y/N]: ")
        if self.confirmation_context:
            lines.insert(-1, "安全上下文:" + str(self.confirmation_context))
        message = "\n".join(lines)
        if self._request:
            consequence = _CONSEQUENCES.get(self.last_assessment.category, _UNKNOWN_CONSEQUENCE)
            description = out.action_summary or f"执行 {out.action.type}"
            if self.last_assessment.target_label:
                verb = "长按" if out.action.type == ACTION_LONG_PRESS else "点击"
                description = f"{verb}「{self.last_assessment.target_label}」"
            context = self.confirmation_context
            if context.get("category") == "cross_app":
                description = f"将离开 {context.get('source_app') or '当前应用'} 打开 {context['target_name']}（{context['target_package']}）"
                consequence = "仅允许本次跳转，不允许后续发送、支付或其他敏感动作"
            elif context.get("category") == "bulk_send":
                description = f"将向 {context['recipient_count']} 个对象发送或转发"
                consequence = "对象包括所选联系人或群组，不代表群成员人数；仅允许当前发送"
            elif context.get("category") == "payment_method":
                description = f"将在当前应用选择支付方式：{context['payment_method']}"
                consequence = "仅允许本次选择；提交订单、付款或进入受限应用仍受安全检查"
            reply = self._request({**context, "action": out.action.type, "parameters": out.action.parameters,
                "description": description, "risk_source": self.last_assessment.source,
                "risk_reason": self.last_assessment.reason, "risk_category": self.last_assessment.category,
                "consequences": consequence, "screenshot_path": screenshot_path,
                "repeat_warning": repeat_warning,
                "repeated_sensitive_action": bool(repeat_warning)})
            self.last_decision = reply if isinstance(reply, dict) else {"approved": bool(reply)}
            approved = self.last_decision.get("approved") is True
        else:
            approved = self._prompt(message)
            self.last_decision = {"approved": approved, "choice": "allow" if approved else "deny"}
        self.last_decision["decided_at"] = time.time()
        self.last_decision["risk_source"] = self.last_assessment.source
        self.last_decision["risk_reason"] = self.last_assessment.reason
        self.last_decision["risk_category"] = self.last_assessment.category
        self.last_decision.update({key: value for key, value in self.confirmation_context.items()
                                   if key in {"category", "source_app", "target_package", "recipient_count",
                                              "count_source", "selection_fingerprint", "payment_method"}})
        logger.info("guard.ask -> %s", "approved" if approved else "denied")
        return approved
