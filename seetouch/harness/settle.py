"""动作后的界面稳定等待(对应 SRS FR-EXE-01 第⑤步)。

现在的实现是固定 ``sleep(action_settle_seconds)``:快了会截到旧画面,
慢了每步白等 1 秒。这里改成和 Android ``UiDevice.waitForIdle()``、
Appium 的 idle 等待相同的思路——反复采样界面签名,连续一段时间没有
变化就认为稳定,并用超时上限兜底。

签名优先取无障碍节点(便宜、稳定),取不到再退回截图哈希(贵但可用)。
两条路都不通时返回 ``mode="none"``,由调用方退回固定等待。
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

logger = logging.getLogger(__name__)

DEFAULT_QUIET_SECONDS = 0.45
DEFAULT_TIMEOUT_SECONDS = 3.0
DEFAULT_POLL_SECONDS = 0.15
_MAX_POLLS = 200


@dataclass(frozen=True)
class SettleOutcome:
    """一次稳定等待的结果。"""

    stable: bool
    elapsed: float
    polls: int
    mode: str
    capped: bool


class _SnapshotDevice(Protocol):
    def ui_elements(self, limit: int = ...) -> list[dict[str, Any]]: ...

    def screenshot(self) -> Any: ...


def signature_from_elements(elements: list[dict[str, Any]]) -> str:
    """把控件列表压成一个稳定签名。

    只看文字、描述、类名、边界和可点击性:这些字段足够区分界面,
    又不会被 ``focused`` 之类的瞬时状态抖动干扰。
    """
    parts: list[str] = []
    for element in elements:
        parts.append(
            "\x1f".join(
                str(element.get(key, ""))
                for key in ("text", "desc", "class", "bounds", "clickable", "package")
            )
        )
    digest = hashlib.sha1("\x1e".join(parts).encode("utf-8", "replace"))
    return f"{len(elements)}:{digest.hexdigest()}"


def _ui_signature(device: _SnapshotDevice) -> str | None:
    try:
        elements = device.ui_elements()
    except Exception as exc:  # 设备掉线或实现不支持
        logger.debug("ui_elements failed during settle: %s", exc)
        return None
    if not isinstance(elements, list) or not elements:
        return None
    return signature_from_elements(elements)


def _screenshot_signature(device: _SnapshotDevice) -> str | None:
    try:
        image = device.screenshot()
    except Exception as exc:
        logger.debug("screenshot failed during settle: %s", exc)
        return None
    if image is None:
        return None
    try:
        payload = image.tobytes()
    except Exception:
        return None
    if not isinstance(payload, (bytes, bytearray)):
        return None
    return hashlib.sha1(payload).hexdigest()


def _sample(
    device: _SnapshotDevice,
    fallback_screenshot: bool,
) -> tuple[str | None, str]:
    """采一次签名,返回 (签名, 模式)。"""
    signature = _ui_signature(device)
    if signature is not None:
        return signature, "ui"
    if fallback_screenshot:
        signature = _screenshot_signature(device)
        if signature is not None:
            return signature, "screenshot"
    return None, "none"


def wait_until_stable(
    device: _SnapshotDevice,
    *,
    quiet: float = DEFAULT_QUIET_SECONDS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    poll: float = DEFAULT_POLL_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    fallback_screenshot: bool = True,
) -> SettleOutcome:
    """等到界面连续 ``quiet`` 秒不变,最多等 ``timeout`` 秒。

    参数全部可注入,便于测试里用假时钟跑,不产生真实等待。
    """
    if quiet < 0 or timeout <= 0 or poll <= 0:
        raise ValueError("quiet must be >= 0, timeout and poll must be > 0")

    start = monotonic()
    signature, mode = _sample(device, fallback_screenshot)
    polls = 1
    if signature is None:
        return SettleOutcome(False, 0.0, polls, mode, False)

    last = signature
    changed_at = start
    while True:
        now = monotonic()
        if now - changed_at >= quiet:
            return SettleOutcome(True, now - start, polls, mode, False)
        if now - start >= timeout:
            return SettleOutcome(False, now - start, polls, mode, True)
        if polls >= _MAX_POLLS:
            return SettleOutcome(False, now - start, polls, mode, True)
        sleep(poll)
        polls += 1
        now = monotonic()
        current, current_mode = _sample(device, fallback_screenshot)
        if current is None:
            return SettleOutcome(False, now - start, polls, mode, False)
        mode = current_mode
        if current != last:
            last = current
            changed_at = now


def settle_note(outcome: SettleOutcome | None) -> str:
    """把稳定等待结果压成一条 trace note。"""
    if outcome is None:
        return "settle: fixed"
    state = "stable" if outcome.stable else ("capped" if outcome.capped else "unsupported")
    return (
        f"settle: {state} mode={outcome.mode} "
        f"elapsed={outcome.elapsed:.2f}s polls={outcome.polls}"
    )
