"""动作后自适应等待在 Runner 里的接入。

覆盖:默认开启、trace 记录 stable/capped、环境变量兼容回退、
暂停/接管期间立即中断且不再读取设备。
"""

import json
import time

from PIL import Image

from seetouch.core.action import ACTION_CLICK, ACTION_COMPLETE, Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task


SCREEN = (1000, 1000)

STABLE = [
    {"text": "设置", "desc": "", "class": "TextView", "bounds": (0, 0, 10, 10),
     "clickable": True, "package": "com.android.settings"},
]
CHANGING = [
    STABLE,
    STABLE + [{"text": "显示", "desc": "", "class": "TextView",
               "bounds": (0, 40, 10, 50), "clickable": True,
               "package": "com.android.settings"}],
]


class SettleDevice:
    def __init__(self, frames):
        self.frames = list(frames)
        self.calls = 0

    def ui_elements(self):
        frame = self.frames[self.calls % len(self.frames)]
        self.calls += 1
        return [dict(item) for item in frame]

    def screenshot(self):
        return Image.new("RGB", (1080, 1920), (20, 20, 20))

    def screen_size(self):
        return SCREEN

    def ui_context(self):
        return '- text="设置" center=[500,250] flags=click'

    def click(self, x, y):
        pass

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


class FakeControl:
    """只关心模式的最小 ExecutionControl 替身。"""

    def __init__(self):
        self.mode = "running"

    def snapshot(self):
        return (self.mode, 0)

    def checkpoint(self, revision=None):
        return 0

    def sleep(self, seconds):
        if self.mode == "running":
            time.sleep(min(seconds, 0.01))


def _trace_lines(tmp_path, task_id):
    text = (tmp_path / task_id / "trace.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _click_then_complete(tmp_path, task_id, device, **kwargs):
    reasoner = ScriptedReasoner([
        Action(ACTION_CLICK, {"point": [500, 500]}),
        Action(ACTION_COMPLETE, {}),
    ])
    Runner(device, reasoner, runs_dir=tmp_path, **kwargs).run(
        Task("打开设置", task_id=task_id)
    )
    return _trace_lines(tmp_path, task_id)[0]


def test_adaptive_settle_is_default_and_records_stable_note(tmp_path, monkeypatch):
    monkeypatch.delenv("SEETOUCH_ACTION_SETTLE_SECONDS", raising=False)
    monkeypatch.delenv("SEETOUCH_ADAPTIVE_SETTLE", raising=False)

    step = _click_then_complete(tmp_path, "stable", SettleDevice([STABLE]))
    assert any(note.startswith("settle: stable") for note in step["notes"])
    assert 0 < step["phase_timings"]["settle"] < 1.0


def test_changing_screen_is_capped_and_marked(tmp_path, monkeypatch):
    monkeypatch.delenv("SEETOUCH_ACTION_SETTLE_SECONDS", raising=False)
    monkeypatch.delenv("SEETOUCH_ADAPTIVE_SETTLE", raising=False)

    step = _click_then_complete(
        tmp_path, "capped", SettleDevice(CHANGING),
        settle_quiet_seconds=0.05,
        settle_timeout_seconds=0.3,
        settle_poll_seconds=0.02,
    )
    assert any(note.startswith("settle: capped") for note in step["notes"])
    assert step["phase_timings"]["settle"] >= 0.3


def test_explicit_settle_seconds_env_keeps_fixed_wait(tmp_path, monkeypatch):
    monkeypatch.setenv("SEETOUCH_ACTION_SETTLE_SECONDS", "0.05")
    monkeypatch.delenv("SEETOUCH_ADAPTIVE_SETTLE", raising=False)

    runner = Runner(SettleDevice([STABLE]), ScriptedReasoner([]),
                    runs_dir=tmp_path, action_settle_seconds=0.05)
    assert runner.adaptive_settle is False

    step = _click_then_complete(
        tmp_path, "fixed", SettleDevice([STABLE]), action_settle_seconds=0.05
    )
    assert not any(note.startswith("settle:") for note in step["notes"])
    assert step["phase_timings"]["settle"] < 0.3


def test_adaptive_env_overrides_compat_knob(tmp_path, monkeypatch):
    monkeypatch.setenv("SEETOUCH_ACTION_SETTLE_SECONDS", "0.05")
    monkeypatch.setenv("SEETOUCH_ADAPTIVE_SETTLE", "1")
    runner = Runner(SettleDevice([STABLE]), ScriptedReasoner([]), runs_dir=tmp_path)
    assert runner.adaptive_settle is True


def test_adaptive_env_zero_disables_adaptive(tmp_path, monkeypatch):
    monkeypatch.delenv("SEETOUCH_ACTION_SETTLE_SECONDS", raising=False)
    monkeypatch.setenv("SEETOUCH_ADAPTIVE_SETTLE", "0")
    runner = Runner(SettleDevice([STABLE]), ScriptedReasoner([]), runs_dir=tmp_path)
    assert runner.adaptive_settle is False


def test_pause_interrupts_settle_and_stops_device_reads(tmp_path, monkeypatch):
    monkeypatch.delenv("SEETOUCH_ACTION_SETTLE_SECONDS", raising=False)
    monkeypatch.delenv("SEETOUCH_ADAPTIVE_SETTLE", raising=False)

    control = FakeControl()
    device = SettleDevice([STABLE])
    original = device.ui_elements

    def flipping():
        elements = original()
        if device.calls >= 2:
            control.mode = "paused"
        return elements

    device.ui_elements = flipping
    runner = Runner(device, ScriptedReasoner([]), runs_dir=tmp_path,
                    control=control, settle_poll_seconds=0.01)

    outcome = runner._settle_after_action()
    assert outcome is not None and outcome.interrupted is True
    assert device.calls == 2

    # 中断后等待不再继续读取界面树
    time.sleep(0.05)
    assert device.calls == 2


def test_paused_before_settle_reads_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("SEETOUCH_ACTION_SETTLE_SECONDS", raising=False)
    monkeypatch.delenv("SEETOUCH_ADAPTIVE_SETTLE", raising=False)

    control = FakeControl()
    control.mode = "paused"
    device = SettleDevice([STABLE])
    runner = Runner(device, ScriptedReasoner([]), runs_dir=tmp_path, control=control)

    assert runner._settle_after_action() is None
    assert device.calls == 0
