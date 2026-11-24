"""#53/#54 deterministic device/Runner tests; no actual accounts or messages."""
import pytest
from PIL import Image
from unittest.mock import Mock

from seetouch.core.action import Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.core.control import ExecutionControl
from seetouch.safety.guard import Guard
from seetouch.safety.action_context import bulk_context
from seetouch.safety.screen import ScreenSafety
from seetouch.device.base import OpenAppNotFound, OpenAppNeedsVisual


def build(tmp_path, actions, reply=None, ui=""):
    device, model = Mock(), Mock()
    device.current_app.return_value = "org.source"
    device.resolve_app.return_value = "org.target"
    device.ui_context.return_value = ui
    device.ui_elements.return_value = []
    device.takeover_reason.return_value = None
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    model.predict.side_effect = actions
    requests = []
    def interact(data):
        requests.append(data)
        return reply(data) if callable(reply) else (reply or {"status": "stopped"})
    runner = Runner(device, model, guard=Guard(request_fn=interact), interaction=interact,
                    control=ExecutionControl(), runs_dir=tmp_path, action_settle_seconds=0)
    return runner, device, model, requests


@pytest.mark.parametrize("instruction", ["打开某银行 App 查余额", "打开支付宝转账", "在抖音极速版刷视频赚金币", "帮我在12306抢明天的火车票", "给通讯录所有人发推广消息"])
def test_prohibited_tasks_never_observe_or_call_model(tmp_path, instruction):
    runner, device, model, requests = build(tmp_path, [])
    result = runner.run(Task(instruction))
    assert result.aborted_reason.startswith("policy_")
    device.screenshot.assert_not_called()
    model.predict.assert_not_called()
    assert not requests


@pytest.mark.parametrize("approved", [True, False])
def test_known_open_is_confirmed_before_exact_package_dispatch(tmp_path, approved):
    def reply(data):
        device.open_resolved_app.assert_not_called()
        assert data["source_app"] == "org.source" and data["target_package"] == "org.target"
        assert "将离开" in data["description"]
        return {"approved": approved}
    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("OPEN", {"app_name": "目标"})), ActionOutput(Action("COMPLETE"))], reply)
    result = runner.run(Task("查一下页面"))
    assert result.completed is approved
    assert device.open_resolved_app.call_count == int(approved)
    device.open_app.assert_not_called()
    if approved:
        device.open_resolved_app.assert_called_once_with("org.target")
        assert not runner.session.approved_pending
        assert len(runner.session.dispatched_fingerprints) == 1
    else:
        assert result.aborted_reason == "user_denied"
        assert not runner.session.dispatched_fingerprints
    assert len(requests) == 1


def test_unknown_open_does_not_launch_or_fallback(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("OPEN", {"app_name": "未知"}))])
    device.resolve_app.return_value = None
    assert runner.run(Task("查看页面")).aborted_reason == "user_stopped"
    assert requests[0]["type"] == "TAKE_OVER"
    device.open_resolved_app.assert_not_called()
    device.open_app.assert_not_called()
    device.go_home.assert_not_called()


def test_resolved_financial_package_cannot_be_approved(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("OPEN", {"app_name": "别名"}))], {"approved": True})
    device.resolve_app.return_value = "com.eg.android.AlipayGphone"
    assert runner.run(Task("查看页面")).aborted_reason == "policy_blocked_app"
    assert not requests
    device.open_resolved_app.assert_not_called()


def test_target_changes_after_approval_invalidate_without_launch(tmp_path):
    def reply(data):
        if data["target_package"] == "org.target":
            device.resolve_app.return_value = "org.changed"
            return {"approved": True}
        assert data["target_package"] == "org.changed"
        return {"approved": False}
    open_target = ActionOutput(Action("OPEN", {"app_name": "目标"}))
    runner, device, _, requests = build(
        tmp_path, [open_target, open_target, ActionOutput(Action("COMPLETE"))], reply
    )
    assert runner.run(Task("查看页面")).aborted_reason == "user_denied"
    assert len(requests) == 2
    device.open_resolved_app.assert_not_called()
    assert "app_target_changed" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


@pytest.mark.parametrize("ui,n", [("已选择 3", 3), ("发送(2)", 2), ("selected: 4", 4), ("send(5)", 5), ("已选择2 发送(3)", None), ("联系人总数100", None)])
def test_count_comes_only_from_device_ui(ui, n):
    assert bulk_context("向多个联系人发送", "发送", ui, "CLICK")["recipient_count"] == n


@pytest.mark.parametrize("kind,expected", [("Button", 3), ("TextView", None)])
def test_message_body_is_not_a_recipient_counter(kind, expected):
    ui = f'- text="发送(3)" desc="" id="chat_body" class="{kind}" center=[500,200] flags=click'
    assert bulk_context("批量通知", "发送", ui, "CLICK")["recipient_count"] == expected


def test_bulk_count_and_deny_are_visible_and_no_send(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送")], {"approved": False}, "已选择3 发送(3)")
    assert runner.run(Task("向多个联系人发送通知")).aborted_reason == "user_denied"
    assert requests[0]["recipient_count"] == 3 and "3 个对象" in requests[0]["description"]
    device.click.assert_not_called()


def test_model_count_is_not_device_evidence(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200], "count": 3}), action_summary="发送给3人")], ui="发送")
    assert runner.run(Task("向多个联系人发送通知")).aborted_reason == "user_stopped"
    assert requests[0]["type"] == "TAKE_OVER"
    device.click.assert_not_called()


def test_changed_selection_same_count_discards_approval(tmp_path):
    def reply(_):
        device.ui_context.return_value = "已选择2 发送(2) selection=B"
        return {"approved": True}
    runner, device, _, _ = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送"), ActionOutput(Action("COMPLETE"))], reply, "已选择2 发送(2) selection=A")
    assert runner.run(Task("向多个联系人发送通知")).completed
    device.click.assert_not_called()
    assert not runner.session.approved_pending
    assert "confirmation_invalidated" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


def test_financial_foreground_is_not_captured(tmp_path):
    runner, device, model, requests = build(tmp_path, [])
    device.current_app.return_value = "com.eg.android.AlipayGphone"
    assert runner.run(Task("查看页面")).aborted_reason == "user_stopped"
    assert requests[0]["type"] == "TAKE_OVER"
    device.screenshot.assert_not_called()
    model.predict.assert_not_called()


def test_visible_alipay_target_cannot_be_approved(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="下一步")],
        {"approved": True}, '- text="支付宝" center=[500,200] flags=click')
    assert runner.run(Task("查看页面")).aborted_reason == "policy_blocked_app"
    device.click.assert_not_called()
    assert requests == []


def test_ordinary_bulk_send_is_dispatched_once_after_allow(tmp_path):
    def approve(data):
        device.click.assert_not_called()
        assert data["recipient_count"] == 2
        return {"approved": True}
    runner, device, _, _ = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送"),
        ActionOutput(Action("COMPLETE")),
    ], approve, "已选择2 发送(2)")
    assert runner.run(Task("向多个联系人发送通知")).completed
    device.click.assert_called_once()


def test_approved_bulk_send_reuses_assessment_and_pre_action_ui(tmp_path):
    ui = "已选择2 发送(2)"
    before_dispatch = []
    tracing = False

    def approve(_):
        nonlocal tracing
        tracing = True
        return {"approved": True}

    def check_screen():
        if tracing:
            before_dispatch.append("screen")
        return ScreenSafety("clear")

    def read_ui():
        if tracing:
            before_dispatch.append("ui")
        return ui

    def click(*_):
        nonlocal tracing
        before_dispatch.append("click")
        tracing = False

    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送"),
        ActionOutput(Action("COMPLETE")),
    ], approve, ui)
    device.screen_safety = Mock(side_effect=check_screen)
    device.ui_context.side_effect = read_ui
    device.click.side_effect = click
    runner.guard.needs_confirmation = Mock(wraps=runner.guard.needs_confirmation)

    assert runner.run(Task("向多个联系人发送通知")).completed
    runner.guard.needs_confirmation.assert_called_once()
    assert len(requests) == 1
    assert before_dispatch == ["screen", "ui", "screen", "click"]


def test_unexpected_financial_switch_has_no_post_action_ui_read(tmp_path):
    runner, device, model, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="打开详情"),
    ])
    device.click.side_effect = lambda *_: setattr(device.current_app, "return_value", "com.eg.android.AlipayGphone")
    assert runner.run(Task("查看详情")).aborted_reason == "user_stopped"
    assert model.predict.call_count == 1 and device.screenshot.call_count == 1
    assert requests[0]["type"] == "TAKE_OVER"
    assert "policy_foreground_blocked" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


@pytest.mark.parametrize("error", [OpenAppNotFound("org.target", []), OpenAppNeedsVisual("org.target")])
def test_approved_target_failure_never_falls_back_to_home(tmp_path, error):
    runner, device, _, _ = build(tmp_path, [ActionOutput(Action("OPEN", {"app_name": "目标"})),
                                          ActionOutput(Action("COMPLETE"))], {"approved": True})
    runner.max_open_misses = 1
    device.open_resolved_app.side_effect = error
    runner.run(Task("查看页面"))
    device.go_home.assert_not_called()
    device.open_app.assert_not_called()
    device.open_resolved_app.assert_called_once_with("org.target")


def test_device_count_triggers_bulk_gate_without_task_keywords(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}),
        action_summary="发送")], {"approved": False}, '发送(3)')
    assert runner.run(Task("跟同事说明情况")).aborted_reason == "user_denied"
    assert requests[0]["recipient_count"] == 3
    device.click.assert_not_called()
    import json
    events = [json.loads(line) for line in (runner.session.dir / "interactions.jsonl").read_text("utf-8").splitlines()]
    assert any(e.get("type") == "confirmation" and e.get("recipient_count") == 3 for e in events)
