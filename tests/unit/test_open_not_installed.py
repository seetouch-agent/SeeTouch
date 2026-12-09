"""FR-EXE-03：目标应用未安装时向模型明确反馈"未安装"。

合并 main 的安全策略后，OPEN 只派发已确认的目标包；启动失败不再切换候选、
回桌面或视觉兜底。这里验证“确认未安装”的错误仍能让模型看到明确原因。
"""

import json

from PIL import Image

from seetouch.core.action import ACTION_COMPLETE, ACTION_OPEN, Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.base import OpenAppNotFound, OpenAppNotInstalled
from seetouch.reasoning.prompts import build_history_summary
from seetouch.safety.guard import Guard


class FakeDevice:
    def __init__(self, open_error, package="com.tencent.mm"):
        self.open_error = open_error
        self.package = package
        self.opened: list[str] = []
        self.clicks: list[tuple[int, int]] = []
        self.home_calls = 0

    def screenshot(self):
        return Image.new("RGB", (1080, 1920), (20, 20, 20))

    def screen_size(self):
        return (1080, 1920)

    def ui_elements(self):
        return [{"text": "桌面", "bounds": (0, 0, 100, 100), "clickable": True}]

    def ui_context(self):
        return '- text="桌面" center=[50,50] flags=click'

    def resolve_app(self, name):
        return self.package

    def open_resolved_app(self, package):
        self.opened.append(package)
        raise self.open_error

    def open_app(self, name):
        self.opened.append(name)
        raise self.open_error

    def click(self, x, y):
        self.clicks.append((int(x), int(y)))

    def type_text(self, text):
        pass

    def scroll(self, start, end):
        pass

    def back(self):
        pass

    def go_home(self):
        self.home_calls += 1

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
    result = Runner(
        device, reasoner, guard=Guard(prompt_fn=lambda _: True), runs_dir=tmp_path
    ).run(Task("打开微信", task_id="not-installed"))

    assert device.opened == ["com.tencent.mm"]
    assert result.terminal_reason == "app_not_installed"
    assert result.reason_code == "app_not_installed"

    open_step = _trace(tmp_path, "not-installed")[0]
    assert open_step["execution"]["status"] == "failed"
    assert open_step["execution"]["error_code"] == "app_not_installed"
    assert any("未安装" in note for note in open_step["notes"])
    # 下一步历史摘要里能看到明确的“未安装”反馈（真实 Reasoner 用它拼提示词）
    summary = build_history_summary(reasoner.histories[1])
    assert "未安装" in summary
    assert "app_not_installed" in summary


def test_generic_open_failure_does_not_fall_back(tmp_path):
    """目标不可用（非确认未安装）时不回桌面、不切换候选、不视觉兜底。"""
    device = FakeDevice(OpenAppNotFound("某应用", []))
    reasoner = ScriptedReasoner([
        Action(ACTION_OPEN, {"app_name": "某应用"}),
        Action(ACTION_COMPLETE, {"status": "failed", "reason": "app_not_installed"}),
    ])
    Runner(
        device, reasoner, guard=Guard(prompt_fn=lambda _: True), runs_dir=tmp_path
    ).run(Task("打开某应用", task_id="unavailable"))

    step = _trace(tmp_path, "unavailable")[0]
    assert step["execution"]["status"] == "failed"
    assert step["execution"]["error_code"] == "target_app_unavailable"
    assert step["execution"]["dispatched"] is False
    assert len(reasoner.histories) == 1
    assert any("未切换候选" in note for note in step["notes"])
    assert device.home_calls == 0
    assert device.clicks == []
