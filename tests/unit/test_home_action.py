"""HOME 动作:模型输出 -> Runner 分派 -> 设备层回桌面。"""

from unittest.mock import MagicMock

from PIL import Image

from seetouch.core.action import ACTION_COMPLETE, ACTION_HOME, Action, ActionOutput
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


def test_home_action_needs_no_parameters():
    Action(type=ACTION_HOME, parameters={}).validate()


def test_parser_parses_home_json():
    action = parse_model_output('{"action": "HOME", "parameters": {}}', (1080, 1920))

    assert action.type == ACTION_HOME
    assert action.parameters == {}


def test_parser_parses_home_simple_text():
    action = parse_model_output("HOME: {}", (1080, 1920))

    assert action.type == ACTION_HOME


def test_home_is_effect_observed():
    assert ACTION_HOME in EFFECT_OBSERVED_ACTIONS


def test_home_effect_uses_ui_change():
    effect, _ = evaluate_effect(
        Action(type=ACTION_HOME),
        before_ctx="应用首页",
        after_ctx="系统桌面",
        before_fg="com.example.app",
        after_fg="com.android.launcher3",
    )

    assert effect == EFFECT_CHANGED


def test_home_unchanged_note_mentions_desktop():
    assert "桌面" in unchanged_note(Action(type=ACTION_HOME))


def test_prompt_lists_home_action():
    assert "HOME" in static_system_prompt()


def test_runner_dispatches_home(tmp_path):
    outputs = [
        ActionOutput(action=Action(type=ACTION_HOME, parameters={})),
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
        Task("回到桌面", task_id="home-action")
    )

    assert result.completed is True
    device.go_home.assert_called_once_with()
    device.back.assert_not_called()
    device.click.assert_not_called()
