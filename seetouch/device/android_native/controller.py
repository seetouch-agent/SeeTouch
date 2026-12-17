"""NativeAndroidController:DeviceController 的 on-device 实现。

与 device/android/controller.py(uiautomator2 + adb,PC 端)对应,
本实现跑在手机 APP 进程内,所有设备操作经 Chaquopy 调 Kotlin
com.seetouch.app.bridge.DeviceBridge(背后是 AccessibilityService)。

OPEN 解析完全复用 AppLauncher;应用索引数据源走 DeviceBridge
(PackageManager 枚举桌面可启动应用的 显示名 -> package)。
"""

from __future__ import annotations

import io
import logging
import time
from typing import Tuple

from PIL import Image

from ..base import DeviceError
from ...safety.screen import ScreenSafety, ScreenCheckRequired
from ...harness import nodes_from_rows, render_nodes
from ...perception.screen import norm_to_pixel
from ..android.app_index import AppIndexEntry
from ..android.app_launcher import AppLauncher, DEFAULT_LAUNCH_VERIFY_TIMEOUT


logger = logging.getLogger(__name__)

SCROLL_DURATION_MS = 400

# 启动后等待前台的秒数;冷启动 + 权限弹窗经常超过 3s(#94)。
LAUNCH_VERIFY_TIMEOUT_SECONDS = DEFAULT_LAUNCH_VERIFY_TIMEOUT


def _bridge():
    """延迟导入 Kotlin DeviceBridge(只有 Chaquopy 运行时才有 java 包)。"""
    try:
        from com.seetouch.app.bridge import DeviceBridge  # type: ignore[import-not-found]
    except ImportError as exc:
        raise DeviceError(
            "DeviceBridge unavailable: not running inside SeeTouch Android app"
        ) from exc
    return DeviceBridge


class NativeAndroidController:
    """AccessibilityService 驱动的 on-device DeviceController 实现。"""

    def __init__(self):
        self._b = _bridge()
        # Readiness can change after the UI check. Construct without taking an
        # observation so Runner can persist intent before its recoverable gate.
        self._screen_geometry: Tuple[int, int, int] | None = None
        self._launcher = AppLauncher(
            installed_packages_getter=self._installed_packages,
            start_app=self._start_app,
            go_home=self.go_home,
            verify_launch=self._verify_launch,
            index_source=_BridgeAppIndexSource(self._b),
            verify_timeout=LAUNCH_VERIFY_TIMEOUT_SECONDS,
        )

    # ------------------------- DeviceController API -------------------------

    def set_control_revision(self, revision: int) -> None:
        self._b.expectRevision(revision)

    def screen_safety(self) -> ScreenSafety:
        try:
            status, reason = [str(value) for value in self._b.screenSafety()]
            return ScreenSafety(status, reason)
        except Exception:
            return ScreenSafety("unknown")

    def recovery_status(self) -> str:
        """Value-free readiness signal; screen inspection remains independent."""
        try:
            probe = getattr(self._b, "recoveryStatus", None)
            if not callable(probe):
                return "ready"  # Compatibility with old bridge/test adapters.
            value = str(probe())
            return value if value in {"ready", "accessibility_unavailable", "device_disconnected"} else "accessibility_unavailable"
        except Exception:
            return "accessibility_unavailable"

    def takeover_reason(self) -> str | None:
        check = self.screen_safety()
        # Only a non-clear screen needs takeover. A clear screen may carry a
        # diagnostic reason; returning it here would loop takeovers forever.
        return check.reason or None if check.status != "clear" else None

    def screenshot(self) -> Image.Image:
        try:
            png = bytes(self._b.screenshotPng())
        except Exception:
            check = self.screen_safety()
            if check.status != "clear":
                raise ScreenCheckRequired(check) from None
            raise DeviceError("screenshot failed; no image released") from None
        image = Image.open(io.BytesIO(png)).convert("RGB")
        self._remember_screenshot(image)
        return image

    def _remember_screenshot(self, image: Image.Image) -> None:
        """takeScreenshot(DEFAULT_DISPLAY) 是整屏图,坐标换算以它为准。"""
        rotation = self._query_rotation()
        geometry = (int(image.width), int(image.height), rotation % 4)
        if geometry != self._screen_geometry:
            logger.info("screen geometry updated from screenshot: %s -> %s",
                        self._screen_geometry, geometry)
        self._screen_geometry = geometry

    def _query_rotation(self) -> int:
        try:
            return int(self._b.screenRotation()) % 4
        except Exception as exc:
            logger.debug("screenRotation unavailable: %s", exc)
            return self._screen_geometry[2] if self._screen_geometry else 0

    def _action(self, name: str, *args) -> bool:
        try:
            result = bool(getattr(self._b, name)(*args))
        except Exception:
            result = False
        if not result:
            check = self.screen_safety()
            if check.status != "clear":
                raise ScreenCheckRequired(check) from None
        return result

    def screen_size(self) -> Tuple[int, int]:
        width, height, _ = self.screen_geometry()
        return width, height

    def screen_geometry(self) -> Tuple[int, int, int]:
        if self._screen_geometry is None:
            return self.refresh_screen_geometry()
        return self._screen_geometry

    def refresh_screen_geometry(self) -> Tuple[int, int, int]:
        """向 Bridge 重新查询默认显示屏的真实几何。"""
        try:
            geometry = (
                int(self._b.screenWidth()),
                int(self._b.screenHeight()),
                int(self._b.screenRotation()) % 4,
            )
        except Exception as exc:
            # 旧版 Bridge 没有这些方法时退回缓存,避免设备层直接不可用。
            logger.debug("screen geometry query failed: %s", exc)
            return self._screen_geometry or (0, 0, 0)
        if geometry != self._screen_geometry:
            logger.info("screen geometry refreshed: %s -> %s", self._screen_geometry, geometry)
        self._screen_geometry = geometry
        return geometry

    def click(self, x_norm: int, y_norm: int) -> None:
        x, y = norm_to_pixel(x_norm, y_norm, self.screen_size())
        logger.debug("click norm=(%s,%s) px=(%s,%s)", x_norm, y_norm, x, y)
        if not self._action("click", x, y):
            raise DeviceError(f"click({x},{y}) gesture dispatch failed", code="gesture_failed")

    def long_press(self, x_norm: int, y_norm: int) -> None:
        x, y = norm_to_pixel(x_norm, y_norm, self.screen_size())
        logger.debug("long_press norm=(%s,%s) px=(%s,%s)", x_norm, y_norm, x, y)
        if not self._action("longClick", x, y):
            raise DeviceError(f"long_press({x},{y}) gesture dispatch failed", code="gesture_failed")

    def type_text(self, text: str) -> None:
        if not text:
            return
        if not self._action("typeText", text):
            raise DeviceError("type_text failed: no focused editable field")

    def press_enter(self) -> None:
        """在焦点输入框触发 IME 回车/搜索键,提交输入内容(#95)。"""
        if not self._action("pressEnter"):
            raise DeviceError("press_enter failed: no focused editable field")

    def ime_visible(self) -> bool | None:
        """软键盘是否可见;经 Bridge 读无障碍窗口列表,失败时返回 None。"""
        try:
            probe = getattr(self._b, "imeVisible", None)
            if not callable(probe):
                return None  # 旧版 Bridge 没有该方法。
            return bool(probe())
        except Exception as exc:
            logger.debug("ime_visible unavailable: %s", exc)
            return None

    def focused_text(self) -> str | None:
        try:
            value = self._b.focusedText()
            return value if isinstance(value, str) else None
        except Exception as exc:
            logger.debug("focused_text unavailable: %s", exc)
            return None

    def scroll(
        self,
        start_norm: Tuple[int, int],
        end_norm: Tuple[int, int],
    ) -> None:
        size = self.screen_size()
        fx, fy = norm_to_pixel(start_norm[0], start_norm[1], size)
        tx, ty = norm_to_pixel(end_norm[0], end_norm[1], size)
        if not self._action("swipe", fx, fy, tx, ty, SCROLL_DURATION_MS):
            raise DeviceError("scroll gesture dispatch failed", code="gesture_failed")

    def resolve_app(self, name: str) -> str | None:
        return self._launcher.resolve(name)

    def open_resolved_app(self, package: str) -> None:
        self._launcher.open_resolved(package)

    def open_app(self, name_or_package: str) -> None:
        self._launcher.open(name_or_package)

    def go_home(self) -> None:
        if not self._action("pressHome"):
            raise DeviceError("press HOME failed")
        # 等窗口切换事件到达,避免紧跟其后的 current_app() 读到旧前台
        # (视觉兜底 baseline 依赖此值,读到旧值会误学 launcher 包名)
        time.sleep(0.6)

    def back(self) -> None:
        if not self._action("pressBack"):
            raise DeviceError("press BACK failed")

    def current_app(self) -> str | None:
        try:
            pkg = self._b.currentPackage()
            return str(pkg) if pkg is not None else None
        except Exception:
            return None

    def app_label(self, package: str) -> str | None:
        """包名 -> 显示名;索引来自 PackageManager 的可启动应用列表。"""
        return self._launcher.label_for(package)

    def learn_app_from_visual(self, request: str, package: str) -> None:
        self._launcher.learn_from_visual(request, package)

    def ui_elements(self, limit: int = 120) -> list[dict]:
        """结构化控件列表（供 harness 做落点校准与界面签名）。"""
        try:
            rows = [str(row) for row in self._b.uiNodes()]
        except Exception as exc:
            logger.warning("uiNodes failed: %s", exc)
            return []
        width, height = self.refresh_screen_geometry()[:2]
        nodes = nodes_from_rows(rows, screen=(width, height))
        return [
            {
                "text": node.text,
                "desc": node.desc,
                "resource": node.resource,
                "class": node.cls,
                "bounds": node.bounds,
                "clickable": node.clickable,
                "scrollable": node.scrollable,
                "editable": node.editable,
                "focused": node.focused,
                "password": node.password,
                "hint": node.hint,
                "checked": node.checked,
                "selected": node.selected,
                "enabled": node.enabled,
            }
            for node in nodes[:limit]
        ]

    def ui_context(self, limit: int = 90, max_chars: int = 6000) -> str:
        try:
            rows = [str(row) for row in self._b.uiNodes()]
        except Exception as exc:
            logger.warning("uiNodes failed: %s", exc)
            return ""
        width, height = self.refresh_screen_geometry()[:2]
        nodes = nodes_from_rows(rows, screen=(width, height))[:limit]
        return render_nodes(nodes, (width, height), limit=limit, max_chars=max_chars)

    # ------------------------- 内部 helpers -------------------------

    def _installed_packages(self) -> list[str]:
        try:
            return [str(p) for p in self._b.installedPackages()]
        except Exception as exc:
            logger.warning("installedPackages failed: %s", exc)
            return []

    def _start_app(self, package: str) -> None:
        if not self._action("startApp", package):
            raise DeviceError(f"no launch intent for package: {package}")

    def _verify_launch(
        self, package: str, timeout: float = LAUNCH_VERIFY_TIMEOUT_SECONDS
    ) -> bool:
        """轮询前台包名;冷启动慢时不能过早判定"未安装"(#94)。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.current_app() == package:
                return True
            time.sleep(0.3)
        logger.info("verify_launch(%s) timeout; current=%s", package, self.current_app())
        return False


class _BridgeAppIndexSource:
    """AppIndexSource 实现:经 DeviceBridge 枚举桌面可启动应用。

    Bridge 返回 "package\tlabel" 行数组;控制器生命周期内缓存一次
    (每个任务新建控制器,天然按任务刷新)。
    """

    def __init__(self, bridge):
        self._bridge = bridge
        self._cache: list[AppIndexEntry] | None = None

    def entries(self) -> list[AppIndexEntry]:
        if self._cache is not None:
            return self._cache
        result: list[AppIndexEntry] = []
        try:
            for line in self._bridge.launchableApps():
                package, _, label = str(line).partition("\t")
                if package and label:
                    result.append(AppIndexEntry(label=label, package=package))
        except Exception as exc:
            logger.warning("launchableApps failed: %s", exc)
            return []
        self._cache = result
        return result
