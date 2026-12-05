"""Execution-time checks. Task wording never grants permission for an action."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from ..core.action import ActionOutput
from ..core.task import Task
from .policy import SafetyPolicy
from .action_context import bulk_context, bulk_intent


logger = logging.getLogger(__name__)


# 任务级敏感关键词:出现在 user instruction 时进入"敏感模式"
SENSITIVE_TASK_KEYWORDS: tuple[str, ...] = (
    "支付", "付款", "结账", "下单", "买", "购买", "订",
    "提交", "确认", "签到打卡",
    "发送", "发布", "发表", "发消息", "发评论",
    "删除", "清除",
    "转账", "转钱", "提现",
    "登录", "注册",
)

# 可单独表明动作后果的词。确认、确定需要结合当前界面判断。
SENSITIVE_ACTION_KEYWORDS: tuple[str, ...] = (
    "支付", "付款", "立即支付", "确认支付",
    "下单", "确认下单", "立即下单", "提交订单", "结算",
    "提交", "立即购买",
    "发送", "发布", "发表", "转发", "群发", "多选", "全选",
    "删除", "确认删除", "清空", "清除数据",
    "立即叫车", "确认叫车", "呼叫",
    "转账", "提现",
    "授予", "允许", "授权", "安装", "卸载", "修改密码", "关闭锁屏",
    "修改安全", "修改账号", "更改密码", "更改权限",
)

_UI_LABEL = re.compile(r'(?:text|desc)="([^"]*)"')
_GENERIC_CONFIRMATION = re.compile(
    r'(?:点击|点按|轻触|长按|按下|选择)?\s*(?:(?:弹窗中|右侧|右下角|左侧|左下角)的?\s*)?'
    r'["“「『]?(?:确认|确定)["”」』]?\s*(?:按钮|键)?[。！.!]?'
)
_SENSITIVE_CONFIRMATION_CONTEXT = re.compile(
    r"(?:确认|确定|是否|即将|将)\s*(?:要\s*)?(?:支付|付款|结算|下单|转账|发送|转发|发布|"
    r"删除|清空|清除数据|授权|授予|卸载|安装|修改密码|更改权限)"
    r"|提交订单|应付金额|支付页|付款页|支付确认|付款确认|删除后|无法恢复|允许访问"
    r"|永久|不可撤销|无法撤销|不可恢复|覆盖原|重置|注销账号"
    r"|(?:允许|同意)[^\n]{0,12}访问"
    r"|^(?:删除|清空|支付|付款|结算|转账|卸载|授权)$",
    re.MULTILINE,
)


@dataclass(frozen=True)
class RiskAssessment:
    required: bool
    source: str = ""
    reason: str = ""


def assess_action(out: ActionOutput, ui_context: str = "") -> RiskAssessment:
    if out.action.type not in {"CLICK", "TYPE", "LONG_PRESS"}:
        return RiskAssessment(False)
    candidates = []
    point = out.action.parameters.get("point")
    if out.action.type in {"CLICK", "LONG_PRESS"} and isinstance(point, (list, tuple)) and len(point) == 2:
        try:
            for row in ui_context.splitlines():
                center = re.search(r'center=\[(\d+),\s*(\d+)\]', row)
                if center and "click" in row.split("flags=")[-1]:
                    distance = sum((float(p) - int(c)) ** 2 for p, c in zip(point, center.groups()))
                    bounds = re.search(r'bounds=\[(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\]', row)
                    inside = False
                    if bounds:
                        x1, y1, x2, y2 = map(int, bounds.groups())
                        cx, cy = map(int, center.groups())
                        if cx > 0 and cy > 0 and x1 + x2 > 0 and y1 + y2 > 0:
                            # bounds are physical pixels; center is normalized.
                            px = float(point[0]) * (x1 + x2) / (2 * cx)
                            py = float(point[1]) * (y1 + y2) / (2 * cy)
                            inside = x1 <= px <= x2 and y1 <= py <= y2
                    if inside or distance <= 40 ** 2:
                        candidates.extend(("target_node", label) for label in _UI_LABEL.findall(row) if label)
        except (ValueError, TypeError, OverflowError):
            pass
    candidates.append(("action_summary", out.action_summary or ""))
    # A payment label elsewhere on a page must not turn BACK/search into a payment.
    # Screen context is only a fallback for an undescribed input/click.
    if not out.action_summary:
        candidates.append(("screen_summary", out.screen_summary or ""))
    for source, text in candidates:
        for keyword in SENSITIVE_ACTION_KEYWORDS:
            if keyword in text:
                return RiskAssessment(True, source, keyword)
        if re.search(r'\b(pay|send|publish|delete|uninstall|install|allow|grant|transfer|submit)\b', text, re.I):
            return RiskAssessment(True, source, "sensitive_target")
    if out.action.type in {"CLICK", "LONG_PRESS"} and any(
        _GENERIC_CONFIRMATION.fullmatch(text.strip()) for source, text in candidates
        if source in {"target_node", "action_summary"}
    ):
        # For a generic affirmative button, look for a stated effect in the
        # visible UI copy. Other actionable controls may belong to a different operation.
        visible_copy = "\n".join(
            label.strip() for row in ui_context.splitlines()
            if row.strip() and row.strip().split(" ")[-1].startswith("flags=")
            for label in _UI_LABEL.findall(row)
        )
        for source, text in (("ui_context", visible_copy), ("screen_summary", out.screen_summary or "")):
            match = _SENSITIVE_CONFIRMATION_CONTEXT.search(text)
            if match:
                return RiskAssessment(True, source, match.group())
    return RiskAssessment(False)


def task_is_sensitive(instruction: str) -> bool:
    text = (instruction or "").strip()
    if not text:
        return False
    return any(kw in text for kw in SENSITIVE_TASK_KEYWORDS) or bulk_intent(text)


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

    def needs_confirmation(self, task: Task, out: ActionOutput, *, ui_context: str = "", context: dict | None = None) -> bool:
        context = context or bulk_context(task.instruction if task_is_sensitive(task.instruction) else "", out.action_summary or "", ui_context, out.action.type)
        self.confirmation_context = context
        self.last_assessment = RiskAssessment(True, "device_context", context["category"]) if context else assess_action(out, ui_context)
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
