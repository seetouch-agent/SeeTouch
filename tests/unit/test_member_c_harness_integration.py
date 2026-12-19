"""Cross-module regression for Harness, action results and member C barriers."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
from seetouch.core.event_bus import EventBus, STEP_EXECUTING
from seetouch.core.exceptions import DeviceError
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.android.controller import AndroidController
from seetouch.safety.guard import Guard


def make_runner(tmp_path, outputs, **kwargs):
    device = Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.screen_size.return_value = (1000, 1000)
    device.takeover_reason.return_value = None
    device.ui_elements.return_value = []
    device.ui_context.return_value = ""
    device.current_app.return_value = "com.example"
    device.focused_text.return_value = None
    iterator = iter(outputs)
    model = Mock(predict=Mock(side_effect=lambda *_: next(iterator)))
    runner = Runner(device, model, runs_dir=tmp_path, action_settle_seconds=0, **kwargs)
    return runner, device, model


@pytest.mark.parametrize("approved", [True, False])
def test_confirmation_uses_final_grounded_target_and_preserves_action_results(tmp_path, approved):
    requests = []
    def confirm(request):
        requests.append(request)
        return {"approved": approved}
    runner, device, _ = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [510, 305]}), action_summary="点击继续", risk="high"),
        ActionOutput(Action("COMPLETE"))], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [{"text": "发送", "bounds": [450, 200, 550, 300], "clickable": True}]
    result = runner.run(Task("处理一下"))
    assert requests[0]["parameters"]["point"] == [500, 250]
    assert requests[0]["risk_source"] in {"model", "device_boundary"}
    assert device.click.call_count == int(approved)
    assert result.completed is approved
    if approved:
        device.click.assert_called_once_with(500, 250)
        trace = json.loads(runner.session.trace_path.read_text(encoding="utf-8").splitlines()[0])
        assert trace["execution"]["dispatched"] is True
        assert any("click_grounded" in note for note in trace["notes"])


def test_long_press_sensitive_target_requires_confirmation(tmp_path):
    confirm = Mock(return_value={"approved": True})
    runner, device, _ = make_runner(tmp_path, [ActionOutput(Action("LONG_PRESS", {"point": [500, 250]}), risk="high"),
        ActionOutput(Action("COMPLETE"))], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [{"text": "删除", "bounds": [450, 200, 550, 300], "clickable": True}]
    assert runner.run(Task("处理一下")).completed
    device.long_press.assert_called_once_with(500, 250)
    assert confirm.call_count == 1
    trace = json.loads(runner.session.trace_path.read_text(encoding="utf-8").splitlines()[0])
    assert trace["execution"]["action_type"] == "LONG_PRESS"


def test_neutral_confirmation_dispatches_without_a_card(tmp_path):
    confirm = Mock()
    runner, device, _ = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 700]}), action_summary="点击确认按钮"),
        ActionOutput(Action("COMPLETE")),
    ], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [
        {"text": "筛选结果预览", "bounds": [200, 400, 800, 500]},
        {"text": "确认", "bounds": [450, 650, 550, 750], "clickable": True},
    ]

    assert runner.run(Task("设置筛选条件")).completed
    confirm.assert_not_called()
    device.click.assert_called_once_with(500, 700)


@pytest.mark.parametrize(("summary", "control"), [
    ("点击备注框", {"text": "备注", "editable": True}),
    ("选择小时 07", {"text": "07", "scrollable": True}),
    ("点击右上角确定按钮保存闹钟", {}),
    ("保存闹钟", {"text": "确定"}),
    ("点击京东搜索框", {"text": "", "editable": True}),
    ("点击小红书地点标签", {"text": "地点"}),
], ids=["alarm-note", "alarm-hour", "alarm-save-icon", "alarm-confirm-button", "search-box", "place-tab"])
def test_ordinary_controls_do_not_inherit_unrelated_delete_text(tmp_path, summary, control):
    confirm = Mock()
    runner, device, _ = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 250]}), action_summary=summary,
                     screen_summary="页面上有「响铃后删除此闹钟」开关，右上角用于确认保存", risk="low"),
        ActionOutput(Action("COMPLETE")),
    ], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [
        {"text": "响铃后删除此闹钟", "bounds": [100, 650, 820, 750], "clickable": True},
        {"text": "删除", "bounds": [750, 850, 850, 950], "clickable": True},
        {"clickable": True, "bounds": [450, 200, 550, 300], **control},
    ]

    assert runner.run(Task("操作普通控件")).completed
    confirm.assert_not_called()
    device.click.assert_called_once_with(500, 250)


@pytest.mark.parametrize(("label", "category", "consequence"), [
    ("删除此文件", "delete", "删除"),
    ("确认支付 ￥12.00", "payment", "扣款"),
    ("发送给小明", "send", "发送"),
])
@pytest.mark.parametrize("approved", [True, False])
def test_bound_sensitive_target_requires_confirmation_even_at_low_model_risk(
    tmp_path, label, category, consequence, approved,
):
    def confirm(request):
        device.click.assert_not_called()
        return {"approved": approved}

    request = Mock(side_effect=confirm)
    runner, device, _ = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [510, 305]}), action_summary="点击继续", risk="low"),
        ActionOutput(Action("COMPLETE")),
    ], guard=Guard(request_fn=request))
    device.ui_elements.return_value = [
        {"text": label, "bounds": [450, 200, 550, 300], "clickable": True},
        {"text": "搜索", "bounds": [50, 200, 300, 300], "editable": True},
    ]

    assert runner.run(Task("处理一下")).completed is approved
    request.assert_called_once()
    data = request.call_args.args[0]
    assert data["parameters"]["point"] == [500, 250]
    assert data["description"] == f"点击「{label}」"
    assert data["risk_category"] == category and consequence in data["consequences"]
    if approved:
        device.click.assert_called_once_with(500, 250)
    else:
        device.click.assert_not_called()


def test_confirmation_matches_pixel_dispatched_at_control_boundary(tmp_path):
    confirm = Mock(return_value={"approved": False})
    runner, device, _ = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [499, 500]}), risk="low"),
    ], guard=Guard(request_fn=confirm))
    device.screen_size.return_value = (100, 100)
    device.ui_elements.return_value = [
        {"text": "搜索", "bounds": [30, 40, 50, 60], "clickable": True},
        {"text": "删除", "bounds": [50, 40, 70, 60], "clickable": True},
    ]

    assert runner.run(Task("处理一下")).aborted_reason == "user_denied"
    assert confirm.call_args.args[0]["description"] == "点击「删除」"
    assert confirm.call_args.args[0]["parameters"]["point"] == [499, 500]
    device.click.assert_not_called()


@pytest.mark.parametrize(("dialog", "message_id", "button_id"), [
    ({"class": "android.app.AlertDialog", "bounds": [200, 200, 800, 600]}, "", ""),
    ({}, "message", "button1"),
])
def test_generic_confirmation_reads_own_dialog_only(tmp_path, dialog, message_id, button_id):
    confirm = Mock(return_value={"approved": False})
    runner, device, _ = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="点击确定", risk="low"),
    ], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [
        dialog,
        {"text": "删除此文件？", "resource": message_id, "bounds": [300, 300, 650, 370]},
        {"text": "确定", "resource": button_id, "bounds": [450, 450, 550, 550], "clickable": True},
        {"text": "确认支付", "bounds": [300, 700, 660, 800], "clickable": True},
    ]

    assert runner.run(Task("处理一下")).aborted_reason == "user_denied"
    assert confirm.call_args.args[0]["risk_category"] == "delete"
    device.click.assert_not_called()


@pytest.mark.parametrize("initial_label", ["搜索", "删除"])
def test_target_change_at_final_coordinates_invalidates_dispatch(tmp_path, initial_label):
    confirm = Mock(return_value={"approved": True})
    runner, device, model = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 250]}), risk="low"),
        ActionOutput(Action("COMPLETE")),
    ], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [
        {"text": initial_label, "bounds": [450, 200, 550, 300], "clickable": True},
    ]
    runner._event_bus = EventBus()

    def change_target(**_):
        device.ui_elements.return_value[0]["text"] = "确认支付"

    runner._event_bus.subscribe(STEP_EXECUTING, change_target)
    assert runner.run(Task("处理一下")).completed
    assert model.predict.call_count == 2
    assert confirm.call_count == int(initial_label == "删除")
    device.click.assert_not_called()


def test_structured_observations_filter_password_and_own_controls(tmp_path):
    runner, device, model = make_runner(tmp_path, [ActionOutput(Action("COMPLETE"))])
    device.ui_elements.return_value = [
        {"text": "NodeSecret", "desc": "NodeSecret", "password": True,
         "bounds": [100, 100, 400, 150], "editable": True},
        {"text": "允许本次", "package": "com.seetouch.app", "bounds": [450, 200, 550, 300], "clickable": True},
        {"text": "查询", "bounds": [450, 400, 550, 500], "clickable": True},
    ]
    runner.start(Task("查看页面"))
    observation = runner._build_observation(Image.new("RGB", (100, 200)))
    assert "NodeSecret" not in observation.render() and "允许本次" not in observation.render()
    assert "查询" in observation.render()
    assert runner.step().terminal_reason == "interaction_unavailable"
    model.predict.assert_not_called()


def test_pc_structured_xml_filters_own_controls_without_takeover():
    xml = '<hierarchy><node package="com.seetouch.app" text="允许本次" clickable="true" bounds="[100,100][200,200]"/></hierarchy>'
    device = AndroidController.__new__(AndroidController)
    device._d = SimpleNamespace(dump_hierarchy=lambda **_: xml)
    device._screen_geometry = (1000, 1000, 0)
    # 自己的悬浮窗不再触发接管（#90），但仍要从观测中过滤掉
    assert device.takeover_reason() is None
    text = json.dumps(device.ui_elements(), ensure_ascii=False)
    assert "允许本次" not in text


def test_pc_structured_xml_preserves_password_guard():
    xml = '<hierarchy><node package="com.example" password="true" text="XmlSecret" content-desc="XmlSecret" class="android.widget.EditText" bounds="[0,0][100,100]"/></hierarchy>'
    device = AndroidController.__new__(AndroidController)
    device._d = SimpleNamespace(dump_hierarchy=lambda **_: xml,
                                app_current=lambda: {"package": "com.android.systemui"})
    device._screen_geometry = (1000, 1000, 0)
    assert device.takeover_reason() is not None
    text = json.dumps(device.ui_elements(), ensure_ascii=False)
    assert "XmlSecret" not in text


@pytest.mark.parametrize("action_type,mode", [("CLICK", "paused"), ("TYPE", "takeover"), ("LONG_PRESS", "stopped")])
def test_post_action_validation_does_not_read_during_user_control(tmp_path, action_type, mode):
    control = ExecutionControl()
    params = {"text": "hello"} if action_type == "TYPE" else {"point": [100, 100]}
    runner, device, _ = make_runner(tmp_path, [ActionOutput(Action(action_type, params))], control=control)
    action_call = {"CLICK": device.click, "TYPE": device.type_text, "LONG_PRESS": device.long_press}[action_type]
    action_call.side_effect = lambda *_: control.set_mode(mode)
    runner.start(Task("处理一下"))
    runner.step()
    device.focused_text.assert_not_called()
    assert device.ui_context.call_count == (1 if action_type == "TYPE" else 2)
    assert device.screenshot.call_count == 1
    assert runner.session.history[0].execution_result["dispatched"] is True
    assert runner.session.history[0].execution_result["effect"] == "not_checked"


def test_user_reply_is_sanitized_before_pinned_inputs_and_history(tmp_path):
    runner, _, model = make_runner(tmp_path, [
        ActionOutput(Action("ASK_USER", {"question": "补充信息"})), ActionOutput(Action("COMPLETE"))],
        interaction=lambda _: {"status": "answered", "answer": "密码=ReplySecret"})
    assert runner.run(Task("处理一下")).completed
    assert "ReplySecret" not in runner.pinned_inputs.render()
    assert "ReplySecret" not in model.predict.call_args.args[0]
    assert "ReplySecret" not in runner.session.trace_path.read_text(encoding="utf-8")


def test_model_key_is_not_copied_into_effect_details_ledger_or_logs(tmp_path, caplog):
    key = "ExampleModelCredential"
    runner, device, model = make_runner(tmp_path, [ActionOutput(Action("CLICK", {"point": [100, 100]})),
        ActionOutput(Action("COMPLETE"))])
    model._config = SimpleNamespace(api_key=key, model_id="mock")
    device.click.side_effect = DeviceError("failure: " + key)
    with caplog.at_level("WARNING"):
        runner.run(Task("处理一下"))
    assert key not in caplog.text
    assert key not in runner.ledger.render()
    assert key not in runner.session.trace_path.read_text(encoding="utf-8")
    assert key not in str(runner.session.history[0].execution_result)


def _row(text, flags="-", center=(50, 50)):
    return (f'class="android.widget.TextView" text="{text}" desc="" center=[{center[0]},{center[1]}] '
            f'bounds=[0,0,100,100] flags={flags}')


def _click_ui(text, extra=""):
    return _row(text) + "\n" + extra


def test_system_ui_overlay_still_requires_takeover():
    xml = '<hierarchy><node package="com.android.systemui" text="通知栏" clickable="true" bounds="[0,0][100,100]"/></hierarchy>'
    device = AndroidController.__new__(AndroidController)
    device._d = SimpleNamespace(dump_hierarchy=lambda **_: xml,
                                app_current=lambda: {"package": "com.android.systemui"})
    device._screen_geometry = (1000, 1000, 0)
    assert device.takeover_reason() is not None
