"""AndroidController: uiautomator2 实现 DeviceController 接口。

调用前需要先 `python -m uiautomator2 init` 在手机上装好 atx-agent。
"""

from __future__ import annotations

import logging
from inspect import getattr_static
import re
import time
from typing import Tuple

from PIL import Image

from ..base import DeviceError
from ...safety.screen import ScreenSafety, ScreenCheckRequired, PASSWORD_REASON
from ...core.control import RunStopped, ReobserveRequired
from ...harness import nodes_from_elements, nodes_from_xml, render_nodes
from ...perception.screen import norm_to_pixel
from .app_index import AppListJsonSource
from .app_launcher import AppLauncher, DEFAULT_LAUNCH_VERIFY_TIMEOUT


logger = logging.getLogger(__name__)

# Android 系统默认长按阈值约 500ms,留出余量;与 on-device 端保持一致。
LONG_PRESS_DURATION_S = 0.8

# 启动后等待前台的秒数;冷启动 + 权限弹窗经常超过 3s(#94)。
LAUNCH_VERIFY_TIMEOUT_SECONDS = DEFAULT_LAUNCH_VERIFY_TIMEOUT


class AndroidController:
    """uiautomator2 驱动的 Android DeviceController 实现。"""

    def __init__(self, serial: str | None = None):
        """
        Args:
            serial: 设备 serial number;None 时自动选择(单设备场景)
        """
        try:
            import uiautomator2 as u2  # 延迟导入,避免无设备环境也能 import 这个模块
        except ImportError as exc:
            raise DeviceError(
                "uiautomator2 not installed. run: pip install uiautomator2"
            ) from exc

        try:
            self._d = u2.connect(serial) if serial else u2.connect()
        except Exception as exc:
            raise DeviceError(f"connect to android device failed: {exc}") from exc

        # (width, height, rotation);截图是坐标空间的权威来源,每次截图后刷新。
        self._screen_geometry: Tuple[int, int, int] | None = None
        self._launcher = AppLauncher(
            installed_packages_getter=self._safe_app_list,
            start_app=self._start_app,
            go_home=self.go_home,
            verify_launch=self._verify_launch,
            # PC 端索引源:helper APK 导出的 applist.json
            # (scripts/pull_applist.py 会同步一份到 ~/.seetouch/applist.json);
            # 文件缺失时索引为空,OPEN 自动退化为视觉兜底
            index_source=AppListJsonSource(),
            verify_timeout=LAUNCH_VERIFY_TIMEOUT_SECONDS,
        )

    def _verify_launch(
        self, package: str, timeout: float = LAUNCH_VERIFY_TIMEOUT_SECONDS
    ) -> bool:
        """轮询 app_current(),确认指定 package 已经在前台。

        冷启动 + 系统权限弹窗经常超过 3s,过短的超时会让"还在加载"被判成
        "未安装"(#94),因此默认给到 10s。
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            current = self.current_app()
            if current == package:
                return True
            time.sleep(0.3)
        logger.info("verify_launch(%s) timeout; current=%s", package, self.current_app())
        return False

    # ------------------------- DeviceController API -------------------------

    def screenshot(self) -> Image.Image:
        self._guard_screen()
        img = self._d.screenshot()
        # Capture can block while the foreground screen changes. Recheck before
        # returning the image to the runner for storage or inference.
        self._guard_screen()
        # u2 的 screenshot() 在新版本返回 PIL Image,旧版本可能返回 numpy
        if not isinstance(img, Image.Image):
            img = Image.fromarray(img)
        self._remember_screenshot(img)
        return img

    def _remember_screenshot(self, image: Image.Image) -> None:
        """截图尺寸就是手势注入的坐标空间,旋转/折叠/分屏后以此为准。"""
        rotation = self._screen_geometry[2] if self._screen_geometry else self._query_rotation()
        geometry = (int(image.width), int(image.height), rotation % 4)
        if geometry != self._screen_geometry:
            logger.info("screen geometry updated from screenshot: %s -> %s",
                        self._screen_geometry, geometry)
        self._screen_geometry = geometry

    def bind_control(self, control) -> None:
        self._control = control

    def recovery_status(self) -> str:
        """Probe the ADB transport before interpreting an unreadable UI tree.

        An attached transport does not imply a safe screen: the independent
        screen_safety inspection still runs and unknown remains fail-closed.
        """
        if getattr_static(self._d, "adb_device", None) is None:
            return "ready"  # Legacy adapters without a transport-state API.
        try:
            adb = self._d.adb_device
            if getattr_static(adb, "get_state", None) is None:
                return "ready"
            return "ready" if adb.get_state() == "device" else "device_disconnected"
        except Exception:
            return "device_disconnected"

    def set_control_revision(self, revision: int) -> None:
        self._revision = revision

    def _guard_screen(self) -> None:
        check = self.screen_safety()
        control = getattr(self, "_control", None)
        if control is not None:
            mode, revision = control.snapshot()
            if mode == "stopped":
                raise RunStopped()
            if mode != "running" or revision != getattr(self, "_revision", revision):
                raise ReobserveRequired()
        if check.status != "clear":
            raise ScreenCheckRequired(check)

    def screen_safety(self) -> ScreenSafety:
        """An unreadable, empty or truncated hierarchy is not a safe screen."""
        import xml.etree.ElementTree as ET
        from ...safety.privacy import credential_screen_reason
        try:
            root = ET.fromstring(self._d.dump_hierarchy(compressed=True))
            nodes = []
            stack = [(root, 0)]
            visited = 0
            while stack:
                node, depth = stack.pop()
                visited += 1
                if visited > 3000 or depth > 80:
                    return ScreenSafety("unknown")
                if node.tag == "node" and node.get("visible-to-user", "true") != "false":
                    nodes.append(node.attrib)
                    if node.get("password", "false").lower() == "true":
                        return ScreenSafety("sensitive")
                stack.extend((child, depth + 1) for child in node)
            if not nodes:
                return ScreenSafety("unknown")
            # 只有当前台真的是系统弹层/SeeTouch 自己时才算敏感；状态栏常驻节点不算（#90/#92）。
            foreground = None
            try:
                foreground = self.current_app()
            except Exception:
                pass
            if foreground in {"com.android.systemui", "com.seetouch.app"} and any(
                    node.get("package") == foreground and node.get("clickable") == "true"
                    for node in nodes):
                return ScreenSafety("sensitive", "请离开 SeeTouch 或通知栏，回到目标应用后继续")
            reason = credential_screen_reason(nodes)
            return ScreenSafety("sensitive", reason) if reason else ScreenSafety("clear")
        except Exception:
            return ScreenSafety("unknown")

    def takeover_reason(self) -> str | None:
        check = self.screen_safety()
        # Only a non-clear screen needs takeover. A clear screen may carry a
        # diagnostic reason; returning it here would loop takeovers forever.
        return check.reason or None if check.status != "clear" else None

    def screen_size(self) -> Tuple[int, int]:
        width, height, _ = self.screen_geometry()
        return width, height

    def screen_geometry(self) -> Tuple[int, int, int]:
        if self._screen_geometry is None:
            return self.refresh_screen_geometry()
        return self._screen_geometry

    def refresh_screen_geometry(self) -> Tuple[int, int, int]:
        """向设备重新查询几何。旋转/折叠/分屏后由 Runner 在派发前调用。"""
        width, height = self._d.window_size()
        geometry = (int(width), int(height), self._query_rotation() % 4)
        if geometry != self._screen_geometry:
            logger.info("screen geometry refreshed: %s -> %s", self._screen_geometry, geometry)
        self._screen_geometry = geometry
        return geometry

    def _query_rotation(self) -> int:
        """0/1/2/3 -> 0°/90°/180°/270°。u2 未公开 rotation,走 adbutils。"""
        device = getattr(self._d, "_dev", None)
        rotation = getattr(device, "rotation", None)
        if callable(rotation):
            try:
                return int(rotation()) % 4
            except Exception as exc:
                logger.debug("rotation query failed: %s", exc)
        return self._screen_geometry[2] if self._screen_geometry else 0

    def _note_rotation(self, rotation: int) -> None:
        """用层级 XML 根节点的 rotation 免费更新缓存;宽高互换只在奇偶变化时做。"""
        if self._screen_geometry is None:
            return
        width, height, previous = self._screen_geometry
        if rotation % 2 != previous % 2:
            width, height = height, width
        self._screen_geometry = (width, height, rotation % 4)

    def click(self, x_norm: int, y_norm: int) -> None:
        x, y = norm_to_pixel(x_norm, y_norm, self.screen_size())
        logger.debug("click norm=(%s,%s) px=(%s,%s)", x_norm, y_norm, x, y)
        self._guard_screen()
        self._d.click(x, y)

    def long_press(self, x_norm: int, y_norm: int) -> None:
        x, y = norm_to_pixel(x_norm, y_norm, self.screen_size())
        logger.debug("long_press norm=(%s,%s) px=(%s,%s)", x_norm, y_norm, x, y)
        self._guard_screen()
        self._d.long_click(x, y, duration=LONG_PRESS_DURATION_S)

    def type_text(self, text: str) -> None:
        # u2 在焦点输入框上 set_text 原生支持中文(走 atx-agent 调 UiAutomator)
        if not text:
            return
        self._guard_screen()
        try:
            field = self._d(focused=True)
            info = field.info
            if not isinstance(info, dict) or not info:
                raise ScreenCheckRequired(ScreenSafety("unknown"))
            if any(str(info.get(key, "")).lower() in {"true", "1"} for key in ("password", "isPassword")):
                raise ScreenCheckRequired(ScreenSafety("sensitive", PASSWORD_REASON))
            self._guard_screen()
            field.set_text(text)
        except (ScreenCheckRequired, RunStopped, ReobserveRequired):
            raise
        except Exception:
            # A failed set_text can already have taken effect. Do not send the
            # same content again into a potentially changed/focused field.
            raise DeviceError("type_text failed; manual verification required") from None

    def press_enter(self) -> None:
        """在焦点输入框按回车/搜索键,提交输入内容(#95)。"""
        self._guard_screen()
        try:
            self._d.press("enter")
        except Exception:
            raise DeviceError("press_enter failed; no focused input or key injection rejected") from None

    def ime_visible(self) -> bool | None:
        """软键盘是否可见;解析 dumpsys input_method,失败时返回 None。"""
        try:
            result = self._d.shell("dumpsys input_method")
            text = getattr(result, "output", None) or str(result)
        except Exception as exc:
            logger.debug("ime_visible query failed: %s", exc)
            return None
        match = re.search(r"m(?:Input|IsInputView)Shown=(true|false)", text)
        return match.group(1) == "true" if match else None

    def focused_text(self) -> str | None:
        self._guard_screen()
        try:
            info = self._d(focused=True).info
            if isinstance(info, dict) and (any(str(info.get(key, "")).lower() in {"true", "1"} for key in ("password", "isPassword"))):
                raise ScreenCheckRequired(ScreenSafety("sensitive"))
            text = info.get("text") if isinstance(info, dict) else None
            return text if isinstance(text, str) else None
        except ScreenCheckRequired:
            raise
        except Exception:
            return None

    def scroll(
        self,
        start_norm: Tuple[int, int],
        end_norm: Tuple[int, int],
    ) -> None:
        size = self.screen_size()
        fx, fy = norm_to_pixel(start_norm[0], start_norm[1], size)
        tx, ty = norm_to_pixel(end_norm[0], end_norm[1], size)
        logger.debug("scroll (%s,%s)->(%s,%s) px (%s,%s)->(%s,%s)",
                     start_norm[0], start_norm[1], end_norm[0], end_norm[1], fx, fy, tx, ty)
        self._guard_screen()
        self._d.swipe(fx, fy, tx, ty, duration=0.4)

    def resolve_app(self, name: str) -> str | None:
        return self._launcher.resolve(name)

    def open_resolved_app(self, package: str) -> str | None:
        return self._launcher.open_resolved(package)

    def approved_launch_foreground(self) -> str | None:
        return self.current_app()

    def open_app(self, name_or_package: str) -> None:
        """通过 AppLauncher 走四级 fallback;L4 时 raise OpenAppNeedsVisual。"""
        self._guard_screen()
        self._launcher.open(name_or_package)

    def go_home(self) -> None:
        self._guard_screen()
        self._d.press("home")

    def back(self) -> None:
        self._guard_screen()
        self._d.press("back")

    def current_app(self) -> str | None:
        """当前前台 app 的 package(用于 Runner 判断启动是否成功 / 视觉兜底是否捕获新 app)。"""
        try:
            info = self._d.app_current()
            return info.get("package")
        except Exception:
            return None

    def app_label(self, package: str) -> str | None:
        """包名 -> 显示名;PC 端依赖 applist.json,缺失时返回 None。"""
        return self._launcher.label_for(package)

    def learn_app_from_visual(self, request: str, package: str) -> None:
        """转给 AppLauncher 写入 learned cache。"""
        self._launcher.learn_from_visual(request, package)

    def ui_elements(self, limit: int = 120) -> list[dict]:
        """结构化控件列表（供 harness 做落点校准与界面签名）。

        与 ``ui_context`` 的区别：这里返回原始字段，渲染与截断交给调用方，
        这样同一帧数据可以被 prompt、trace 和点击校准复用，不必重复 dump。
        """
        try:
            xml_text = self._d.dump_hierarchy(compressed=True)
        except Exception as exc:
            logger.warning("dump_hierarchy failed: %s", exc)
            return []
        rotation = _rotation_from_xml(xml_text)
        if rotation is not None:
            self._note_rotation(rotation)
        width, height = self.screen_size()
        nodes = nodes_from_xml(xml_text, screen=(width, height), limit=limit)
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
                "package": node.package,
                "hint": node.hint,
                "checked": node.checked,
                "selected": node.selected,
                "enabled": node.enabled,
            }
            for node in nodes
        ]

    def ui_context(self, limit: int = 90, max_chars: int = 6000) -> str:
        """Compact accessibility tree for model grounding (PC uiautomator2 path)."""
        # 先 dump:ui_elements 会从层级 XML 顺带更新 rotation,再读尺寸才是最新的。
        elements = self.ui_elements(limit=max(limit, 1))
        width, height = self.screen_size()
        nodes = nodes_from_elements(elements, screen=(width, height), limit=limit)
        return render_nodes(nodes, (width, height), limit=limit, max_chars=max_chars)

    # ------------------------- 内部 helpers -------------------------

    def _start_app(self, package: str) -> None:
        self._guard_screen()
        self._d.app_start(package)

    def _safe_app_list(self) -> list[str]:
        try:
            return list(self._d.app_list())
        except Exception as exc:
            logger.warning("app_list failed: %s", exc)
            return []


def _clean(value: str | None, limit: int = 80) -> str:
    text = " ".join((value or "").split()).replace('"', "'")
    return text[:limit]


def _rotation_from_xml(xml_text: str) -> int | None:
    """uiautomator2 的层级根节点带 rotation,解析它可免一次 dumpsys 调用。"""
    match = re.search(r'<hierarchy[^>]*\brotation="(\d+)"', (xml_text or "")[:512])
    return int(match.group(1)) % 4 if match else None
