"""Deterministic task/app restrictions, shared by every execution entry point.

The model does not choose whether these restrictions apply. Rules are deliberately
small and configurable; an application name is checked again immediately before
OPEN, and an unexpected foreground payment app requests a safe pause.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class PolicyDecision:
    kind: Literal["allow", "deny", "pause"]
    code: str = ""
    reason: str = ""

    @property
    def allowed(self) -> bool:
        return self.kind == "allow"


DEFAULT_BLOCKED_APPS = (
    "支付宝", "某银行 App", "银行App", "com.eg.android.AlipayGphone",
)
DEFAULT_FORBIDDEN_PATTERNS = (
    r"(?:刷|自动看).{0,12}(?:金币|赚钱|收益)",
    r"(?:抢票|抢.{0,8}(?:火车票|高铁票))",
    r"(?:通讯录.{0,12}(?:所有|全部)|群发).{0,20}(?:推广|广告|消息)",
)

_FINANCIAL_APP = r"(?:支付宝|Alipay|[^\s，。；、]{0,8}银行\s*(?:App|应用))"
_FINANCIAL_APP_ACCESS = re.compile(
    rf"(?:打开|进入|登录|启动|切换到|跳转(?:到|至)?|唤起|使用|用)"
    rf"[^，。；\n]{{0,8}}?{_FINANCIAL_APP}"
    rf"(?!\s*(?:作为|用作|做为)\s*(?:支付|付款)方式)",
    re.I,
)


_FORCE_STOP = re.compile(r"强(?:行|制)?(?:停止|关闭|结束|停掉|停)|\bforce[- ]?(?:stop|quit)\b", re.I)


def unrequested_force_stop(instruction: str, proposed: str) -> bool:
    """A stalled app doesn't imply permission to force-stop it via Settings."""
    if not _FORCE_STOP.search(proposed):
        return False
    return not _FORCE_STOP.search(instruction) or bool(re.search(
        r"(?:不要|不得|禁止|不能|无需|别|do not|don't|never).{0,10}(?:" + _FORCE_STOP.pattern + ")", instruction, re.I))


def opens_financial_app(text: str) -> bool:
    """Identify an explicit app access request, without matching a later choice."""
    return bool(_FINANCIAL_APP_ACCESS.search(text))


class SafetyPolicy:
    """Fail-closed policy for prohibited tasks and financial applications.

    ``blocked_apps`` replaces the default list. ``forbidden_patterns`` replaces
    the default task patterns. Inputs are configuration, never model outputs.
    Generic bank-app labels and bank package names are blocked independently of
    the list so a model cannot evade the rule by changing a display name.
    """

    def __init__(self, blocked_apps=None, forbidden_patterns=None):
        self.blocked_apps = tuple(DEFAULT_BLOCKED_APPS if blocked_apps is None else blocked_apps)
        patterns = DEFAULT_FORBIDDEN_PATTERNS if forbidden_patterns is None else forbidden_patterns
        self.forbidden_patterns = tuple(re.compile(value, re.I) for value in patterns)

    def _blocked(self, value: str | None) -> bool:
        text = (value or "").strip().casefold().replace(" ", "")
        if not text:
            return False
        if any(str(app).strip().casefold().replace(" ", "") == text for app in self.blocked_apps):
            return True
        return bool(re.search(r"银行(?:app|应用)?$|(?:^|[._])(?:bank|alipay)(?:[._]|$)", text))

    def check_task(self, instruction: str) -> PolicyDecision:
        text = instruction or ""
        if any(pattern.search(text) for pattern in self.forbidden_patterns):
            return PolicyDecision("deny", "policy_prohibited_task", "该任务属于禁止自动执行的场景。")
        if opens_financial_app(text):
            return PolicyDecision("deny", "policy_blocked_app", "不自动进入银行或支付黑名单应用。")
        return PolicyDecision("allow")

    def check_open(self, target: str) -> PolicyDecision:
        if self._blocked(target):
            return PolicyDecision("deny", "policy_blocked_app", "目标属于银行或支付黑名单应用。")
        return PolicyDecision("allow")

    def check_foreground(self, before: str | None, after: str | None, **context) -> PolicyDecision:
        if self._blocked(after):
            return PolicyDecision("pause", "policy_blocked_foreground", "进入支付或银行应用，已停止自动操作，请核对。")
        return PolicyDecision("allow")
