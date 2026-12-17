"""ENTER 动作:模型输出 -> Runner 分派 -> 设备层提交输入(#95)。"""

from unittest.mock import MagicMock

from PIL import Image

from seetouch.core.action import ACTION_COMPLETE, ACTION_ENTER, Action, ActionOutput
from seetouch.core.execution import (
    EFFECT_CHANGED,
    EFFECT_OBSERVED_ACTIONS,
    evaluate_effect,
    unchanged_note,
)
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.reasoning.parser import parse_model_output
from seetouch.reasoning.prompts import static_system_prompt


def test_enter_action_needs_no_parameters():
    Action(type=ACTION_ENTER, parameters={}).validate()


def test_parser_parses_enter_json():
    action = parse_model_output('{"action": "ENTER", "parameters": {}}', (1080, 1920))

    assert action.type == ACTION_ENTER
    assert action.parameters == {}


def test_parser_parses_enter_simple_text():
    action = parse_model_output("ENTER: {}", (1080, 1920))

    assert action.type == ACTION_ENTER


def test_parser_normalizes_submit_alias():
    action = parse_model_output('{"action": "SUBMIT", "parameters": {}}', (1080, 1920))

    assert action.type == ACTION_ENTER


def test_enter_is_effect_observed():
    assert ACTION_ENTER in EFFECT_OBSERVED_ACTIONS


def test_enter_effect_uses_ui_change():
    effect, _ = evaluate_effect(
        Action(type=ACTION_ENTER),
        before_ctx="搜索框: 已输入关键词",
        after_ctx="搜索结果列表",
        before_fg="com.example.app",
        after_fg="com.example.app",
    )

    assert effect == EFFECT_CHANGED


def test_enter_unchanged_note_mentions_focus():
    note = unchanged_note(Action(type=ACTION_ENTER))
    assert "焦点" in note


def test_prompt_lists_enter_action():
    prompt = static_system_prompt()
    assert "ENTER" in prompt
    assert "- ENTER:" in prompt


def test_runner_dispatches_enter(tmp_path):
    outputs = [
        ActionOutput(action=Action(type=ACTION_ENTER, parameters={})),
        ActionOutput(action=Action(type=ACTION_COMPLETE, parameters={})),
    ]

    class Reasoner:
        def predict(self, instruction, screenshot, history):
            return outputs.pop(0)

    device = MagicMock()
    device.screenshot.return_value = Image.new("RGB", (100, 200))
    device.ui_context.return_value = ""
    device.current_app.return_value = None

    result = Runner(device, Reasoner(), runs_dir=tmp_path).run(
        Task("提交搜索", task_id="enter-action")
    )

    assert result.completed is True
    device.press_enter.assert_called_once_with()
    device.type_text.assert_not_called()
    device.click.assert_not_called()
