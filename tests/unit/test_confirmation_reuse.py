"""敏感操作批准后若被人工接管打断，重观察时不应再次询问。"""
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
from seetouch.core.event_bus import EventBus, STEP_EXECUTING
from seetouch.core.recovery import DeviceFailure, RecoveryPolicy
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.guard import Guard
from seetouch.safety.screen import ScreenSafety


def _device():
    device = Mock()
    device.screenshot.return_value = Image.new("RGB", (100, 200), "white")
    device.screen_size.return_value = (100, 200)
    device.screen_geometry.return_value = (100, 200, 0)
    device.refresh_screen_geometry.return_value = (100, 200, 0)
    device.current_app.return_value = "com.test"
    device.ui_context.return_value = ""
    device.ui_elements.return_value = []
    device.screen_safety.return_value = ScreenSafety("clear")
    return device


def test_approval_survives_takeover_interruption(tmp_path):
    device = _device()
    asked = []
    state = {"take_over_pending": False}

    def request(data):
        asked.append(data)
        # 批准后立刻把屏幕切到敏感态，让随后的安全检查要求人工接管。
        state["take_over_pending"] = True
        return {"approved": True}

    # inspect_screen 用 getattr_static 探测 screen_safety，Mock 上探不到；
    # 走 takeover_reason 分支来触发接管。
    def takeover_reason():
        return "需要人工确认" if state["take_over_pending"] else None

    device.takeover_reason.side_effect = takeover_reason
    takeovers = []

    def interact(data):
        takeovers.append(data)
        state["take_over_pending"] = False  # 用户点“我已完成”
        return {"status": "resumed"}

    sensitive = ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="确认删除", risk="high")
    reasoner = Mock()
    reasoner.predict.side_effect = [sensitive, sensitive, ActionOutput(Action("COMPLETE"))]
    runner = Runner(device, reasoner, guard=Guard(request_fn=request), interaction=interact,
                    control=ExecutionControl(), runs_dir=tmp_path, action_settle_seconds=0)

    result = runner.run(Task("删除一条记录"))

    assert result.completed is True
    assert len(asked) == 1, "同一动作批准后不应再次询问"
    assert len(takeovers) >= 1
    assert device.click.call_count == 1


@pytest.mark.parametrize("observation", ["structured_text", "pixels_only"])
def test_approval_does_not_follow_same_coordinates_after_takeover(tmp_path, observation):
    device = _device()
    if observation == "structured_text":
        device.ui_context.return_value = "删除记录 A"
    reasoner = Mock()
    click = ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="确认删除", risk="high")
    reasoner.predict.side_effect = [click, click]

    def approve_first(_):
        if request.call_count != 1:
            return {"approved": False}
        device.takeover_reason.return_value = "需要人工确认"
        return {"approved": True}

    def takeover(_):
        device.takeover_reason.return_value = None
        if observation == "structured_text":
            device.ui_context.return_value = "删除记录 B"
        else:
            device.screenshot.return_value = Image.new("RGB", (100, 200), "black")
        return {"status": "resumed"}

    request = Mock(side_effect=approve_first)
    runner = Runner(device, reasoner, guard=Guard(request_fn=request), interaction=takeover,
                    control=ExecutionControl(), runs_dir=tmp_path, action_settle_seconds=0)

    assert runner.run(Task("删除一条记录")).aborted_reason == "user_denied"
    assert request.call_count == 2
    device.click.assert_not_called()


def test_approval_does_not_follow_same_ui_into_a_different_app(tmp_path):
    device = _device()
    reasoner = Mock()
    reasoner.predict.side_effect = [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="确认删除", risk="high"),
        ActionOutput(Action("COMPLETE")),
    ]
    confirm = Mock(return_value={"approved": True})
    bus = EventBus()
    bus.subscribe(STEP_EXECUTING, lambda **_: setattr(device.current_app, "return_value", "com.other"))
    runner = Runner(device, reasoner, guard=Guard(request_fn=confirm), event_bus=bus,
                    runs_dir=tmp_path, action_settle_seconds=0)

    assert runner.run(Task("删除一条记录")).completed
    confirm.assert_called_once()
    device.click.assert_not_called()
    assert "approval_foreground_changed" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


def test_device_recovery_clears_unused_approval_even_on_unchanged_screen(tmp_path):
    device = _device()
    reasoner = Mock()
    click = ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="确认删除", risk="high")
    reasoner.predict.side_effect = [click, click]
    interrupted = False

    def confirm(_):
        nonlocal interrupted
        if request.call_count == 1:
            interrupted = True
            return {"approved": True}
        return {"approved": False}

    def read_failure():
        nonlocal interrupted
        if interrupted:
            interrupted = False
            return DeviceFailure("device_disconnected", "设备连接已断开")
        return None

    request = Mock(side_effect=confirm)
    runner = Runner(device, reasoner, guard=Guard(request_fn=request), control=ExecutionControl(),
                    recovery_policy=RecoveryPolicy(retry_delay_seconds=0),
                    runs_dir=tmp_path, action_settle_seconds=0)
    runner._device_recovery_failure = read_failure

    assert runner.run(Task("删除一条记录")).aborted_reason == "user_denied"
    assert request.call_count == 2
    device.click.assert_not_called()


@pytest.mark.parametrize(("action_type", "first_summary", "next_summary", "change", "expected_asks"), [
    ("OPEN", "打开哔哩哔哩", "现在打开哔哩哔哩", "", 1),
    ("CLICK", "确认删除", "确认删除此项", "", 1),
    ("CLICK", "确认删除", "现在点按确认删除按钮。", "", 1),
    ("CLICK", "归档", "现在点按归档按钮。", "node", 1),
    ("CLICK", "确认删除", "确认删除此项", "risk_up", 2),
    ("OPEN", "打开哔哩哔哩", "现在打开哔哩哔哩", "risk_up", 2),
    ("CLICK", "向多个联系人转发", "转发给已选联系人", "bulk_risk_up", 2),
    ("CLICK", "确认删除", "确认发送", "", 2),
    ("CLICK", "确认删除 A", "确认删除 B", "", 2),
    ("CLICK", "确认删除", "确认删除所有记录", "", 2),
    ("CLICK", "确认删除", "确认删除后发送", "", 2),
    ("CLICK", "确认支付20元", "确认支付30元", "", 2),
    ("CLICK", "确认删除", "确认删除此项", "point", 2),
    ("CLICK", "向多个联系人转发", "转发给已选联系人", "bulk_same", 1),
    ("CLICK", "向多个联系人转发", "转发给已选联系人", "bulk_changed", 2),
    ("OPEN", "打开哔哩哔哩", "现在打开哔哩哔哩", "source", 2),
    ("OPEN", "打开哔哩哔哩", "现在打开哔哩哔哩", "target", 2),
    ("OPEN", "打开哔哩哔哩", "现在打开哔哩哔哩", "pixels", 2),
])
def test_pending_approval_after_takeover(
    tmp_path, action_type, first_summary, next_summary, change, expected_asks,
):
    device = _device()
    device.current_app.return_value = "com.hihonor.hiboard"
    device.resolve_app.return_value = "tv.danmaku.bili"
    if change.startswith("bulk_"):
        device.ui_context.return_value = "已选择 3 个联系人 发送(3) A B C"
    elif change == "node":
        device.ui_context.return_value = '- text="归档" desc="" center=[500,500] flags=click'
    needs_takeover = False
    confirmations = []
    takeovers = []

    def confirm(data):
        nonlocal needs_takeover
        confirmations.append(data)
        needs_takeover = len(confirmations) == 1
        return {"approved": needs_takeover}

    device.takeover_reason.side_effect = lambda: "需要人工处理" if needs_takeover else None

    def resume(data):
        nonlocal needs_takeover
        takeovers.append(data)
        needs_takeover = False
        if change == "source":
            device.current_app.return_value = "org.other"
        elif change == "target":
            device.resolve_app.return_value = "org.other"
        elif change == "pixels":
            device.screenshot.return_value = Image.new("RGB", (100, 200), "black")
        elif change == "bulk_changed":
            device.ui_context.return_value = "已选择 3 个联系人 发送(3) A B D"
        return {"status": "resumed"}

    params = {"app_name": "哔哩哔哩"} if action_type == "OPEN" else {"point": [500, 500]}
    next_params = {"point": [200, 200]} if change == "point" else params
    risk = {"risk": "high", "risk_reason": "可能改变此记录的状态"} if change == "node" else {}
    next_risk = {"risk": "high", "risk_reason": "模型提高风险评级"} if change.endswith("risk_up") else risk
    model = Mock()
    model.predict.side_effect = [
        ActionOutput(Action(action_type, params), action_summary=first_summary, **risk),
        ActionOutput(Action(action_type, next_params), action_summary=next_summary, **next_risk),
        ActionOutput(Action("COMPLETE")),
    ]
    runner = Runner(device, model, guard=Guard(request_fn=confirm), interaction=resume,
                    control=ExecutionControl(), runs_dir=tmp_path, action_settle_seconds=0)
    result = runner.run(Task(first_summary))

    assert len(takeovers) == 1
    assert len(confirmations) == expected_asks
    dispatch = device.open_resolved_app if action_type == "OPEN" else device.click
    if expected_asks == 1:
        assert result.completed
        dispatch.assert_called_once()
    else:
        assert result.aborted_reason == "user_denied"
        dispatch.assert_not_called()
