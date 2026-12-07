"""Runner 集成测试:用 MockDevice + MockReasoner 跑一个完整的多步任务。"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image
import pytest

from seetouch.core.action import (
    ACTION_CLICK,
    ACTION_COMPLETE,
    ACTION_OPEN,
    ACTION_BACK,
    ACTION_TYPE,
    Action,
    ActionOutput,
)
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.guard import Guard


class MockDevice:
    def __init__(self, screen_size=(1080, 2400)):
        self._size = screen_size
        self.actions: list[tuple[str, tuple]] = []
        self._current_app: str | None = None
        self.learned: list[tuple[str, str]] = []

    def screenshot(self) -> Image.Image:
        return Image.new("RGB", self._size, (255, 255, 255))

    def screen_size(self):
        return self._size

    def click(self, x, y):
        self.actions.append(("click", (x, y)))

    def type_text(self, text):
        self.actions.append(("type", (text,)))

    def scroll(self, start, end):
        self.actions.append(("scroll", (start, end)))

    def resolve_app(self, name):
        return "tv.danmaku.bili" if name == "哔哩哔哩" else None

    def open_resolved_app(self, package):
        assert package == "tv.danmaku.bili"
        self.open_app("哔哩哔哩")

    def open_app(self, name):
        self.actions.append(("open", (name,)))

    def go_home(self):
        self.actions.append(("home", ()))

    def back(self):
        self.actions.append(("back", ()))

    def current_app(self) -> str | None:
        return self._current_app

    def learn_app_from_visual(self, request: str, package: str) -> None:
        self.learned.append((request, package))


class MockReasoner:
    def __init__(self, scripted_outputs: list[ActionOutput]):
        self._outputs = list(scripted_outputs)
        self.calls = 0

    def predict(self, instruction, screenshot, history):
        self.calls += 1
        if self._outputs:
            return self._outputs.pop(0)
        return ActionOutput(action=Action(type=ACTION_COMPLETE, parameters={}))


def _make_outputs() -> list[ActionOutput]:
    return [
        ActionOutput(
            action=Action(type=ACTION_OPEN, parameters={"app_name": "哔哩哔哩"}),
            screen_summary="桌面",
            action_summary="启动哔哩哔哩",
        ),
        ActionOutput(
            action=Action(type=ACTION_CLICK, parameters={"point": [500, 100]}),
            screen_summary="B 站首页",
            action_summary="点击搜索",
        ),
        ActionOutput(
            action=Action(type=ACTION_TYPE, parameters={"text": "采莲曲"}),
            screen_summary="搜索框激活",
            action_summary="输入关键词",
        ),
        ActionOutput(
            action=Action(type=ACTION_COMPLETE, parameters={}),
            screen_summary="搜索结果页",
            action_summary="任务完成",
        ),
    ]


def test_runner_executes_back(tmp_path: Path):
    """模型输出 BACK 时,Runner 应调用 device.back()。

    场景:打开 app 后停在错误的子页面,先 BACK 退回再继续。
    """
    device = MockDevice()
    reasoner = MockReasoner([
        ActionOutput(
            action=Action(type=ACTION_BACK, parameters={}),
            screen_summary="停在上次的搜索结果页,不是首页",
            action_summary="返回上一层",
        ),
        ActionOutput(
            action=Action(type=ACTION_CLICK, parameters={"point": [500, 100]}),
            screen_summary="已回到首页",
            action_summary="点击搜索入口",
        ),
        ActionOutput(
            action=Action(type=ACTION_COMPLETE, parameters={}),
            screen_summary="搜索界面",
            action_summary="完成",
        ),
    ])
    runner = Runner(
        device=device,
        reasoner=reasoner,
        guard=Guard(prompt_fn=lambda _msg: False),
        runs_dir=tmp_path,
    )

    result = runner.run(Task(instruction="在 B 站搜索采莲曲"))

    assert result.completed
    types = [a[0] for a in device.actions]
    assert types == ["back", "click"]


def test_runner_completes_normal_task(tmp_path: Path):
    device = MockDevice()
    reasoner = MockReasoner(_make_outputs())
    runner = Runner(
        device=device,
        reasoner=reasoner,
        guard=Guard(prompt_fn=lambda _msg: True),  # Test user explicitly approves the initial OPEN
        runs_dir=tmp_path,
    )

    result = runner.run(Task(instruction="在哔哩哔哩搜索采莲曲"))

    assert result.completed
    assert result.aborted_reason is None
    assert result.total_steps == 4
    assert reasoner.calls == 4

    # 设备实际被调用的动作
    types = [a[0] for a in device.actions]
    assert types == ["open", "click", "type"]

    # trace.jsonl 文件应该存在并有 4 行
    trace_path = Path(result.runs_dir) / "trace.jsonl"
    lines = [ln for ln in trace_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 4

    # summary.json 应该写入
    summary = json.loads((Path(result.runs_dir) / "summary.json").read_text(encoding="utf-8"))
    assert summary["completed"] is True


def test_runner_aborts_on_user_denial(tmp_path: Path):
    device = MockDevice()
    reasoner = MockReasoner([
        ActionOutput(
            action=Action(type=ACTION_CLICK, parameters={"point": [500, 800]}),
            screen_summary="结算页",
            action_summary="点击立即支付",
            risk="high",
        ),
    ])
    runner = Runner(
        device=device,
        reasoner=reasoner,
        guard=Guard(prompt_fn=lambda _msg: False),
        runs_dir=tmp_path,
    )

    result = runner.run(Task(instruction="美团下单并支付一份外卖"))

    assert not result.completed
    assert result.aborted_reason == "user_denied"
    # 用户拒绝,设备不应被点击
    assert device.actions == []


@pytest.mark.parametrize("name", ["极冷门app", "目标app", "地图", "冷门app"])
def test_unresolved_open_requires_manual_handling_not_automatic_fallback(tmp_path, name):
    """#53 replaces unverified visual/candidate launches with explicit manual handling.

    AppLauncher matching/fallback itself remains covered in test_app_launcher;
    Runner must not call it without an approved, resolved target package.
    """
    device = MockDevice()
    reasoner = MockReasoner([ActionOutput(Action(ACTION_OPEN, {"app_name": name}))])
    requests = []
    def manual(data):
        requests.append(data)
        return {"status": "stopped"}
    runner = Runner(device, reasoner, runs_dir=tmp_path, interaction=manual)
    result = runner.run(Task("查看页面"))
    assert result.aborted_reason == "user_stopped"
    assert requests[0]["type"] == "TAKE_OVER"
    assert device.actions == [] and device.learned == []
    assert reasoner.calls == 1
