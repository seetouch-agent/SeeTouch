"""屏幕几何:旋转/折叠/分屏后坐标换算必须跟着当前屏幕走。

覆盖:
- 截图尺寸变化后 controller 立即采用新尺寸;
- 尺寸不变但旋转 180° 时靠 rotation 发现;
- 推理期间几何变化 -> 不点击,重新观察;
- 节点 bounds 归一化使用缩放前的原始尺寸。
"""

from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image

from seetouch.core.action import ACTION_CLICK, ACTION_COMPLETE, Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.android.controller import AndroidController
from seetouch.device.android_native.controller import NativeAndroidController


# ------------------------------ PC (uiautomator2) ------------------------------


def _pc_controller(screenshot_size=(1080, 2340), rotation=0, xml_rotation=0):
    controller = AndroidController.__new__(AndroidController)
    controller._d = MagicMock()
    controller._screen_geometry = None
    controller._d.screenshot.return_value = Image.new("RGB", screenshot_size)
    controller._d.dump_hierarchy.return_value = (
        f'<hierarchy rotation="{xml_rotation}"><node text="ordinary"/></hierarchy>'
    )
    controller._d._dev.rotation.return_value = rotation
    return controller


def test_pc_screenshot_updates_geometry_after_rotation():
    controller = _pc_controller(screenshot_size=(2340, 1080), rotation=1)

    controller.screenshot()

    assert controller.screen_geometry() == (2340, 1080, 1)
    controller.click(500, 500)
    controller._d.click.assert_called_once_with(1170, 540)


def test_pc_refresh_detects_rotation_180_with_same_size():
    controller = _pc_controller()
    controller._screen_geometry = (1080, 2340, 0)
    controller._d.window_size.return_value = (1080, 2340)
    controller._d._dev.rotation.return_value = 2

    assert controller.refresh_screen_geometry() == (1080, 2340, 2)
    # 归一化坐标换算不变,但 Runner 会因 rotation 不同而重新观察。
    controller.click(500, 500)
    controller._d.click.assert_called_once_with(540, 1170)


def test_pc_xml_rotation_swaps_cached_dimensions():
    controller = _pc_controller()
    controller._screen_geometry = (1080, 2340, 0)
    controller._d.dump_hierarchy.return_value = (
        '<hierarchy rotation="1"><node text="ordinary"/></hierarchy>'
    )

    controller.ui_elements()

    assert controller.screen_geometry() == (2340, 1080, 1)


def test_pc_ui_context_normalizes_with_fresh_rotation():
    controller = _pc_controller()
    controller._screen_geometry = (1080, 2340, 0)
    controller._d.dump_hierarchy.return_value = (
        '<hierarchy rotation="1">'
        '<node text="OK" class="android.widget.Button" clickable="true" '
        'bounds="[0,0][1000,500]" package="com.example"/></hierarchy>'
    )

    text = controller.ui_context()

    # 横向 2340x1080 下,像素中心 (500,250) -> 归一化 (214,231)
    assert "center=[214,231]" in text


# ------------------------------ on-device (Bridge) ------------------------------


def _png(size) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size).save(buffer, format="PNG")
    return buffer.getvalue()


def _native_controller(size=(1080, 2340), rotation=0):
    controller = NativeAndroidController.__new__(NativeAndroidController)
    controller._screen_geometry = None
    controller._b = SimpleNamespace(
        screenshotPng=lambda: _png(size),
        screenRotation=lambda: rotation,
        screenWidth=lambda: size[0],
        screenHeight=lambda: size[1],
        screenSafety=lambda: ["clear", ""],
        uiNodes=lambda: [],
    )
    return controller


def test_native_screenshot_updates_geometry_after_rotation():
    controller = _native_controller(size=(2340, 1080), rotation=1)

    controller.screenshot()

    assert controller.screen_geometry() == (2340, 1080, 1)


def test_native_refresh_detects_rotation_180_with_same_size():
    controller = _native_controller(size=(1080, 2340), rotation=2)
    controller._screen_geometry = (1080, 2340, 0)

    assert controller.refresh_screen_geometry() == (1080, 2340, 2)


def test_native_geometry_uses_real_display_not_app_window():
    controller = _native_controller(size=(1440, 3200), rotation=0)

    controller.screenshot()

    assert controller.screen_size() == (1440, 3200)


# ------------------------------ Runner 派发前校验 ------------------------------


def _runner_with_device(tmp_path, refresh_geometry):
    device = MagicMock()
    device.screenshot.return_value = Image.new("RGB", (1080, 2400))
    device.screen_size.return_value = (1080, 2400)
    device.screen_geometry.return_value = (1080, 2400, 0)
    device.ui_context.return_value = ""
    device.ui_elements.return_value = []
    device.refresh_screen_geometry.return_value = refresh_geometry

    class Reasoner:
        def __init__(self):
            self.outputs = [
                ActionOutput(action=Action(type=ACTION_CLICK, parameters={"point": [500, 500]})),
                ActionOutput(action=Action(type=ACTION_COMPLETE, parameters={})),
            ]

        def predict(self, instruction, screenshot, history):
            return self.outputs.pop(0)

    return Runner(device, Reasoner(), runs_dir=tmp_path), device


def test_runner_reobserves_when_rotation_changes_during_reasoning(tmp_path):
    runner, device = _runner_with_device(tmp_path, refresh_geometry=(1080, 2400, 2))

    result = runner.run(Task("点击目标", task_id="rotation-180"))

    assert result.completed is True
    # 第一次动作因几何变化被拦下,第二次拿到新截图后才继续。
    device.click.assert_not_called()


def test_runner_clicks_when_geometry_is_stable(tmp_path):
    runner, device = _runner_with_device(tmp_path, refresh_geometry=(1080, 2400, 0))

    result = runner.run(Task("点击目标", task_id="stable"))

    assert result.completed is True
    device.click.assert_called_once_with(500, 500)


def test_runner_refuses_click_when_geometry_keeps_changing(tmp_path):
    device = MagicMock()
    device.screenshot.return_value = Image.new("RGB", (1080, 2400))
    device.screen_size.return_value = (1080, 2400)
    device.screen_geometry.return_value = (1080, 2400, 0)
    device.ui_context.return_value = ""
    device.ui_elements.return_value = []
    device.refresh_screen_geometry.return_value = (1080, 2400, 2)

    class Reasoner:
        def predict(self, instruction, screenshot, history):
            return ActionOutput(action=Action(type=ACTION_CLICK, parameters={"point": [500, 500]}))

    runner = Runner(device, Reasoner(), runs_dir=tmp_path)
    result = runner.run(Task("点击目标", task_id="unstable", max_steps=8))

    assert result.completed is False
    device.click.assert_not_called()


# ------------------------------ 原始尺寸兜底 ------------------------------


def test_observation_falls_back_to_raw_size_not_downscaled(tmp_path):
    device = MagicMock()
    device.screen_size.side_effect = RuntimeError("unavailable")
    device.screen_geometry.side_effect = RuntimeError("unavailable")
    runner = Runner(device, MagicMock(), runs_dir=tmp_path)

    observation = runner._build_observation(
        Image.new("RGB", (720, 1600)), raw_size=(1080, 2400),
    )

    assert observation.screen_size == (1080, 2400)
