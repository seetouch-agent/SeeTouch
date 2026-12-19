import pytest

from seetouch.core.popups import splash_countdown_seconds
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.screen import ScreenSafety

from .test_popup_runner import CaptureReasoner, PopupDevice, complete, trace


PACKAGE = "tv.danmaku.bili"
OVERLAY = '- text="" desc="" id="splash_layout" class="FrameLayout" center=[500,500] bounds=[0,0,1080,1920] flags=click'
SKIP = '- text="跳过 3" desc="" id="count_down" class="TextView" center=[862,938] bounds=[824,1747,1038,1854] flags=click'
HOME = '- text="我的" desc="" id="tab_mine" class="TextView" center=[862,938] bounds=[824,1747,1038,1854] flags=click'
SPLASH = "\n".join((HOME, OVERLAY, SKIP))


@pytest.mark.parametrize(("page", "package", "seconds"), [
    (SPLASH, PACKAGE, 3),
    (SPLASH.replace("跳过 3", "跳过1"), PACKAGE, 1),
    (SPLASH, "com.example.player", None),
    (SKIP, PACKAGE, None),
    (SPLASH.replace('id="count_down"', 'id="video_title"'), PACKAGE, None),
    (SPLASH.replace("跳过 3", "如何跳过 3 秒广告"), PACKAGE, None),
    (SPLASH.replace("跳过 3", "跳过"), PACKAGE, None),
    (SPLASH.replace("[0,0,1080,1920]", "[0,0,500,500]"), PACKAGE, None),
    (SPLASH.replace("flags=click", "flags=-"), PACKAGE, None),
])
def test_requires_countdown_control_inside_the_launch_overlay(page, package, seconds):
    assert splash_countdown_seconds(page, package) == seconds


def test_expired_skip_never_taps_the_replacement_tab(tmp_path):
    device = PopupDevice(SPLASH, HOME, app=PACKAGE)
    reasoner = CaptureReasoner([complete()])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)

    def expire(seconds):
        assert seconds == 3.3
        device.show_popup = False

    runner._sleep = expire
    result = runner.run(Task("搜索英伟达", task_id="expired-splash"))
    assert result.completed
    assert device.clicks == []
    assert len(reasoner.instructions) == 1
    assert "tab_mine" in reasoner.instructions[0] and "count_down" not in reasoner.instructions[0]
    first = trace(tmp_path, "expired-splash")[0]["interactions"]
    assert any(e["type"] == "splash_countdown_wait" and e["click_dispatched"] is False for e in first)
    assert all(e["type"] != "model_decision" for e in first)


def test_login_replacing_ad_remains_protected(tmp_path):
    class Device(PopupDevice):
        def screen_safety(self):
            return ScreenSafety("clear") if self.show_popup else ScreenSafety("sensitive", "需要用户在目标应用完成登录")

        def screenshot(self):
            assert self.show_popup
            return super().screenshot()

    device = Device(SPLASH, "", app=PACKAGE)
    reasoner = CaptureReasoner([])
    prompts = []

    def handover(prompt):
        prompts.append(prompt)
        return {"status": "stopped"}

    runner = Runner(device, reasoner, runs_dir=tmp_path, interaction=handover, action_settle_seconds=0)
    runner._sleep = lambda seconds: setattr(device, "show_popup", False)
    runner.run(Task("搜索英伟达", task_id="protected-login"))
    assert any(p["type"] == "TAKE_OVER" and "登录" in p["reason"] for p in prompts)
    assert not device.clicks and not reasoner.instructions


def test_frozen_countdown_is_bounded(tmp_path):
    device = PopupDevice(SPLASH.replace("跳过 3", "跳过 99"), HOME, app=PACKAGE)
    runner = Runner(device, CaptureReasoner([]), runs_dir=tmp_path, action_settle_seconds=0)
    deadlines = []
    runner._sleep = deadlines.append
    result = runner.run(Task("搜索英伟达", task_id="frozen-splash", max_steps=2))
    assert not result.completed
    assert deadlines == [5.0, 5.0] and device.clicks == []


def test_explicit_ad_task_reaches_the_model(tmp_path):
    device = PopupDevice(SPLASH, HOME, app=PACKAGE)
    reasoner = CaptureReasoner([complete()])
    runner = Runner(device, reasoner, runs_dir=tmp_path, action_settle_seconds=0)
    assert runner.run(Task("读出开屏广告内容", task_id="inspect-ad")).completed
    assert "count_down" in reasoner.instructions[0]
