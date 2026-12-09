"""动作执行结果:结构化状态 + 效果校验 + 反馈给模型。"""

import json
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import (
    ACTION_BACK,
    ACTION_CLICK,
    ACTION_COMPLETE,
    ACTION_LONG_PRESS,
    ACTION_SCROLL,
    ACTION_TYPE,
    Action,
    ActionOutput,
)
from seetouch.core.exceptions import DeviceError
from seetouch.core.execution import (
    EFFECT_CHANGED,
    EFFECT_UNCHANGED,
    EFFECT_UNKNOWN,
    EFFECT_VERIFIED,
    STATUS_FAILED,
    ActionResult,
    evaluate_effect,
    open_result,
)
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.android_native.controller import NativeAndroidController
from seetouch.safety.screen import ScreenCheckRequired


class FakeDevice:
    """最小设备桩:界面/前台应用可脚本化变化。"""

    def __init__(self, *, ctx="A", app="com.example", click_changes=True,
                 focused="", focus_on_type=True, click_error=None):
        self.ctx = ctx
        self.app = app
        self.click_changes = click_changes
        self.focused = focused
        self.focus_on_type = focus_on_type
        self.click_error = click_error
        self.ui_calls = 0
        self.clicks = []

    def screenshot(self):
        return Image.new("RGB", (100, 200))

    def screen_size(self):
        return (1000, 2000)

    def ui_context(self):
        self.ui_calls += 1
        return self.ctx

    def current_app(self):
        return self.app

    def click(self, x, y):
        self.clicks.append((x, y))
        if self.click_error:
            raise self.click_error
        if self.click_changes:
            self.ctx = "B"

    def long_press(self, x, y):
        if self.click_changes:
            self.ctx = "B"

    def type_text(self, text):
        if self.focus_on_type:
            self.focused = text

    def focused_text(self):
        return self.focused

    def scroll(self, start, end):
        if self.click_changes:
            self.ctx = "B"

    def back(self):
        if self.click_changes:
            self.ctx = "B"


def _reasoner(actions):
    class Scripted:
        def __init__(self):
            self.histories = []

        def predict(self, instruction, screenshot, history):
            self.histories.append(list(history))
            return ActionOutput(action=actions.pop(0))

    return Scripted()


def _trace(tmp_path, task_id):
    path = tmp_path / task_id / "trace.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_evaluate_effect_click_uses_ui_context_change():
    action = Action(type=ACTION_CLICK, parameters={"point": [500, 500]})
    effect, _ = evaluate_effect(
        action, before_ctx="A", after_ctx="B", before_fg="com.a", after_fg="com.a"
    )
    assert effect == EFFECT_CHANGED


def test_evaluate_effect_falls_back_to_foreground_app():
    action = Action(type=ACTION_BACK, parameters={})
    effect, _ = evaluate_effect(
        action, before_ctx="", after_ctx="", before_fg="com.a", after_fg="com.b"
    )
    assert effect == EFFECT_CHANGED


def test_evaluate_effect_without_any_signal_is_unknown():
    action = Action(type=ACTION_SCROLL, parameters={"start": [500, 800], "end": [500, 200]})
    effect, detail = evaluate_effect(
        action, before_ctx="", after_ctx="", before_fg=None, after_fg=None
    )
    assert effect == EFFECT_UNKNOWN
    assert detail


def test_evaluate_effect_type_verified_and_mismatch():
    action = Action(type=ACTION_TYPE, parameters={"text": "hello"})
    verified, _ = evaluate_effect(
        action, before_ctx="", after_ctx="", before_fg=None, after_fg=None,
        readback="hello world",
    )
    mismatch, detail = evaluate_effect(
        action, before_ctx="", after_ctx="", before_fg=None, after_fg=None,
        readback="other",
    )
    masked, _ = evaluate_effect(
        action, before_ctx="", after_ctx="", before_fg=None, after_fg=None,
        readback="••••••",
    )
    assert verified == EFFECT_VERIFIED
    assert mismatch == EFFECT_UNCHANGED and detail
    assert masked == EFFECT_UNKNOWN


def test_action_result_serializes():
    result = ActionResult(
        action_type="CLICK", status="ok", dispatched=True, effect="changed",
        latency_ms=12, foreground_after="com.b",
    )
    data = result.to_dict()
    assert data["effect"] == "changed"
    assert data["latency_ms"] == 12
    assert result.ok is True


def test_open_result_is_verified():
    result = open_result(Action(type="OPEN", parameters={"name": "设置"}), 30)
    assert result.status == "ok"
    assert result.effect == EFFECT_VERIFIED


@pytest.mark.parametrize("status,expected_status,expected_dispatch,phrase", [
    ("completed", "ok", True, ""),
    ("already_equal", "skipped", False, ""),
    ("note_body_unsupported", "failed", False, "用户指定正文时"),
    ("note_title_not_empty", "failed", False, "保留已有内容"),
    ("note_focus_changed", "failed", False, "重新查看界面"),
    ("no_focused_input", "failed", False, "点击目标输入框"),
])
def test_notally_type_dispatch_receipt(tmp_path, status, expected_status, expected_dispatch, phrase):
    original = "第1条：NVIDIA ‘英伟达’？！"
    native = NativeAndroidController.__new__(NativeAndroidController)
    native._b = bridge = Mock()
    bridge.screenSafety.return_value = ["clear", ""]
    bridge.textDispatchStatus.return_value = status
    device = FakeDevice(app="com.omgodse.notally", focused=original if not phrase else "")
    device.type_text = native.type_text
    model = _reasoner([Action(ACTION_TYPE, {"text": original}), Action(ACTION_COMPLETE, {})])
    task = Task("新建笔记，只在标题栏记录视频标题，不写正文", task_id=status)
    Runner(device, model, runs_dir=tmp_path, action_settle_seconds=0).run(task)
    record = _trace(tmp_path, status)[0]
    result = record["execution"]
    assert result["status"] == expected_status and result["dispatched"] is expected_dispatch
    bridge.textDispatchStatus.assert_called_once_with(original)
    bridge.typeText.assert_not_called()
    assert "dispatch_result_unknown" not in record["notes"]
    if phrase:
        assert result["error_code"] == status and phrase in result["detail"]
        assert "尚未写入" in result["detail"] and result["effect"] != EFFECT_VERIFIED
        assert model.histories[1][-1].execution_result["error_code"] == status
        assert result["detail"] in model.histories[1][-1].notes
    else:
        assert result["effect"] == EFFECT_VERIFIED


def test_notally_uncertain_write_is_distinct_from_preflight_refusal():
    native = NativeAndroidController.__new__(NativeAndroidController)
    native._b = bridge = Mock()
    bridge.screenSafety.return_value = ["clear", ""]
    bridge.textDispatchStatus.return_value = "note_write_unverified"
    with pytest.raises(DeviceError) as error:
        native.type_text("待核实")
    assert error.value.code == "text_write_unverified" and error.value.context["dispatched"] is True
    bridge.textDispatchStatus.assert_called_once_with("待核实")
    bridge.typeText.assert_not_called()


def test_notally_can_replan_the_same_text_into_the_empty_title(tmp_path):
    original = "英伟达：新一代显卡？！"
    native = NativeAndroidController.__new__(NativeAndroidController)
    native._b = bridge = Mock()
    bridge.screenSafety.return_value = ["clear", ""]
    device = FakeDevice(app="com.omgodse.notally")
    written = []

    def text_status(text):
        if not device.clicks:
            return "note_body_unsupported"
        if device.focused == text:
            return "already_equal"
        written.append(text)
        device.focused = text
        return "completed"

    bridge.textDispatchStatus.side_effect = text_status
    device.type_text = native.type_text
    write_title = Action(ACTION_TYPE, {"text": original})
    model = _reasoner([write_title, Action(ACTION_CLICK, {"point": [400, 100]}),
                       write_title, write_title, Action(ACTION_COMPLETE, {})])
    task = Task("只把这段原文存入新笔记的标题栏，不写正文", task_id="same-note-title")
    run = Runner(device, model, runs_dir=tmp_path, action_settle_seconds=0).run(task)
    results = [row["execution"] for row in _trace(tmp_path, task.task_id) if row["action_type"] == ACTION_TYPE]
    assert run.completed and written == [original] and len(device.clicks) == 1
    assert [r["dispatched"] for r in results] == [False, True, False]
    assert results[0]["error_code"] == "note_body_unsupported"
    assert [r["effect"] for r in results[1:]] == [EFFECT_VERIFIED, EFFECT_VERIFIED]
    assert results[-1]["status"] == "skipped"


@pytest.mark.parametrize("screen", ["sensitive", "unknown"])
def test_notally_field_hint_cannot_override_screen_protection(screen):
    native = NativeAndroidController.__new__(NativeAndroidController)
    native._b = bridge = Mock()
    bridge.screenSafety.return_value = [screen, ""]
    bridge.textDispatchStatus.return_value = "note_body_unsupported"
    with pytest.raises(ScreenCheckRequired):
        native.type_text("测试")
    bridge.typeText.assert_not_called()


def test_unchanged_click_feeds_back_and_trace(tmp_path):
    device = FakeDevice(click_changes=False)
    reasoner = _reasoner([
        Action(type=ACTION_CLICK, parameters={"point": [500, 500]}),
        Action(type=ACTION_COMPLETE, parameters={}),
    ])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    result = runner.run(Task("打开设置", task_id="unchanged-click"))

    assert result.completed is True
    # 第 2 步时模型能从历史里看到“无变化”的反馈
    notes = reasoner.histories[1][-1].notes
    assert any("点击 [500, 500] 后界面无变化" in note for note in notes)
    execution = _trace(tmp_path, "unchanged-click")[0]["execution"]
    assert execution["status"] == "ok"
    assert execution["dispatched"] is True
    assert execution["effect"] == EFFECT_UNCHANGED


def test_changed_click_has_no_unchanged_note(tmp_path):
    device = FakeDevice(click_changes=True)
    reasoner = _reasoner([
        Action(type=ACTION_CLICK, parameters={"point": [500, 500]}),
        Action(type=ACTION_COMPLETE, parameters={}),
    ])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("打开设置", task_id="changed-click"))

    execution = _trace(tmp_path, "changed-click")[0]["execution"]
    assert execution["effect"] == EFFECT_CHANGED
    assert execution["foreground_before"] == "com.example"
    assert execution["foreground_after"] == "com.example"
    assert not any("界面无变化" in note for note in reasoner.histories[1][-1].notes)


def test_no_effect_long_press_on_focused_field_guides_replacement(tmp_path):
    device = FakeDevice(click_changes=False)
    device.ui_elements = lambda: [dict(bounds=(0, 0, 1000, 2000), editable=True, focused=True, text="旧词")]
    reasoner = _reasoner([
        Action(ACTION_LONG_PRESS, {"point": [500, 500]}),
        Action(ACTION_TYPE, {"text": "英伟达"}),
        Action(ACTION_COMPLETE, {}),
    ])
    result = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0).run(
        Task("搜索英伟达", task_id="replace-search"))
    assert result.completed and device.focused == "英伟达"
    assert any("直接 TYPE" in note for note in reasoner.histories[1][-1].notes)


def test_type_readback_verifies_input(tmp_path):
    device = FakeDevice(focused="hello world")
    reasoner = _reasoner([
        Action(type=ACTION_TYPE, parameters={"text": "hello"}),
        Action(type=ACTION_COMPLETE, parameters={}),
    ])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("在搜索框输入 hello", task_id="type-ok"))

    execution = _trace(tmp_path, "type-ok")[0]["execution"]
    assert execution["effect"] == EFFECT_VERIFIED


def test_type_without_focus_reports_unchanged(tmp_path):
    device = FakeDevice(focused="", focus_on_type=False)
    reasoner = _reasoner([
        Action(type=ACTION_TYPE, parameters={"text": "hello"}),
        Action(type=ACTION_COMPLETE, parameters={}),
    ])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("在搜索框输入 hello", task_id="type-miss"))

    execution = _trace(tmp_path, "type-miss")[0]["execution"]
    assert execution["effect"] == EFFECT_UNCHANGED
    assert any("未在焦点输入框读到目标文本" in note
               for note in reasoner.histories[1][-1].notes)


@pytest.mark.parametrize("context,expected_dispatched", [
    ({}, True),
    ({"dispatched": False}, False),
], ids=["dispatch_unknown", "explicit_rejection"])
def test_device_error_is_recorded_as_failed(tmp_path, context, expected_dispatched):
    # Error prose is not proof of non-dispatch. Only the adapter's structured
    # rejection can establish that the gesture never reached the device.
    device = FakeDevice(click_error=DeviceError("gesture rejected", context=context))
    reasoner = _reasoner([
        Action(type=ACTION_CLICK, parameters={"point": [500, 500]}),
        Action(type=ACTION_COMPLETE, parameters={}),
    ])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("打开设置", task_id="device-error"))

    record = _trace(tmp_path, "device-error")[0]
    execution = record["execution"]
    assert record["action_type"] == ACTION_CLICK and record["execution_success"] is False
    assert execution["status"] == STATUS_FAILED
    assert execution["dispatched"] is expected_dispatched
    assert execution["error_code"] == "device_error"
    assert "gesture rejected" in execution["detail"]
    assert any("device_error" in note for note in reasoner.histories[1][-1].notes)
    assert ("dispatch_result_unknown" in record["notes"]) is expected_dispatched
    assert reasoner.histories[1][-1].execution_result["dispatched"] is expected_dispatched
    assert device.clicks == [(500, 500)]


def test_validation_can_be_disabled(tmp_path):
    device = FakeDevice(click_changes=True)
    reasoner = _reasoner([
        Action(type=ACTION_CLICK, parameters={"point": [500, 500]}),
        Action(type=ACTION_COMPLETE, parameters={}),
    ])
    runner = Runner(
        device, reasoner, runs_dir=tmp_path, action_settle_seconds=0,
        validate_effects=False,
    )

    runner.run(Task("打开设置", task_id="no-validation"))

    # 只有每步开始时的观察,没有执行前后的额外采样
    assert device.ui_calls == 2
    execution = _trace(tmp_path, "no-validation")[0]["execution"]
    assert execution["effect"] == "not_checked"


@pytest.mark.parametrize("action_type", [ACTION_LONG_PRESS, ACTION_SCROLL, ACTION_BACK])
def test_other_effect_checked_actions_report_unchanged(tmp_path, action_type):
    device = FakeDevice(click_changes=False)
    params = {"point": [500, 500]} if action_type == ACTION_LONG_PRESS else {}
    if action_type == ACTION_SCROLL:
        params = {"start_point": [500, 800], "end_point": [500, 200]}
    reasoner = _reasoner([
        Action(type=action_type, parameters=params),
        Action(type=ACTION_COMPLETE, parameters={}),
    ])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("测试动作", task_id=f"unchanged-{action_type.lower()}"))

    execution = _trace(tmp_path, f"unchanged-{action_type.lower()}")[0]["execution"]
    assert execution["effect"] == EFFECT_UNCHANGED
