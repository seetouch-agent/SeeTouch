import json
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.exceptions import VLMAPIError
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.reasoning.parser import parse_model_output
from seetouch.safety.guard import Guard


def device():
    d = Mock()
    d.screenshot.return_value = Image.new("RGB", (100, 200), "white")
    d.takeover_reason.return_value = None
    return d


@pytest.mark.parametrize("action_type", ["ANSWER", "COMPLETE"])
def test_structured_answer_is_terminal_and_links_to_actual_screenshot(tmp_path, action_type):
    action = parse_model_output(json.dumps({"action": action_type, "parameters": {
        "answer": "明天晴，最高 26 度", "source_step": 1}}), (100, 200))
    d = device()
    runner = Runner(d, Mock(predict=lambda *_: ActionOutput(action)), runs_dir=tmp_path)
    result = runner.run(Task("查询天气"))
    assert result.completed and result.answer == "明天晴，最高 26 度"
    assert result.answer_source_step == 1
    assert result.answer_screenshot == str(runner.session.dir / "step_001.png")
    assert result.elapsed_seconds >= 0
    d.click.assert_not_called()
    saved = json.loads(runner.session.summary_path.read_text(encoding="utf-8"))
    assert saved["answer"] == result.answer


def test_invalid_answer_source_does_not_invent_evidence(tmp_path):
    runner = Runner(device(), Mock(predict=lambda *_: ActionOutput(Action("ANSWER", {
        "answer": "查询结果", "source_step": 99}))), runs_dir=tmp_path)
    result = runner.run(Task("查询天气"))
    assert result.answer == "查询结果"
    assert result.answer_screenshot is None and result.answer_source_step is None


def test_model_declared_failure_never_marks_task_complete(tmp_path):
    action = parse_model_output(json.dumps({"action": "COMPLETE", "parameters": {
        "status": "failed", "reason": "model_unable"}}), (100, 200))
    runner = Runner(device(), Mock(predict=lambda *_: ActionOutput(action)), runs_dir=tmp_path)
    result = runner.run(Task("完成任务"))
    assert not result.completed and result.reason_code == "model_unable"


@pytest.mark.parametrize("approved,choice", [(True, "allow"), (False, "deny")])
def test_structured_confirmation_contains_target_and_audits_choice(tmp_path, approved, choice):
    requests = []
    def confirm(request):
        requests.append(request)
        return {"approved": approved, "choice": choice}
    outputs = iter([ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="确认发送消息", risk="high"),
                    ActionOutput(Action("COMPLETE"))])
    d = device()
    runner = Runner(d, Mock(predict=lambda *_: next(outputs)), runs_dir=tmp_path,
                    guard=Guard(request_fn=confirm), action_settle_seconds=0)
    result = runner.run(Task("发送消息给指定联系人"))
    assert result.completed is approved
    assert requests[0]["parameters"]["point"] == [500, 200]
    assert "发送" in requests[0]["consequences"]
    assert requests[0]["screenshot_path"].endswith("step_001.png")
    events = [json.loads(x) for x in (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()]
    event = next(x for x in events if x["type"] == "confirmation")
    assert event["choice"] == choice and event["approved"] is approved and event["decided_at"] > 0
    assert d.click.call_count == int(approved)


@pytest.mark.parametrize("status,body,code", [(429, {"code": "insufficient_quota"}, "quota"),
                                             (403, {}, "permission_missing")])
def test_api_categories_survive_exception_chain_and_reach_result(tmp_path, status, body, code):
    cause = RuntimeError("provider detail")
    cause.status_code, cause.body = status, body
    def predict(*_):
        raise VLMAPIError("wrapped") from cause
    result = Runner(device(), Mock(predict=predict), runs_dir=tmp_path).run(Task("完成任务"))
    assert not result.completed and result.reason_code == code


def test_interrupted_confirmation_is_not_terminal_denial(tmp_path):
    """息屏/系统暂停打断确认卡时，任务应重新观察而不是以 user_denied 结束。"""
    requests = []

    def confirm(request):
        requests.append(request)
        if len(requests) == 1:
            return {"approved": False, "choice": "interrupted"}
        return {"approved": True, "choice": "allow"}

    outputs = iter([
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="确认发送消息", risk="high"),
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="确认发送消息", risk="high"),
        ActionOutput(Action("COMPLETE")),
    ])
    d = device()
    runner = Runner(d, Mock(predict=lambda *_: next(outputs)), runs_dir=tmp_path,
                    guard=Guard(request_fn=confirm), action_settle_seconds=0)
    result = runner.run(Task("发送消息给指定联系人"))

    assert result.completed is True
    assert len(requests) == 2
    assert d.click.call_count == 1
    events = [json.loads(x) for x in (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(e.get("type") == "confirmation_interrupted" for e in events)
    assert not any(e.get("type") == "user_denied" for e in events)


def test_user_rejection_with_note_redirects_instead_of_aborting(tmp_path):
    """Codex 语义：拒绝并补充指示时，任务继续，模型重新规划。"""
    requests = []

    def confirm(request):
        requests.append(request)
        if len(requests) == 1:
            return {"approved": False, "choice": "deny", "note": "不要发消息，改成截图保存"}
        return {"approved": True, "choice": "allow"}

    outputs = iter([
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送消息", risk="high"),
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="保存截图", risk="high"),
        ActionOutput(Action("COMPLETE")),
    ])
    d = device()
    runner = Runner(d, Mock(predict=lambda *_: next(outputs)), runs_dir=tmp_path,
                    guard=Guard(request_fn=confirm), action_settle_seconds=0)
    result = runner.run(Task("处理通知"))
    assert result.completed is True
    assert len(requests) == 2
    assert d.click.call_count == 1
    events = [json.loads(x) for x in (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(e.get("type") == "confirmation_redirect" for e in events)
    assert not any(e.get("type") == "user_denied" for e in events)


def test_lawnchair_desktop_does_not_claim_weather_target(tmp_path):
    d = device()
    runner = Runner(d, Mock(), runs_dir=tmp_path)
    runner.start(Task("打开墨迹天气，查询上海明天的天气"))
    d.current_app.return_value = "app.lawnchair"
    runner._observe_app(runner.session, 1)
    assert runner._target_app is None

    d.current_app.return_value = "com.moji.mjweather"
    runner._observe_app(runner.session, 2)
    assert runner._target_app == "com.moji.mjweather"
    assert runner._unexpected_foreground is None


def test_unexpected_foreground_is_reported_to_model(tmp_path):
    """#92：未批准的第三方前台不硬接管，而是明确告知模型，由模型决定返回/继续。"""
    d = device()
    d.current_app.return_value = "com.tencent.mm"
    runner = Runner(d, Mock(predict=lambda *_: ActionOutput(Action("COMPLETE"))), runs_dir=tmp_path,
                    interaction=lambda _: {"status": "resumed"}, action_settle_seconds=0)
    runner.start(Task("打开蓝牙"))
    runner._target_app = "com.android.settings"
    note = runner._observe_app(runner.session, 1)
    assert "意外切到 com.tencent.mm" in note
    assert runner._target_app == "com.android.settings"
    text = (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8")
    assert "unexpected_foreground" in text


def test_open_then_unexpected_app_from_desktop_is_reported(tmp_path):
    """从桌面 OPEN A 后出现未批准 B：要提示模型，且不静默改目标。"""
    d = device()
    d.current_app.return_value = "com.b"
    runner = Runner(d, Mock(predict=lambda *_: ActionOutput(Action("COMPLETE"))), runs_dir=tmp_path,
                    interaction=lambda _: {"status": "resumed"}, action_settle_seconds=0)
    runner.start(Task("打开设置"))
    runner._target_app = None
    runner._expected_open_target = "com.a"
    note = runner._observe_app(runner.session, 1)
    assert "com.b" in note
    assert runner._expected_open_target is None
    assert runner._target_app in {None, "com.b"}  # 不静默采纳：target 不变或为空
    events = (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8")
    assert "unexpected_foreground" in events


def test_unexpected_foreground_latch_survives_second_observation(tmp_path):
    d = device()
    d.current_app.return_value = "com.b"
    runner = Runner(d, Mock(predict=lambda *_: ActionOutput(Action("COMPLETE"))), runs_dir=tmp_path,
                    interaction=lambda _: {"status": "resumed"}, action_settle_seconds=0)
    runner.start(Task("打开设置"))
    runner._target_app = None
    runner._expected_open_target = "com.a"
    first = runner._observe_app(runner.session, 1)
    second = runner._observe_app(runner.session, 2)
    assert "com.b" in first and "com.b" in second
    assert runner._target_app is None
    assert runner.session.target_package != "com.b"


def test_unexpected_foreground_latch_survives_none_and_desktop(tmp_path):
    d = device()
    runner = Runner(d, Mock(predict=lambda *_: ActionOutput(Action("COMPLETE"))), runs_dir=tmp_path,
                    interaction=lambda _: {"status": "resumed"}, action_settle_seconds=0)
    runner.start(Task("打开设置"))
    runner._target_app = None
    runner._expected_open_target = "com.a"
    d.current_app.return_value = "com.b"
    assert "com.b" in runner._observe_app(runner.session, 1)
    d.current_app.return_value = None
    runner._observe_app(runner.session, 2)
    d.current_app.return_value = "com.b"
    assert "com.b" in runner._observe_app(runner.session, 3)
    assert runner._target_app is None
