"""Value-free screen inspection contract shared by Runner and device adapters."""
from dataclasses import dataclass
from inspect import getattr_static
from typing import Literal

from ..core.exceptions import DeviceError

PASSWORD_REASON = "检测到密码输入，请在目标应用中手动完成验证。进入普通页面后，点击“继续”。"
UNKNOWN_REASON = "无法完整检查当前界面，已停止自动操作。请手动检查，进入普通页面后再继续。"
UNKNOWN_LIMIT_REASON = "连续三次无法核实当前界面的安全性，任务已结束。请回到普通页面后重新发起任务。"


@dataclass(frozen=True)
class ScreenSafety:
    status: Literal["clear", "sensitive", "unknown"]
    reason: str = ""

    def __post_init__(self):
        if self.status not in {"clear", "sensitive", "unknown"}:
            raise ValueError("invalid screen safety status")
        if self.status == "unknown":
            object.__setattr__(self, "reason", UNKNOWN_REASON)
        elif self.status == "sensitive" and not self.reason:
            object.__setattr__(self, "reason", PASSWORD_REASON)


class ScreenCheckRequired(DeviceError):
    """Device refused capture/dispatch; contains only a fixed, safe reason."""

    def __init__(self, check: ScreenSafety):
        self.check = check
        super().__init__(check.reason, code="screen_check_required")


def inspect_screen(device, *, check_nodes: bool = True, require_complete: bool = False) -> ScreenSafety:
    # Static discovery avoids inventing optional methods on legacy Mock devices.
    if getattr_static(device, "screen_safety", None) is not None:
        try:
            result = device.screen_safety()
            return result if isinstance(result, ScreenSafety) else ScreenSafety("unknown")
        except Exception:
            return ScreenSafety("unknown")
    if require_complete:
        # Only a full device inspection can release a previously blocked read.
        return ScreenSafety("unknown")
    try:
        detect = getattr(device, "takeover_reason", None)
        reason = detect() if callable(detect) else None
        if isinstance(reason, str) and reason.strip():
            return ScreenSafety("sensitive", reason)
        if check_nodes:
            from ..harness.nodes import is_password_element
            read = getattr(device, "ui_elements", None)
            if callable(read):
                elements = read()
                if isinstance(elements, list) and any(
                    is_password_element(node) for node in elements if isinstance(node, dict)
                ):
                    return ScreenSafety("sensitive")
    except Exception:
        return ScreenSafety("unknown")
    # Compatibility for legacy test/dev adapters without inspection capability.
    # Production Android adapters implement screen_safety and never use this path.
    return ScreenSafety("clear")
