"""#27 CLI adapter + real Runner; terminal/device/model are test doubles."""
import json
import queue
import threading
import time
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.cli.interaction import ConsoleInteraction, TerminalInput
from seetouch.cli.main import _build_parser, _cmd_run
from seetouch.config import AppSettings
from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.guard import Guard


class Reader:
    def __init__(self, *lines):
        self.lines = queue.Queue()
        for line in lines:
            self.lines.put(line)
        self.started = threading.Event()

    def begin_request(self):
        self.started.set()

    def read_line(self, timeout):
        try:
            item = self.lines.get(timeout=timeout)
        except queue.Empty:
            return None
        if isinstance(item, BaseException):
            raise item
        return item


def setup_runner(tmp_path, reader, predictions, **kwargs):
    device = Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = None
    model = Mock()
    model.predict.side_effect = predictions
    control = ExecutionControl()
    output = []
    human = ConsoleInteraction(control, reader=reader, output=output.append, **kwargs)
    runner = Runner(device, model, control=control, interaction=human.request,
                    guard=Guard(request_fn=human.request), runs_dir=tmp_path)
    return runner, device, model, human, output


def question():
    return ActionOutput(Action("ASK_USER", {"question": "选择哪个？", "options": ["甲", "乙"]}))


def test_cli_entrypoint_answer_reaches_pinned_inputs(tmp_path, monkeypatch):
    device = Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = None
    instructions = []
    def predict(instruction, *_):
        instructions.append(instruction)
        return question() if len(instructions) == 1 else ActionOutput(Action("COMPLETE"))
    model = Mock()
    model.predict.side_effect = predict
    monkeypatch.setattr("seetouch.cli.main.AndroidController", lambda **_: device)
    monkeypatch.setattr("seetouch.cli.main.create_reasoner", lambda *_: model)
    monkeypatch.setattr("seetouch.cli.main.ConsoleInteraction", lambda c: ConsoleInteraction(c, reader=Reader("2")))
    args = _build_parser().parse_args(["run", "选择方案", "--no-memory"])
    assert _cmd_run(args, AppSettings(None, tmp_path, 45, "INFO")) == 0
    assert len(instructions) == 2 and "回答：乙" in instructions[1]
    events = [json.loads(line) for p in tmp_path.glob("*/interactions.jsonl") for line in p.read_text("utf-8").splitlines()]
    assert any(e.get("type") == "user_answer" and e.get("answer") == "乙" for e in events)


@pytest.mark.parametrize("end", [EOFError(), KeyboardInterrupt(), OSError("input closed"), "/cancel"])
def test_terminal_end_or_cancel_stops_without_more_observation(tmp_path, end):
    runner, device, model, _, _ = setup_runner(tmp_path, Reader(end), [question()])
    result = runner.run(Task("选择方案"))
    assert result.aborted_reason == "user_stopped"
    assert device.screenshot.call_count == 1 and model.predict.call_count == 1
    device.click.assert_not_called()


def test_takeover_is_quiet_until_explicit_continue(tmp_path):
    reader = Reader()
    runner, device, model, human, output = setup_runner(tmp_path, reader, [
        ActionOutput(Action("TAKE_OVER", {"reason": "请在手机完成登录"})),
        ActionOutput(Action("COMPLETE")),
    ])
    results = []
    task = threading.Thread(target=lambda: results.append(runner.run(Task("查看页面"))))
    task.start()
    try:
        assert reader.started.wait(2)
        time.sleep(0.08)
        assert device.screenshot.call_count == 1 and model.predict.call_count == 1
        assert human.control.snapshot()[0] == "takeover"
        reader.lines.put("")
        time.sleep(0.08)
        assert model.predict.call_count == 1
        reader.lines.put("/continue")
        task.join(3)
        assert not task.is_alive() and results[0].completed
        assert device.screenshot.call_count == 2
        events = (runner.session.dir / "interactions.jsonl").read_text("utf-8")
        assert "takeover_start" in events and "takeover_end" in events
        assert any("请勿在终端输入密码" in line for line in output)
    finally:
        human.human.cancel()
        task.join(3)


def test_question_timeout_pauses_then_late_answer_continues(tmp_path):
    reader = Reader()
    runner, device, model, human, _ = setup_runner(tmp_path, reader,
        [question(), ActionOutput(Action("COMPLETE"))], question_timeout=0.03)
    results = []
    task = threading.Thread(target=lambda: results.append(runner.run(Task("选择方案"))))
    task.start()
    try:
        assert reader.started.wait(2)
        deadline = time.monotonic() + 2
        while human.control.snapshot()[0] != "paused" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert human.control.snapshot()[0] == "paused"
        assert device.screenshot.call_count == 1 and model.predict.call_count == 1
        reader.lines.put("补充条件")
        task.join(3)
        assert not task.is_alive() and results[0].completed
        assert "补充条件" in model.predict.call_args.args[0]
    finally:
        human.human.cancel()
        task.join(3)


@pytest.mark.parametrize("reply,reason", [("/deny", "user_denied"), (None, "user_denied")])
def test_sensitive_action_uses_same_channel_and_fails_closed(tmp_path, reply, reason):
    reader = Reader(*([reply] if reply else []))
    runner, device, _, _, _ = setup_runner(tmp_path, reader, [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送消息", risk="high")], confirmation_timeout=0.03)
    assert runner.run(Task("通知同事" )).aborted_reason == reason
    device.click.assert_not_called()
    assert not any(t.name == "cli-human-wait" for t in threading.enumerate())


def test_noninteractive_terminal_cannot_approve(monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(EOFError):
        TerminalInput().begin_request()


def test_credential_question_becomes_manual_takeover(tmp_path):
    runner, device, model, _, output = setup_runner(tmp_path, Reader("/continue"), [
        ActionOutput(Action("ASK_USER", {"question": "请输入短信验证码"})),
        ActionOutput(Action("COMPLETE")),
    ])
    assert runner.run(Task("查看登录页面")).completed
    assert any("请勿在终端输入密码" in line for line in output)
    events = (runner.session.dir / "interactions.jsonl").read_text("utf-8")
    assert "takeover_start" in events and '"type": "user_answer"' not in events
    device.type_text.assert_not_called()
    assert model.predict.call_count == 2


def test_ctrl_c_during_model_call_persists_stop(tmp_path, monkeypatch):
    device, model = Mock(), Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = None
    model.predict.side_effect = KeyboardInterrupt()
    monkeypatch.setattr("seetouch.cli.main.AndroidController", lambda **_: device)
    monkeypatch.setattr("seetouch.cli.main.create_reasoner", lambda *_: model)
    args = _build_parser().parse_args(["run", "查看页面", "--no-memory"])
    assert _cmd_run(args, AppSettings(None, tmp_path, 45, "INFO")) == 130
    summaries = [json.loads(p.read_text("utf-8")) for p in tmp_path.glob("*/summary.json")]
    assert len(summaries) == 1 and summaries[0]["aborted_reason"] == "user_stopped"
    model.predict.assert_called_once()
    device.click.assert_not_called()


def test_multiple_questions_keep_free_answers_without_stale_input(tmp_path):
    runner, _, model, human, _ = setup_runner(tmp_path, Reader("", "自定义甲", "自定义乙"), [
        question(),
        ActionOutput(Action("ASK_USER", {"question": "还需要补充什么？"})),
        ActionOutput(Action("COMPLETE")),
    ])
    assert runner.run(Task("选择方案")).completed
    final_instruction = model.predict.call_args.args[0]
    assert "自定义甲" in final_instruction and "自定义乙" in final_instruction
    assert human.human.pending is None
    assert not any(t.name == "cli-human-wait" for t in threading.enumerate())
