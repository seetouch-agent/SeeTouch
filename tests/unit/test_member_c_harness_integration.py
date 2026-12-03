"""Cross-module regression for Harness, action results and member C barriers."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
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
        ActionOutput(Action("CLICK", {"point": [510, 305]}), action_summary="点击继续"),
        ActionOutput(Action("COMPLETE"))], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [{"text": "发送", "bounds": [450, 200, 550, 300], "clickable": True}]
    result = runner.run(Task("处理一下"))
    assert requests[0]["parameters"]["point"] == [500, 250]
    assert requests[0]["risk_source"] == "target_node"
    assert device.click.call_count == int(approved)
    assert result.completed is approved
    if approved:
        device.click.assert_called_once_with(500, 250)
        trace = json.loads(runner.session.trace_path.read_text(encoding="utf-8").splitlines()[0])
        assert trace["execution"]["dispatched"] is True
        assert any("click_grounded" in note for note in trace["notes"])


def test_long_press_sensitive_target_requires_confirmation(tmp_path):
    confirm = Mock(return_value={"approved": True})
    runner, device, _ = make_runner(tmp_path, [ActionOutput(Action("LONG_PRESS", {"point": [500, 250]})),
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


@pytest.mark.parametrize(("choice", "dialog_text"), [("deny", "删除后无法恢复"), ("timeout", "删除")])
def test_generic_button_with_destructive_dialog_still_confirms_and_honors_denial(tmp_path, choice, dialog_text):
    def reject(_):
        device.click.assert_not_called()
        return {"approved": False, "choice": choice}

    confirm = Mock(side_effect=reject)
    runner, device, model = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 700]}), action_summary="点击“确定”按钮"),
        ActionOutput(Action("COMPLETE")),
    ], guard=Guard(request_fn=confirm))
    device.ui_elements.return_value = [
        {"text": dialog_text, "bounds": [200, 400, 800, 500]},
        {"text": "确定", "desc": "确定", "bounds": [450, 650, 550, 750], "clickable": True},
    ]

    result = runner.run(Task("处理这份文件"))
    assert not result.completed and result.aborted_reason == "user_denied"
    confirm.assert_called_once()
    assert confirm.call_args.args[0]["risk_source"] == "ui_context"
    device.click.assert_not_called()
    model.predict.assert_called_once()
    events = [
        json.loads(line) for line in (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    decisions = [event for event in events if event["type"] == "confirmation"]
    assert len(decisions) == 1 and decisions[0]["choice"] == choice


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
    device._d = SimpleNamespace(dump_hierarchy=lambda **_: xml)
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


def test_generic_confirm_detects_irreversible_delete():
    from seetouch.core.action import Action, ActionOutput
    from seetouch.safety.guard import assess_action
    out = ActionOutput(Action("CLICK", {"point": [50, 50]}), action_summary="点击确定按钮")
    ui = _click_ui("删除联系人", _row("此操作无法撤销", flags="focus", center=(50, 60)) + "\n")
    assert assess_action(out, ui).required


def test_generic_confirm_detects_permission_grant():
    from seetouch.core.action import Action, ActionOutput
    from seetouch.safety.guard import assess_action
    out = ActionOutput(Action("CLICK", {"point": [50, 50]}), action_summary="确定")
    ui = _click_ui("要允许“小红书”访问你的通讯录吗？")
    assert assess_action(out, ui).required


def test_scroll_container_copy_is_visible():
    from seetouch.core.action import Action, ActionOutput
    from seetouch.safety.guard import assess_action
    out = ActionOutput(Action("CLICK", {"point": [50, 50]}), action_summary="点击确定")
    ui = _click_ui("确认", _row("删除后无法恢复", flags="scroll", center=(50, 60)) + "\n")
    assert assess_action(out, ui).required


def test_system_ui_overlay_still_requires_takeover():
    xml = '<hierarchy><node package="com.android.systemui" text="通知栏" clickable="true" bounds="[0,0][100,100]"/></hierarchy>'
    device = AndroidController.__new__(AndroidController)
    device._d = SimpleNamespace(dump_hierarchy=lambda **_: xml)
    device._screen_geometry = (1000, 1000, 0)
    assert device.takeover_reason() is not None
