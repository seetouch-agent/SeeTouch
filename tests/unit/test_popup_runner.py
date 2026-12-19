"""Runner 弹窗处理:自动关闭、限次、任务保护、开关与失败记录。"""

import json

from PIL import Image

from seetouch.core.action import (
    ACTION_COMPLETE,
    ACTION_WAIT,
    Action,
    ActionOutput,
)
from seetouch.core.exceptions import DeviceError
from seetouch.core.runner import Runner
from seetouch.core.task import Task


def node(text="", desc="", klass="android.widget.Button",
         center=(500, 800), flags="click") -> str:
    x, y = center
    return (
        f'- text="{text}" desc="{desc}" id="" class="{klass}" '
        f"center=[{x},{y}] bounds=[{x - 50},{y - 20},{x + 50},{y + 20}] flags={flags}"
    )


UPDATE_CTX = "\n".join([
    node("发现新版本 12.0.1", klass="TextView", flags="-"),
    node("立即更新", center=(300, 900)),
    node("以后再说", center=(700, 900)),
])

PERMISSION_CTX = "\n".join([
    node("允许「Chrome」访问相机？", klass="TextView", flags="-"),
    node("允许", center=(300, 900)),
    node("拒绝", center=(700, 900)),
])

NORMAL_CTX = "\n".join([
    node("搜索设置", center=(500, 200)),
    node("蓝牙", klass="TextView", flags="-"),
])


class PopupDevice:
    def __init__(self, popup_ctx, normal_ctx, *, dismiss_works=True,
                 click_error=None, app="com.example.app"):
        self.popup_ctx = popup_ctx
        self.normal_ctx = normal_ctx
        self.dismiss_works = dismiss_works
        self.click_error = click_error
        self.app = app
        self.show_popup = True
        self.clicks = []
        self.events = []

    def screenshot(self):
        self.events.append("screenshot")
        return Image.new("RGB", (100, 200))

    def screen_size(self):
        return (1000, 2000)

    def ui_context(self):
        self.events.append("ui_context")
        return self.popup_ctx if self.show_popup else self.normal_ctx

    def current_app(self):
        return self.app

    def click(self, x, y):
        self.events.append("click")
        self.clicks.append((x, y))
        if self.click_error:
            raise self.click_error
        if self.dismiss_works:
            self.show_popup = False

    def long_press(self, x, y):
        pass

    def type_text(self, text):
        pass

    def scroll(self, start, end):
        pass

    def back(self):
        pass


class CaptureReasoner:
    def __init__(self, actions):
        self.actions = list(actions)
        self.instructions = []

    def predict(self, instruction, screenshot, history):
        self.instructions.append(instruction)
        return ActionOutput(action=self.actions.pop(0))


def complete() -> Action:
    return Action(type=ACTION_COMPLETE, parameters={})


def wait(seconds: float = 0.5) -> Action:
    return Action(type=ACTION_WAIT, parameters={"seconds": seconds})


def trace(tmp_path, task_id):
    path = tmp_path / task_id / "trace.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_safe_popup_is_dismissed_before_screenshot_and_prompt(tmp_path):
    device = PopupDevice(UPDATE_CTX, NORMAL_CTX)
    reasoner = CaptureReasoner([complete()])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    result = runner.run(Task("打开蓝牙", task_id="popup-auto"))

    assert result.completed is True
    assert device.clicks == [(700, 900)]
    # 先关弹窗,再截图给模型
    assert device.events.index("click") < device.events.index("screenshot")
    assert "系统检测到疑似" not in reasoner.instructions[0]

    popup_events = [
        event for event in trace(tmp_path, "popup-auto")[0]["interactions"]
        if event.get("type") == "popup"
    ]
    assert popup_events[0]["action"] == "dismiss"
    assert popup_events[0]["target"] == "以后再说"
    assert popup_events[0]["execution"]["status"] == "ok"
    assert popup_events[0]["execution"]["effect"] == "changed"


def test_failed_dismissal_is_bounded_and_then_surfaced(tmp_path):
    device = PopupDevice(UPDATE_CTX, NORMAL_CTX, dismiss_works=False)
    reasoner = CaptureReasoner([wait(), wait(), complete()])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("打开蓝牙", task_id="popup-fail"))

    assert len(device.clicks) == 2  # max_popup_dismissals 默认 2
    assert all((700, 900) == click for click in device.clicks)
    assert "系统检测到疑似应用更新弹窗" in reasoner.instructions[0]
    assert "系统检测到疑似应用更新弹窗" in reasoner.instructions[-1]

    step_one = trace(tmp_path, "popup-fail")[0]
    dismiss_events = [
        event for event in step_one["interactions"]
        if event.get("type") == "popup" and event.get("action") == "dismiss"
    ]
    assert dismiss_events[0]["execution"]["effect"] == "unchanged"


def test_task_about_the_popup_is_not_auto_dismissed(tmp_path):
    device = PopupDevice(UPDATE_CTX, NORMAL_CTX)
    reasoner = CaptureReasoner([complete()])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("给这个应用评分", task_id="popup-task"))

    assert device.clicks == []
    assert "系统检测到疑似应用更新弹窗" in reasoner.instructions[0]


def test_permission_popup_is_surfaced_not_approved(tmp_path):
    device = PopupDevice(
        PERMISSION_CTX, NORMAL_CTX, app="com.google.android.permissioncontroller"
    )
    reasoner = CaptureReasoner([complete()])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("打开蓝牙", task_id="popup-permission"))

    assert device.clicks == []
    assert "权限弹窗" in reasoner.instructions[0]
    assert "不要为了推进任务随意授权" in reasoner.instructions[0]
    assert "center=[300,900]" in reasoner.instructions[0]


def test_popup_handling_can_be_disabled(tmp_path):
    device = PopupDevice(UPDATE_CTX, NORMAL_CTX)
    reasoner = CaptureReasoner([complete()])
    runner = Runner(
        device, reasoner, runs_dir=tmp_path, action_settle_seconds=0,
        handle_popups=False,
    )

    runner.run(Task("打开蓝牙", task_id="popup-off"))

    assert device.clicks == []
    assert "系统检测到疑似" not in reasoner.instructions[0]
    assert not any(
        event.get("type") == "popup"
        for event in trace(tmp_path, "popup-off")[0]["interactions"]
    )


def test_dismiss_click_error_is_recorded_and_does_not_crash(tmp_path):
    device = PopupDevice(
        UPDATE_CTX, NORMAL_CTX, click_error=DeviceError("gesture rejected")
    )
    reasoner = CaptureReasoner([complete()])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    result = runner.run(Task("打开蓝牙", task_id="popup-error"))

    assert result.completed is True
    assert "系统检测到疑似应用更新弹窗" in reasoner.instructions[0]
    dismiss_events = [
        event for event in trace(tmp_path, "popup-error")[0]["interactions"]
        if event.get("type") == "popup"
    ]
    assert dismiss_events[0]["execution"]["status"] == "failed"
    assert dismiss_events[0]["execution"]["error_code"] == "popup_click_failed"
