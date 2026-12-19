"""FR-EXE-09：trace 记录本步是否读到界面节点、是否使用节点辅助。"""

import json

from PIL import Image

from seetouch.core.action import ACTION_CLICK, ACTION_COMPLETE, Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task


ELEMENTS = [
    {"text": "深色主题", "bounds": (100, 200, 900, 300), "clickable": True},
]

SCREEN = (1000, 1000)


class FakeDevice:
    def __init__(self, elements):
        self.elements = elements
        self.clicks: list[tuple[int, int]] = []

    def screenshot(self):
        return Image.new("RGB", (1080, 1920), (20, 20, 20))

    def screen_size(self):
        return SCREEN

    def ui_elements(self):
        return list(self.elements)

    def ui_context(self):
        return '- text="深色主题" center=[500,250] flags=click'

    def click(self, x, y):
        self.clicks.append((int(x), int(y)))

    def type_text(self, text):
        pass

    def scroll(self, start, end):
        pass

    def open_app(self, name):
        pass

    def back(self):
        pass

    def current_app(self):
        return "com.android.settings"


class ScriptedReasoner:
    def __init__(self, actions):
        self.actions = list(actions)

    def predict(self, instruction, screenshot, history):
        action = self.actions.pop(0) if self.actions else Action(ACTION_COMPLETE, {})
        return ActionOutput(action=action)


def _trace_lines(tmp_path, task_id):
    text = (tmp_path / task_id / "trace.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_grounded_click_marks_nodes_read_and_assist_used(tmp_path):
    device = FakeDevice(ELEMENTS)
    reasoner = ScriptedReasoner([Action(ACTION_CLICK, {"point": [510, 305]})])
    Runner(device, reasoner, runs_dir=tmp_path).run(Task("打开深色主题", task_id="assist"))

    lines = _trace_lines(tmp_path, "assist")
    click_step = lines[0]
    assert click_step["action_type"] == ACTION_CLICK
    assert click_step["ui_nodes_read"] is True
    assert click_step["node_assist_used"] is True
    assert device.clicks == [(500, 250)]


def test_click_inside_control_still_counts_as_node_assist(tmp_path):
    device = FakeDevice(ELEMENTS)
    reasoner = ScriptedReasoner([Action(ACTION_CLICK, {"point": [520, 260]})])
    Runner(device, reasoner, runs_dir=tmp_path).run(Task("打开深色主题", task_id="inside"))

    click_step = _trace_lines(tmp_path, "inside")[0]
    assert click_step["ui_nodes_read"] is True
    assert click_step["node_assist_used"] is True
    assert device.clicks == [(520, 260)]


def test_no_nodes_marks_both_false(tmp_path):
    device = FakeDevice([])
    reasoner = ScriptedReasoner([Action(ACTION_CLICK, {"point": [510, 305]})])
    Runner(device, reasoner, runs_dir=tmp_path).run(Task("打开设置", task_id="no-nodes"))

    click_step = _trace_lines(tmp_path, "no-nodes")[0]
    assert click_step["ui_nodes_read"] is False
    assert click_step["node_assist_used"] is False
    assert device.clicks == [(510, 305)]


def test_complete_step_does_not_use_node_assist(tmp_path):
    device = FakeDevice(ELEMENTS)
    reasoner = ScriptedReasoner(
        [Action(ACTION_CLICK, {"point": [500, 250]}), Action(ACTION_COMPLETE, {})]
    )
    Runner(device, reasoner, runs_dir=tmp_path).run(Task("打开深色主题", task_id="done"))

    lines = _trace_lines(tmp_path, "done")
    complete_step = lines[-1]
    assert complete_step["action_type"] == ACTION_COMPLETE
    assert complete_step["ui_nodes_read"] is True
    assert complete_step["node_assist_used"] is False
