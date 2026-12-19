"""界面稳定等待(FR-EXE-01 第⑤步)的单元测试。

参照 Android UiDevice.waitForIdle / Appium idle 等待的语义:
连续 quiet 秒没有变化即视为稳定,超时上限兜底。
"""

import pytest

from seetouch.harness.settle import (
    SettleOutcome,
    settle_note,
    signature_from_elements,
    wait_until_stable,
)


ELEMENTS_A = [
    {"text": "设置", "desc": "", "class": "TextView", "bounds": (0, 0, 10, 10), "clickable": True, "package": "p"},
    {"text": "显示", "desc": "", "class": "TextView", "bounds": (0, 20, 10, 30), "clickable": True, "package": "p"},
]
ELEMENTS_B = [
    {"text": "设置", "desc": "", "class": "TextView", "bounds": (0, 0, 10, 10), "clickable": True, "package": "p"},
    {"text": "显示", "desc": "", "class": "TextView", "bounds": (0, 40, 10, 50), "clickable": True, "package": "p"},
]


class Clock:
    """假时钟,避免测试真的等待。"""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class NodeDevice:
    def __init__(self, frames):
        self.frames = list(frames)
        self.calls = 0

    def ui_elements(self):
        frame = self.frames[self.calls % len(self.frames)]
        self.calls += 1
        return frame

    def screenshot(self):
        raise AssertionError("有节点时不应退回截图")




class BlindDevice:
    def ui_elements(self):
        raise RuntimeError("no nodes")

    def screenshot(self):
        raise RuntimeError("no screenshot")


def test_signature_stable_for_same_elements():
    assert signature_from_elements(ELEMENTS_A) == signature_from_elements(list(ELEMENTS_A))


def test_signature_changes_with_bounds():
    assert signature_from_elements(ELEMENTS_A) != signature_from_elements(ELEMENTS_B)


def test_wait_returns_stable_after_quiet_window():
    clock = Clock()
    device = NodeDevice([ELEMENTS_A])
    outcome = wait_until_stable(device, quiet=0.45, timeout=3.0, poll=0.15,
                                sleep=clock.sleep, monotonic=clock.monotonic)
    assert isinstance(outcome, SettleOutcome)
    assert outcome.stable is True
    assert outcome.mode == "ui"
    # 至少等待 quiet 窗口,而不是立刻返回
    assert outcome.elapsed >= 0.45
    assert outcome.elapsed < 1.0


def test_wait_times_out_when_screen_keeps_changing():
    clock = Clock()
    device = NodeDevice([ELEMENTS_A, ELEMENTS_B])
    outcome = wait_until_stable(device, quiet=0.45, timeout=1.0, poll=0.15,
                                sleep=clock.sleep, monotonic=clock.monotonic)
    assert outcome.stable is False
    assert outcome.capped is True
    assert outcome.elapsed == pytest.approx(1.0, abs=0.2)


def test_wait_reports_none_when_nodes_empty():
    clock = Clock()
    outcome = wait_until_stable(NodeDevice([[]]), quiet=0.3, timeout=1.0, poll=0.15,
                                sleep=clock.sleep, monotonic=clock.monotonic)
    assert outcome.mode == "none"
    assert outcome.stable is False


def test_wait_reports_unsupported_when_nothing_works():
    clock = Clock()
    outcome = wait_until_stable(BlindDevice(), quiet=0.3, timeout=1.0, poll=0.15,
                                sleep=clock.sleep, monotonic=clock.monotonic)
    assert outcome.mode == "none"
    assert outcome.stable is False


def test_settle_note_is_trace_friendly():
    note = settle_note(SettleOutcome(stable=True, elapsed=0.62, polls=5, mode="ui", capped=False))
    assert "stable" in note and "0.62" in note and "polls=5" in note
    assert settle_note(None) == "settle: fixed"


def test_invalid_arguments_rejected():
    with pytest.raises(ValueError):
        wait_until_stable(NodeDevice([ELEMENTS_A]), timeout=0)
    with pytest.raises(ValueError):
        wait_until_stable(NodeDevice([ELEMENTS_A]), poll=0)


def test_wait_stops_immediately_when_interrupted():
    clock = Clock()
    device = NodeDevice([ELEMENTS_A])

    def interrupted():
        return device.calls >= 4

    outcome = wait_until_stable(device, quiet=0.45, timeout=3.0, poll=0.15,
                                sleep=clock.sleep, monotonic=clock.monotonic,
                                interrupted=interrupted)
    assert outcome.interrupted is True
    assert outcome.stable is False
    assert device.calls == 4
    # 中断后不再采样:再推进时钟也不会读到设备
    clock.sleep(1.0)
    assert device.calls == 4


def test_wait_interrupted_before_first_sample_skips_device():
    clock = Clock()
    device = NodeDevice([ELEMENTS_A])
    outcome = wait_until_stable(device, sleep=clock.sleep, monotonic=clock.monotonic,
                                interrupted=lambda: True)
    assert outcome.interrupted is True
    assert outcome.polls == 0
    assert device.calls == 0


def test_settle_note_marks_interrupted():
    note = settle_note(
        SettleOutcome(stable=False, elapsed=0.3, polls=3, mode="ui",
                      capped=False, interrupted=True)
    )
    assert note.startswith("settle: interrupted")
    assert "0.30" in note and "polls=3" in note
