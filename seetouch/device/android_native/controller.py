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

from ..base import DeviceError, OpenAppNotFound
from ...core.exceptions import NoFocusedInput
from ...safety.screen import ScreenSafety, ScreenCheckRequired
from ...harness import nodes_from_rows, render_nodes
from ...perception.screen import norm_to_pixel, pixel_to_norm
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

    def type_text(self, text: str) -> str | None:
        if not text:
            return
        report = getattr(self._b, "textDispatchStatus", None)
        if callable(report):
            try:
                status = str(report(text))
            except Exception:
                status = "unknown"
            if status == "completed":
                return
            if status == "already_equal":
                return status
            check = self.screen_safety()
            if check.status != "clear":
                raise ScreenCheckRequired(check)
            if status == "no_focused_input":
                raise NoFocusedInput()
            note_errors = {
                "note_body_unsupported": "此正文框不支持自动输入。只需记录标题时可点击这条新笔记的空标题栏。用户指定正文时需人工填写。",
                "note_title_not_empty": "当前笔记已有其他标题，请核对所选笔记，保留已有内容。",
                "note_focus_changed": "笔记焦点或任务控制状态已变化，请重新查看界面。",
            }
            if status in note_errors:
                raise NoFocusedInput(f"尚未写入。{note_errors[status]}", code=status)
            if status == "note_write_unverified":
                raise DeviceError("笔记写入结果未能核实，请先检查当前内容。", code="text_write_unverified",
                                  context={"dispatched": True})
        elif self._action("typeText", text):
            return
        raise DeviceError("type_text dispatch result unavailable")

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

    def open_resolved_app(self, package: str) -> str:
        # installedPackages() enumerates LAUNCHER entries. Missing from that list does not prove uninstall.
        try:
            started = self._b.startApp(package)
        except Exception:
            check = self.screen_safety()
            if check.status != "clear":
                raise ScreenCheckRequired(check) from None
            raise DeviceError("无法确认打开目标应用的请求是否已派发") from None
        if not started:
            raise OpenAppNotFound(package, [])
        return "started"

    def home_window_token(self, source: str) -> str | None:
        try:
            value = self._b.homeWindowToken(source)
            return str(value) if value else None
        except Exception:
            return None

    def home_launch_component(self, package: str) -> str | None:
        try:
            value = self._b.homeLaunchComponent(package)
            return str(value) if value else None
        except Exception:
            return None

    def check_home_window(self, source: str, expected: str) -> str:
        check = getattr(self._b, "checkHomeWindow", None)
        if not callable(check):
            return "same" if self.home_window_token(source) == expected else "changed"
        try:
            state = str(check(source, expected))
        except Exception:
            return "unavailable"
        return state if state in {"same", "changed", "unavailable", "overlay"} else "changed"

    def open_from_home(self, source: str, token: str, package: str, component: str) -> str:
        status = str(self._b.startHomeApp(source, token, package, component))
        if status == "unavailable":
            raise OpenAppNotFound(package, [])
        return status

    def approved_launch_foreground(self) -> str | None:
        value = self._b.activeApplicationPackage()
        return str(value) if value else None

    def bili_window_marker(self) -> tuple[str, int, int, int] | None:
        """Opaque service/task scope and observed foreground changes, with no user content."""
        try:
            scope, boundary, changes, window = self._b.biliWindowMarker()
            marker = (str(scope), int(boundary), int(changes), int(window))
            if marker[0] and "|" not in marker[0] and min(marker[1:]) >= 0:
                return marker
        except Exception:
            pass
        return None

    @staticmethod
    def bili_window_path(before, now) -> str:
        def valid(marker):
            return (isinstance(marker, tuple) and len(marker) == 4 and isinstance(marker[0], str)
                    and bool(marker[0]) and all(type(n) is int and n >= 0 for n in marker[1:]))

        if not valid(before) or not valid(now):
            return "unavailable"
        if before == now:
            return "same"
        if before[:2] == now[:2] and now[2] == before[2] + 1:
            return "next"
        return "changed"

    def bili_intro_tab(self, marker) -> tuple[int, int] | None:
        if self.bili_window_path(marker, marker) != "same":
            return None
        try:
            target = self._b.biliIntroTab("|".join(map(str, marker)))
            if target is None:
                return None
            x, y = map(int, target)
            width, height = self.screen_size()
            if 0 <= x < width and 0 <= y < height:
                return pixel_to_norm(x, y, (width, height))
        except Exception:
            pass
        return None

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
                "checked": node.checked,
                "selected": node.selected,
                "enabled": node.enabled,
                "password": node.password,
                "shown_hint": node.shown_hint,
                "hint": node.hint,
                **({"package": node.package, "result_role": node.result_role,
                    "result_title": node.result_title, "result_list_start": node.result_list_start}
                   if node.result_role else {}),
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

    Bridge 返回包名、当前显示名和可选本地化显示名;控制器生命周期内缓存一次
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
                fields = str(line).split("\t")
                if len(fields) >= 2 and fields[0] and fields[1]:
                    result.append(AppIndexEntry(label=fields[1], package=fields[0], localized_labels=tuple(fields[2:])))
        except Exception as exc:
            logger.warning("launchableApps failed: %s", exc)
            return []
        self._cache = result
        return result
