"""FAIL 动作:模型判断任务无法完成时主动结束。"""

import json
from unittest.mock import MagicMock

import pytest
from PIL import Image

from seetouch.core.action import ACTION_FAIL, Action, ActionOutput
from seetouch.core.exceptions import ParseError
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.reasoning.parser import parse_model_output
from seetouch.reasoning.prompts import static_system_prompt


def test_fail_requires_reason():
    with pytest.raises(ValueError, match="FAIL requires a nonempty reason"):
        Action(type=ACTION_FAIL, parameters={}).validate()


def test_fail_rejects_blank_reason():
    with pytest.raises(ValueError, match="FAIL requires a nonempty reason"):
        Action(type=ACTION_FAIL, parameters={"reason": "  "}).validate()


def test_fail_accepts_reason():
    Action(type=ACTION_FAIL, parameters={"reason": "app_not_installed"}).validate()


def test_parser_parses_fail_json():
    action = parse_model_output(
        '{"action": "FAIL", "parameters": {"reason": "app_not_installed"}}',
        (1080, 1920),
    )

    assert action.type == ACTION_FAIL
    assert action.parameters == {"reason": "app_not_installed"}


def test_parser_rejects_fail_without_reason():
    with pytest.raises(ParseError):
        parse_model_output('{"action": "FAIL", "parameters": {}}', (1080, 1920))


def test_parser_parses_fail_simple_json_payload():
    action = parse_model_output('FAIL: {"reason": "model_unable"}', (1080, 1920))

    assert action.type == ACTION_FAIL
    assert action.parameters["reason"] == "model_unable"


def test_parser_parses_fail_simple_text_payload():
    action = parse_model_output("FAIL: 无法完成该任务", (1080, 1920))

    assert action.type == ACTION_FAIL
    assert action.parameters["reason"] == "无法完成该任务"


def test_prompt_lists_fail_action():
    prompt = static_system_prompt()
    assert "FAIL" in prompt
    assert '"reason"' in prompt


def _run_fail(reason, tmp_path, task_id):
    class Reasoner:
        def predict(self, instruction, screenshot, history):
            return ActionOutput(
                action=Action(type=ACTION_FAIL, parameters={"reason": reason}),
                screen_summary="当前界面无法继续",
                action_summary="结束任务",
            )

    device = MagicMock()
    device.screenshot.return_value = Image.new("RGB", (100, 200))
    device.ui_context.return_value = ""
    device.current_app.return_value = None

    result = Runner(device, Reasoner(), runs_dir=tmp_path).run(
        Task("打开一个不存在的应用", task_id=task_id)
    )
    return result, device


def test_runner_ends_task_as_failed(tmp_path):
    result, device = _run_fail("页面一直加载失败", tmp_path, "fail-action")

    assert result.completed is False
    assert result.terminal_reason == "model_unable"
    device.click.assert_not_called()
    device.long_press.assert_not_called()
    device.type_text.assert_not_called()
    device.scroll.assert_not_called()
    device.open_app.assert_not_called()
    device.back.assert_not_called()

    trace = tmp_path / "fail-action" / "trace.jsonl"
    rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert rows[0]["action_type"] == ACTION_FAIL
    assert "页面一直加载失败" in " ".join(rows[0]["notes"])


def test_runner_preserves_known_fail_reason(tmp_path):
    result, _ = _run_fail("app_not_installed", tmp_path, "fail-known-reason")

    assert result.completed is False
    assert result.terminal_reason == "app_not_installed"
