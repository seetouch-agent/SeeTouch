"""Socket-level C integration; all device/model calls are mocks."""
import time
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.config import AppSettings
from seetouch.core.action import Action, ActionOutput
from seetouch.debugger.app import create_app


def receive(client, event, predicate=lambda _: True):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        for message in client.get_received():
            if message["name"] == event and predicate(message["args"][0]):
                return message["args"][0]
        time.sleep(0.005)
    raise AssertionError(f"Missing event: {event}")


@pytest.fixture
def debugger(tmp_path, monkeypatch):
    device = Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = None
    monkeypatch.setattr("seetouch.debugger.app.AndroidController", lambda **_: device)
    model = Mock()
    monkeypatch.setattr("seetouch.debugger.app.create_reasoner", lambda *_: model)
    app, socket = create_app(AppSettings(None, tmp_path, 45, "INFO"))
    http = app.test_client()
    token = app.extensions["debugger_access"].bootstrap_token
    assert http.post("/api/auth", json={"token": token}).status_code == 200
    owner, other = socket.test_client(app, flask_test_client=http), socket.test_client(app, flask_test_client=http)
    owner.get_received()
    other.get_received()
    yield owner, other, model, device, app
    if owner.is_connected():
        owner.emit("stop")
        owner.disconnect()
    other.disconnect()


@pytest.mark.parametrize("approved", [True, False])
def test_real_confirmation_owner_only_and_no_automatic_approval(debugger, approved):
    owner, other, model, device, _ = debugger
    model.predict.side_effect = [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送消息", risk="high"),
        ActionOutput(Action("COMPLETE")),
    ]
    owner.emit("start", {"instruction": "跟张三说明天开会"})
    owner.emit("run")
    pending = receive(owner, "interaction", lambda d: not d.get("closed"))
    device.click.assert_not_called()
    assert pending["type"] == "CONFIRM"
    assert not any(message["name"] in {"interaction", "step_progress", "log"} for message in other.get_received())
    other.emit("interaction_reply", {"id": pending["id"], "approved": True})
    receive(other, "error")
    other.emit("get_history")
    assert not any(message["name"] == "history" for message in other.get_received())
    owner.emit("interaction_reply", {"id": pending["id"], "approved": approved})
    summary = receive(owner, "task_finished")
    assert summary["completed"] is approved
    assert pending["action"] == "CLICK" and pending["parameters"]["point"] == [500, 200]
    assert pending["screenshot_b64"]
    if not approved:
        import json
        from pathlib import Path
        assert summary["aborted_reason"] == "user_denied"
        run = Path(summary["runs_dir"])
        assert "user_denied" in (run / "trace.jsonl").read_text("utf-8")
        events = [json.loads(line) for line in (run / "interactions.jsonl").read_text("utf-8").splitlines()]
        assert any(e.get("type") == "confirmation" and e.get("approved") is False for e in events)
    assert device.click.call_count == int(approved)


def test_disconnect_while_waiting_stops_without_click(debugger):
    owner, _, model, device, _ = debugger
    model.predict.return_value = ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="确认支付", risk="high")
    owner.emit("start", {"instruction": "处理订单"})
    owner.emit("run")
    receive(owner, "interaction", lambda d: not d.get("closed"))
    owner.disconnect()
    time.sleep(0.1)
    device.click.assert_not_called()


def test_web_pause_discards_late_prediction_and_reobserves(debugger):
    import threading
    owner, _, model, device, _ = debugger
    ready, release = threading.Event(), threading.Event()
    def predict(*_):
        if model.predict.call_count == 1:
            ready.set()
            assert release.wait(2)
            return ActionOutput(Action("CLICK", {"point": [500, 200]}))
        return ActionOutput(Action("COMPLETE"))
    model.predict.side_effect = predict
    owner.emit("start", {"instruction": "打开时钟"})
    owner.emit("run")
    try:
        assert ready.wait(1)
        owner.emit("pause")
        release.set()
        time.sleep(0.08)
        device.click.assert_not_called()
        assert device.screenshot.call_count == 1
        owner.emit("run")
        assert receive(owner, "task_finished")["completed"]
        assert device.screenshot.call_count == 2
        device.click.assert_not_called()
    finally:
        release.set()


def test_web_question_answer_is_used_only_after_response(debugger):
    owner, _, model, device, _ = debugger
    instructions = []
    def predict(instruction, *_):
        instructions.append(instruction)
        return ActionOutput(Action("ASK_USER", {"question": "选哪个？", "options": ["A", "B"]})) if len(instructions) == 1 else ActionOutput(Action("COMPLETE"))
    model.predict.side_effect = predict
    owner.emit("start", {"instruction": "选择一个方案"})
    owner.emit("run")
    pending = receive(owner, "interaction", lambda d: not d.get("closed"))
    assert pending["type"] == "ASK_USER"
    assert device.screenshot.call_count == 1 and model.predict.call_count == 1
    owner.emit("interaction_reply", {"id": pending["id"], "answer": "选 B"})
    assert receive(owner, "task_finished")["completed"]
    assert "选 B" in instructions[1]


def test_stopping_before_first_step_still_emits_and_saves_terminal_result(debugger):
    owner, _, model, device, _ = debugger
    owner.emit("start", {"instruction": "尚未执行的任务"})
    owner.emit("stop")
    summary = receive(owner, "task_finished")
    assert summary["aborted_reason"] == "user_stopped" and summary["total_steps"] == 0
    model.predict.assert_not_called()
    device.screenshot.assert_not_called()


def test_authenticated_single_step_executes_only_one_action(debugger):
    owner, other, model, device, _ = debugger
    model.predict.return_value = ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="打开时钟")
    owner.emit("start", {"instruction": "打开时钟"})
    owner.emit("step")
    result = receive(owner, "step_result")
    assert result["action_type"] == "CLICK"
    assert model.predict.call_count == 1
    device.click.assert_called_once()
    assert not any(m["name"] in {"step_result", "step_progress", "log"} for m in other.get_received())


def test_stale_or_non_boolean_confirmation_cannot_approve(debugger):
    owner, _, model, device, _ = debugger
    model.predict.return_value = ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送消息", risk="high")
    owner.emit("start", {"instruction": "说明会议时间"})
    owner.emit("run")
    pending = receive(owner, "interaction", lambda d: not d.get("closed"))
    for reply in ({"id": "old-request", "approved": True},
                  {"id": pending["id"], "approved": "true"}):
        owner.emit("interaction_reply", reply)
        receive(owner, "error")
        device.click.assert_not_called()
    owner.emit("interaction_reply", {"id": pending["id"], "approved": False})
    assert receive(owner, "task_finished")["aborted_reason"] == "user_denied"


def test_authorization_expiry_stops_pending_confirmation_without_an_event(tmp_path, monkeypatch):
    device, model = Mock(), Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = None
    model.predict.return_value = ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="支付订单", risk="high")
    monkeypatch.setattr("seetouch.debugger.app.AndroidController", lambda **_: device)
    monkeypatch.setattr("seetouch.debugger.app.create_reasoner", lambda *_: model)
    app, socket = create_app(AppSettings(None, tmp_path, 45, "INFO"))
    access = app.extensions["debugger_access"]
    access._ttl = 0.5
    http = app.test_client()
    assert http.post("/api/auth", json={"token": access.bootstrap_token}).status_code == 200
    owner = socket.test_client(app, flask_test_client=http)
    owner.emit("start", {"instruction": "处理订单"})
    owner.emit("run")
    receive(owner, "interaction", lambda d: not d.get("closed"))
    time.sleep(0.6)
    device.click.assert_not_called()
    assert http.get("/api/status").status_code == 401
    assert "session_expired" in access.audit_path.read_text("utf-8")
    owner.disconnect()


def test_web_takeover_waits_for_explicit_completion(debugger):
    owner, other, model, device, _ = debugger
    model.predict.side_effect = [
        ActionOutput(Action("TAKE_OVER", {"reason": "请手动登录"})),
        ActionOutput(Action("COMPLETE")),
    ]
    owner.emit("start", {"instruction": "查看页面"})
    owner.emit("run")
    pending = receive(owner, "interaction", lambda d: not d.get("closed"))
    assert pending["type"] == "TAKE_OVER" and pending["reason"] == "请手动登录"
    time.sleep(0.08)
    assert device.screenshot.call_count == 1 and model.predict.call_count == 1
    other.emit("interaction_reply", {"id": pending["id"], "resume": True})
    receive(other, "error")
    assert device.screenshot.call_count == 1
    owner.emit("interaction_reply", {"id": pending["id"], "resume": True})
    assert receive(owner, "task_finished")["completed"]
    assert device.screenshot.call_count == 2


def test_web_question_cancel_stops_without_next_prediction(debugger):
    owner, _, model, device, _ = debugger
    model.predict.return_value = ActionOutput(Action("ASK_USER", {"question": "选择哪个？", "options": ["甲", "乙"]}))
    owner.emit("start", {"instruction": "选择方案"})
    owner.emit("run")
    pending = receive(owner, "interaction", lambda d: not d.get("closed"))
    assert pending["question"] == "选择哪个？" and pending["options"] == ["甲", "乙"]
    owner.emit("interaction_reply", {"id": pending["id"], "cancel": True})
    assert receive(owner, "task_finished")["aborted_reason"] == "user_stopped"
    assert model.predict.call_count == 1 and device.screenshot.call_count == 1
