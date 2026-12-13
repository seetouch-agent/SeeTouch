"""Execution-time checks. Task wording never grants permission for an action.

安全判定以模型输出的 risk 为主：模型给出 low/medium/high 与理由，策略层只保留
硬边界（黑名单、凭据、设备上下文）与用户审批，不再按关键词猜语义。
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from ..core.action import ActionOutput
from ..core.task import Task
from .policy import SafetyPolicy


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RiskAssessment:
    required: bool
    source: str = ""
    reason: str = ""


_RISK_LEVELS = {"low", "medium", "high"}

# 硬边界：模型说 low/medium 也不能放行的不可逆动作。只认设备 UI 上的明确证据，
# 不按任务描述或模型自述文字猜语义。
_IRREVERSIBLE_LABELS = {
    "支付": {"立即支付", "确认支付", "立即付款", "确认付款", "付款", "提交订单",
             "立即购买", "购买", "转账", "确认转账", "确认注销",
             "pay", "payment", "submit", "transfer"},
    "删除": {"删除", "确认删除", "清空", "清除数据", "delete", "remove", "清除", "注销", "确认注销",
             "退出登录", "退出账号", "log out", "logout", "sign out"},
    "发送": {"发送", "发送消息", "确认发送", "send", "transfer"},
}
_GENERIC_CONFIRM = {"确定", "确认", "ok", "yes", "同意", "允许", "continue",
                    "好", "好的", "是", "继续"}
_IRREVERSIBLE_CONTEXT = {
    "支付": ("支付", "付款", "订单", "金额", "结算", "购买", "扣款", "转账", "pay", "payment", "order", "transfer"),
    "删除": ("无法恢复", "不可撤销", "永久删除", "删除后", "确认删除",
             "删除", "清空", "撤销", "移除", "卸载", "注销", "账号注销",
             "退出登录", "退出账号", "log out", "logout", "sign out",
             "delete", "remove", "uninstall"),
    "发送": ("发送", "确认发送", "发送给", "收件人", "消息", "文本", "短信", "联系人", "聊天",
             "send", "recipient", "message"),
}
_SUMMARY_IRREVERSIBLE = {
    "支付": ("支付", "付款", "下单", "提交订单", "购买", "转账", "pay", "payment"),
    "删除": ("删除", "清空", "delete", "remove"),
    "发送": ("发送", "转发", "send", "forward"),
}

_AGREEMENT = re.compile(r"隐私(?:政策|协议|保护|声明)|用户(?:服务)?协议|服务(?:协议|条款)|使用条款")
_ACCEPT = re.compile(r"(?:(?:我)?已阅读并)?(?:同意|接受)(?:并(?:继续|进入|使用))?(?:$|[《「“\"、])")


def _accepts_agreement(label: str, screen: str, summary: str) -> bool:
    """Require a decision for assent, not merely for viewing or declining terms."""
    if not _AGREEMENT.search(screen):
        return False
    if label:
        return any(_ACCEPT.match(part) for part in label.split())
    # Some welcome screens have an unlabelled checkbox or clickable parent.
    return bool(re.search(r"(?:点击|勾选|点按|选择|按下)(?:页面上的|底部的?)?[「“‘\"\s]*"
                          r"(?:(?:我)?已阅读并)?(?:同意|接受)", summary))


def _target_label(out: ActionOutput, ui_context: str) -> str:
    point = out.action.parameters.get("point")
    if not isinstance(point, (list, tuple)) or len(point) != 2:
        return ""
    for row in ui_context.splitlines():
        center = re.search(r'center=\[(\d+),\s*(\d+)\]', row)
        if not center or "click" not in row.split("flags=")[-1]:
            continue
        distance = sum((float(p) - int(c)) ** 2 for p, c in zip(point, center.groups()))
        if distance <= 40 ** 2:
            return " ".join(re.findall(r'(?:text|desc)="([^"]*)"', row))
    return ""


def _irreversible_evidence(out: ActionOutput, ui_context: str) -> str:
    if out.action.type not in {"CLICK", "LONG_PRESS"}:
        return ""
    label = _target_label(out, ui_context).strip().lower()
    screen = " ".join((ui_context, out.screen_summary or "")).lower()
    if _accepts_agreement(label, screen, out.action_summary or ""):
        return "同意协议"
    for kind, labels in _IRREVERSIBLE_LABELS.items():
        context_hit = any(word.lower() in screen for word in _IRREVERSIBLE_CONTEXT[kind])
        if not context_hit:
            continue
        if not label:
            # 证据绑定失败（容器/图标按钮/坐标偏移）：屏幕同时出现不可逆语义与确认语气时 fail-closed。
            if any(marker in screen for marker in ("确认", "确定", "是否", "吗", "confirm", "sure")):
                return kind
            continue
        if any(word.lower() in label for word in labels) or any(word in label for word in _GENERIC_CONFIRM):
            return kind
    # UI 证据不足时，按模型声明的动作意图 fail-closed（宁可多问一次）。
    if out.action.type == "CLICK":
        summary = (out.action_summary or "").lower()
        for kind, words in _SUMMARY_IRREVERSIBLE.items():
            if any(word.lower() in summary for word in words):
                return kind
    return ""


def _risk_level(out: ActionOutput) -> str:
    risk = str(getattr(out, "risk", "medium") or "medium").strip().lower()
    return risk if risk in _RISK_LEVELS else "medium"


def assess_action(out: ActionOutput, ui_context: str = "") -> RiskAssessment:
    """由模型自报的风险等级驱动；模型未给或非法时按 medium（不拦）。"""
    risk = _risk_level(out)
    reason = getattr(out, "risk_reason", "") or f"risk={risk}"
    if risk == "high":
        return RiskAssessment(True, "model", reason)
    kind = _irreversible_evidence(out, ui_context)
    if kind:
        return RiskAssessment(True, "device_boundary", kind)
    return RiskAssessment(False, "model", reason)


def action_is_sensitive(out: ActionOutput) -> bool:
    return assess_action(out).required


def _default_cli_prompt(message: str) -> bool:
    """默认 CLI 询问:任何非空且以 y/Y 开头的回答视为同意,其它(含空)视为拒绝。"""
    try:
        answer = input(message).strip()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.lower().startswith("y")


# Only a complete reference to an operation label on the current item is
# interchangeable with that label. Free-form descriptions remain opaque.
_LABEL_PHRASING = re.compile(
    r"(?:现在|接下来)?\s*(?:点击|点按|轻触|按下)?\s*(?P<label>.+?)"
    r"\s*(?:按钮|(?:此|该|这|当前(?:选中(?:的)?)?)(?:一)?(?:项|条记录|记录|条目))?\s*[。！!]?"
)


def approval_description_key(guard: Guard, out: ActionOutput, ui_context: str):
    """Keep authorization-relevant details alongside the runner's physical target and UI."""
    summary = out.action_summary or ""
    if type(guard) is not Guard:
        return summary
    risk = guard.last_assessment
    level = _risk_level(out)
    category = guard.confirmation_context.get("category")
    if category == "cross_app" and out.action.type == "OPEN":
        return risk.source, risk.reason, level
    if category == "bulk_send":
        return risk.source, risk.reason, level, guard.confirmation_context
    if out.action.type != "CLICK" or category:
        return risk.source, risk.reason, level, summary

    target = _target_label(out, ui_context).strip()
    # Keep the exact operation label: clearing all data, removing one item and
    # signing out can share a risk category but need different authorization.
    match = _LABEL_PHRASING.fullmatch(summary.strip())
    if match:
        label = match["label"].strip()
        if (target and label == target) or any(label in labels for labels in _IRREVERSIBLE_LABELS.values()):
            summary = label
    return risk.source, risk.reason, level, target, summary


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

    def needs_confirmation(self, task: Task, out: ActionOutput, *, ui_context: str = "", context: dict | None = None) -> bool:
        # 设备上下文（跨应用/群发/支付方式）是硬边界，优先于模型风险；
        # 其余交给模型自报的 risk，不再用关键词猜语义。
        self.confirmation_context = context or {}
        if not self.confirmation_context:
            kind = _irreversible_evidence(out, ui_context)
            if kind:
                self.last_assessment = RiskAssessment(True, "device_boundary", kind)
                return True
        if self.confirmation_context:
            self.last_assessment = RiskAssessment(
                True, "device_context", str(self.confirmation_context.get("category") or ""))
        else:
            self.last_assessment = assess_action(out, ui_context)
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
            text = " ".join((out.action_summary, self.last_assessment.reason))
            consequence = next((meaning for words, meaning in (
                (("支付", "付款", "转账", "提现"), "可能产生扣款、转账或余额变化"),
                (("订单", "下单", "结算", "购买", "叫车"), "可能提交订单、产生费用或预约服务"),
                (("发送", "发布", "发表"), "内容可能发送给他人或公开发布"),
                (("删除", "清除", "清空", "无法恢复"), "内容可能被删除，且无法恢复"),
            ) if any(word in text for word in words)), "可能提交信息或改变当前应用的数据")
            description = out.action_summary or f"执行 {out.action.type}"
            if self.last_assessment.source in {"target_node", "ui_context"}:
                description += f"（敏感目标：{self.last_assessment.reason}）"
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
            elif self.last_assessment.reason == "同意协议":
                consequence = "本次操作会勾选或接受当前应用的协议，请先阅读并决定是否同意"
            reply = self._request({**context, "action": out.action.type, "parameters": out.action.parameters,
                "description": description, "risk_source": self.last_assessment.source,
                "risk_reason": self.last_assessment.reason,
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
        self.last_decision.update({key: value for key, value in self.confirmation_context.items()
                                   if key in {"category", "source_app", "target_package", "recipient_count",
                                              "count_source", "selection_fingerprint", "payment_method"}})
        logger.info("guard.ask -> %s", "approved" if approved else "denied")
        return approved
