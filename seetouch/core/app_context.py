"""跨应用切换的上下文跟踪。

Runner 在每步开始读一次前台包名交给 AppTracker:
  - 识别 应用A -> 应用B、应用 -> 桌面、桌面 -> 应用 的切换
  - 维护本次任务访问过的应用序列(有界、按最近访问排序)
  - 离开某个应用时保留它最后一步的界面摘要,供下一步 prompt 传递

这里只负责"上下文":不负责启动应用(见 device/android/app_launcher.py),
也不替模型决定跨应用时该搬运哪些信息——只把必要信息带到下一步,
避免切换后模型只能从截图中重新猜自己刚才在哪个应用、看到了什么。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable


logger = logging.getLogger(__name__)

DESKTOP_LABEL = "桌面"
MAX_VISITED_APPS = 8
MAX_SNAPSHOT_CHARS = 200

# 常见系统桌面包名。识别不到时按普通应用处理,不会误判成桌面。
_LAUNCHER_PACKAGES = frozenset({
    "com.android.launcher",
    "com.android.launcher2",
    "com.android.launcher3",
    "com.google.android.apps.nexuslauncher",
    "com.miui.home",
    "com.huawei.android.launcher",
    "com.hihonor.android.launcher",
    "com.oppo.launcher",
    "com.coloros.launcher",
    "com.coloros.home",
    "com.vivo.launcher",
    "com.bbk.launcher2",
    "com.sec.android.app.launcher",
    "com.teslacoilsw.launcher",
    "app.lawnchair",
})


def is_desktop_package(package: str | None) -> bool:
    """判断包名是否为桌面(launcher)。"""
    if not package:
        return False
    if package in _LAUNCHER_PACKAGES:
        return True
    lowered = package.lower()
    return "launcher" in lowered or lowered.endswith(".home")


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _truncate(text: str, limit: int = MAX_SNAPSHOT_CHARS) -> str:
    cleaned = _clean(text)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


@dataclass(frozen=True)
class AppRef:
    """一个前台应用的标识:包名 + 给模型看的显示名。"""

    package: str
    label: str

    def describe(self) -> str:
        if self.label == self.package:
            return self.package
        return f"{self.label}（{self.package}）"


@dataclass(frozen=True)
class AppSwitch:
    """一次跨应用切换。left_summary 是离开前最后一步的界面摘要。"""

    before: AppRef
    after: AppRef
    left_summary: str = ""


def _is_system_surface(before: AppRef, ref: AppRef) -> bool:
    """新前台没有显示名且不是桌面时,视为当前应用内的系统界面。

    设置内搜索(settings.intelligence)、权限弹窗(permissioncontroller)、
    分享面板等系统组件会改变前台包名,但用户仍停留在原应用。
    索引整体不可用时 before 同样没有显示名,此时不过滤,避免完全丢失切换。
    """
    return (
        before.label != before.package
        and ref.label == ref.package
        and not is_desktop_package(ref.package)
    )


class AppTracker:
    """按步记录前台应用,产出给模型的应用上下文。

    Args:
        label_for:    包名 -> 显示名的反查函数(通常来自应用索引)。
                      返回 None/异常时退回包名本身。
        max_visited:  访问序列上限,超出后丢弃最早的记录。
    """

    def __init__(
        self,
        label_for: Callable[[str], str | None] | None = None,
        max_visited: int = MAX_VISITED_APPS,
    ):
        if max_visited < 1:
            raise ValueError("max_visited must be >= 1")
        self._label_for = label_for
        self._max_visited = max_visited
        self._current: AppRef | None = None
        self._last_summary = ""
        self._visited: list[AppRef] = []

    def reset(self) -> None:
        """开始新任务时清空。"""
        self._current = None
        self._last_summary = ""
        self._visited = []

    @property
    def current(self) -> AppRef | None:
        return self._current

    @property
    def visited(self) -> list[AppRef]:
        return list(self._visited)

    def observe(self, package: str | None) -> AppSwitch | None:
        """记录本步前台应用。

        Returns:
            发生切换时返回 AppSwitch;首次观察、同一应用、读取失败返回 None。
            读取失败(package 为空)时保持上一次状态,避免把采样失败当成切换。
        """
        if not package:
            return None
        ref = self._ref(package)
        if self._current is not None and ref.package == self._current.package:
            return None

        before = self._current
        if before is not None and _is_system_surface(before, ref):
            # 设置内搜索、权限弹窗、分享面板等系统组件会改变前台包名,
            # 但用户仍停留在原应用里,不当作跨应用切换。
            return None

        left_summary = self._last_summary if before is not None else ""
        self._current = ref
        self._last_summary = ""
        self._remember(ref)
        if before is None:
            return None
        return AppSwitch(before=before, after=ref, left_summary=left_summary)

    def record_summary(self, summary: str) -> None:
        """记录当前应用本步的界面摘要,切换时带进下一步 prompt。"""
        if summary:
            self._last_summary = _truncate(summary)

    def prompt_note(self, switch: AppSwitch | None) -> str:
        """生成本步注入 prompt 的应用上下文文本。"""
        current = self._current
        if current is None:
            return ""
        lines = [f"当前前台应用：{current.describe()}"]
        if switch is not None:
            lines.append(
                f"本步已从 {switch.before.describe()} 切换到 {current.describe()}。"
            )
            if switch.left_summary:
                lines.append(
                    f"离开 {switch.before.label} 时的界面：{switch.left_summary}"
                )
        if len(self._visited) > 1:
            lines.append("本次已访问：" + " → ".join(ref.label for ref in self._visited))
        return "\n".join(lines)

    # ----------------------- 内部 -----------------------

    def _ref(self, package: str) -> AppRef:
        if is_desktop_package(package):
            return AppRef(package=package, label=DESKTOP_LABEL)
        label = ""
        if self._label_for is not None:
            try:
                label = _clean(self._label_for(package))
            except Exception as exc:
                logger.warning("app label lookup failed for %s: %s", package, exc)
                label = ""
        return AppRef(package=package, label=label or package)

    def _remember(self, ref: AppRef) -> None:
        self._visited = [item for item in self._visited if item.package != ref.package]
        self._visited.append(ref)
        if len(self._visited) > self._max_visited:
            self._visited = self._visited[-self._max_visited:]


__all__ = [
    "AppRef",
    "AppSwitch",
    "AppTracker",
    "DESKTOP_LABEL",
    "MAX_SNAPSHOT_CHARS",
    "MAX_VISITED_APPS",
    "is_desktop_package",
]
