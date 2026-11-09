"""FR-EXE-03：目标应用未安装时向模型明确反馈"未安装"。"""

import json

from PIL import Image

from seetouch.core.action import ACTION_COMPLETE, ACTION_OPEN, Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.base import OpenAppNotFound, OpenAppNotInstalled
from seetouch.reasoning.prompts import build_history_summary


class FakeDevice:
    def __init__(self, open_error):
        self.open_error = open_error
        self.opened: list[str] = []

    def screenshot(self):
        return Image.new("RGB", (1080, 1920), (20, 20, 20))

    def screen_size(self):
        return (1080, 1920)

    def ui_elements(self):
        return [{"text": "桌面", "bounds": (0, 0, 100, 100), "clickable": True}]

    def ui_context(self):
        return '- text="桌面" center=[50,50] flags=click'

    def click(self, x, y):
        pass

    def type_text(self, text):
        pass

    def scroll(self, start, end):
        pass

    def open_app(self, name):
        self.opened.append(name)
        raise self.open_error

    def back(self):
        pass

    def current_app(self):
        return "com.google.android.apps.nexuslauncher"


class ScriptedReasoner:
    def __init__(self, actions):
        self.actions = list(actions)
        self.instructions: list[str] = []
        self.histories: list[list] = []

    def predict(self, instruction, screenshot, history):
        self.instructions.append(instruction)
        self.histories.append(list(history))
        action = self.actions.pop(0) if self.actions else Action(ACTION_COMPLETE, {})
        return ActionOutput(action=action)


def _trace(tmp_path, task_id):
    text = (tmp_path / task_id / "trace.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_not_installed_feedback_reaches_trace_and_next_prompt(tmp_path):
    device = FakeDevice(OpenAppNotInstalled("微信", "com.tencent.mm"))
    reasoner = ScriptedReasoner([
        Action(ACTION_OPEN, {"app_name": "微信"}),
        Action(ACTION_COMPLETE, {"status": "failed", "reason": "app_not_installed"}),
    ])
    result = Runner(device, reasoner, runs_dir=tmp_path).run(
        Task("打开微信", task_id="not-installed")
    )

    assert device.opened == ["微信"]
    assert result.terminal_reason == "app_not_installed"
    assert result.reason_code == "app_not_installed"

    open_step = _trace(tmp_path, "not-installed")[0]
    assert open_step["execution"]["error_code"] == "open_app_not_installed"
    assert any("未安装" in note for note in open_step["notes"])
    # 下一步历史摘要里能看到明确的“未安装”反馈（真实 Reasoner 用它拼提示词）
    summary = build_history_summary(reasoner.histories[1])
    assert "未安装" in summary
    assert "app_not_installed" in summary


def test_not_found_without_candidates_mentions_not_installed(tmp_path):
    device = FakeDevice(OpenAppNotFound("某应用", []))
    reasoner = ScriptedReasoner([Action(ACTION_OPEN, {"app_name": "某应用"})])
    Runner(device, reasoner, runs_dir=tmp_path).run(Task("打开某应用", task_id="uncertain"))

    step = _trace(tmp_path, "uncertain")[0]
    assert step["execution"]["error_code"] == "open_app_not_found"
    assert any("可能未安装" in note for note in step["notes"])
    assert "app_not_installed" in build_history_summary(reasoner.histories[1])
