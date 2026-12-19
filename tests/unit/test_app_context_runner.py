"""Runner 跨应用上下文:切换提示、历史归属、交互记录与开关。"""

import json

from PIL import Image

from seetouch.core.action import (
    ACTION_COMPLETE,
    ACTION_OPEN,
    Action,
    ActionOutput,
)
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.guard import Guard


LABELS = {
    "com.android.settings": "设置",
    "com.xingin.xhs": "小红书",
}


class CrossAppDevice:
    def __init__(self, app="com.android.settings"):
        self.app = app
        self.opened = []

    def screenshot(self):
        return Image.new("RGB", (100, 200))

    def screen_size(self):
        return (1000, 2000)

    def ui_context(self):
        return ""

    def current_app(self):
        return self.app

    def app_label(self, package):
        return LABELS.get(package)

    def click(self, x, y):
        pass

    def long_press(self, x, y):
        pass

    def type_text(self, text):
        pass

    def scroll(self, start, end):
        pass

    def back(self):
        pass

    def resolve_app(self, name):
        return next((pkg for pkg, label in LABELS.items() if label == name), None)

    def open_resolved_app(self, package):
        self.open_app(LABELS[package])

    def open_app(self, name):
        self.opened.append(name)
        if name == "小红书":
            self.app = "com.xingin.xhs"

    def go_home(self):
        self.app = "com.miui.home"

    def learn_app_from_visual(self, request, package):
        pass


class ScriptedReasoner:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.instructions = []

    def predict(self, instruction, screenshot, history):
        self.instructions.append(instruction)
        return self.outputs.pop(0)


def open_app(name, summary=""):
    return ActionOutput(
        action=Action(type=ACTION_OPEN, parameters={"app_name": name}),
        screen_summary=summary,
    )


def complete(summary=""):
    return ActionOutput(
        action=Action(type=ACTION_COMPLETE, parameters={}),
        screen_summary=summary,
    )


def trace(tmp_path, task_id):
    path = tmp_path / task_id / "trace.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def run_cross_app(tmp_path, task_id, **kwargs):
    device = CrossAppDevice()
    reasoner = ScriptedReasoner([
        open_app("小红书", summary="设置页：蓝牙已开启"),
        complete(summary="小红书首页"),
    ])
    runner = Runner(device, reasoner, guard=Guard(request_fn=lambda _: {"approved": True}), runs_dir=tmp_path, action_settle_seconds=0, **kwargs)
    result = runner.run(Task("打开小红书", task_id=task_id))
    return device, reasoner, runner, result


def test_switch_note_is_injected_into_next_prompt(tmp_path):
    _, reasoner, _, result = run_cross_app(tmp_path, "cross-app")

    assert result.completed is True
    first, second = reasoner.instructions
    assert "当前前台应用：设置（com.android.settings）" in first
    assert "当前前台应用：小红书（com.xingin.xhs）" in second
    assert "本步已从 设置（com.android.settings） 切换到 小红书（com.xingin.xhs）" in second
    assert "离开 设置 时的界面：设置页：蓝牙已开启" in second


def test_first_search_video_carries_card_membership_and_refuses_the_wrong_note_title(tmp_path):
    from seetouch.harness.video_results import VideoResults

    nested, live, first = "《游戏》介绍", "直播间标题", '【测评】A  与 "B"'
    canonical = '【完整测评】A  与 "B"'
    class Device(CrossAppDevice):
        written = ""
        detail = False

        def ui_elements(self):
            if self.app == "tv.danmaku.bili":
                if self.detail:
                    return [{"resource": "title", "class": "TextView", "text": canonical, "package": self.app,
                             "result_role": "detail", "result_title": canonical, "result_list_start": False,
                             "bounds": (20, 120, 500, 200)}]
                return [{"resource": "search_edit", "text": "关键词", "bounds": (30, 20, 400, 60)}] + [
                        {"resource": "title", "class": "TextView", "package": self.app, "text": text,
                         "result_role": role, "result_title": text, "result_list_start": role == "video",
                         "bounds": (20, y, 400, y+40)}
                        for y, role, text in [(110, "nested", nested), (240, "live", live), (350, "video", first)]]
            return [{"resource": "EnterTitle", "class": "EditText", "focused": True, "editable": True,
                     "text": self.written, "bounds": (20, 60, 900, 120)}]

        def resolve_app(self, name):
            return "com.omgodse.notally"

        def click(self, x, y):
            self.detail = True

        def open_resolved_app(self, package):
            self.app = package

        def type_text(self, text):
            self.written = text

        def focused_text(self):
            return self.written

    device = Device("tv.danmaku.bili")
    outputs = [ActionOutput(action=Action("CLICK", {"point": [500, 200]})),
               open_app("Notally", summary="第一个是嵌在卡内的游戏视频"),
               ActionOutput(action=Action("TYPE", {"text": nested})),
               ActionOutput(action=Action("TYPE", {"text": canonical})), complete()]
    reasoner = ScriptedReasoner(outputs)
    runner = Runner(device, reasoner, guard=Guard(request_fn=lambda _: {"approved": True}),
                    runs_dir=tmp_path, action_settle_seconds=0)
    goal = "搜索‘关键词’，把搜索结果里第一条独立视频的完整标题保存到笔记"
    runner.run(Task(goal, task_id="video-source"))
    assert device.written == canonical
    rows = trace(tmp_path, "video-source")
    assert device.detail and rows[2]["action_type"] == "WAIT" and rows[3]["action_type"] == "TYPE"
    events = [e for row in rows for e in row["interactions"]]
    assert [e["dispatched"] for e in events if e["type"] == "source_title_mismatch"] == [False]
    evidence = VideoResults.restore(next(e for e in events if e["type"] == "video_result_observation"))
    assert evidence.first == first
    assert [e["list_title"] for e in events if e["type"] == "ranked_video_open"] == [first]
    assert [e["title"] for e in events if e["type"] == "ranked_video_detail"] == [canonical]
    assert evidence.describe() in reasoner.instructions[2]
    assert not evidence.conflicts_with_copy("把账号卡里的第一个视频的完整标题保存到笔记", nested)
    assert not evidence.conflicts_with_copy(goal, first)
    assert evidence.conflicts_with_copy(goal, first + "。")
    assert evidence.conflicts_with_copy("把第一条独立视频的完整标题保存到 Notally 的一条新笔记里。", "第二条独立视频")
    assert not evidence.conflicts_with_copy(goal + "，用英文标题", "Translated Title")
    assert not VideoResults(evidence.cards).conflicts_with_copy(goal, live)


def test_steps_record_app_and_trace(tmp_path):
    _, _, runner, _ = run_cross_app(tmp_path, "cross-trace")

    assert [rec.app for rec in runner.session.history] == ["设置", "小红书"]
    lines = trace(tmp_path, "cross-trace")
    assert [line["app"] for line in lines] == ["设置", "小红书"]


def test_switch_is_recorded_as_interaction(tmp_path):
    run_cross_app(tmp_path, "cross-event")

    lines = trace(tmp_path, "cross-event")
    assert not any(event.get("type") == "app_switch" for event in lines[0]["interactions"])
    switches = [event for event in lines[1]["interactions"]
                if event.get("type") == "app_switch"]
    assert len(switches) == 1
    assert switches[0]["from"] == "com.android.settings"
    assert switches[0]["to"] == "com.xingin.xhs"
    assert switches[0]["left_screen_summary"] == "设置页：蓝牙已开启"


def test_tracking_can_be_disabled(tmp_path):
    _, reasoner, runner, _ = run_cross_app(tmp_path, "cross-off", track_apps=False)

    assert "当前前台应用" not in reasoner.instructions[1]
    assert all(rec.app == "" for rec in runner.session.history)
    assert not any(
        event.get("type") == "app_switch"
        for line in trace(tmp_path, "cross-off") for event in line["interactions"]
    )


def test_desktop_is_described_as_desktop(tmp_path):
    device = CrossAppDevice(app="com.miui.home")
    reasoner = ScriptedReasoner([complete()])
    runner = Runner(device, reasoner, guard=Guard(request_fn=lambda _: {"approved": True}), runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("打开设置", task_id="cross-desktop"))

    assert "当前前台应用：桌面（com.miui.home）" in reasoner.instructions[0]


def test_unknown_app_falls_back_to_package_name(tmp_path):
    device = CrossAppDevice(app="com.example.unknown")
    reasoner = ScriptedReasoner([complete()])
    runner = Runner(device, reasoner, guard=Guard(request_fn=lambda _: {"approved": True}), runs_dir=tmp_path, action_settle_seconds=0)

    runner.run(Task("打开设置", task_id="cross-unknown"))

    assert "当前前台应用：com.example.unknown" in reasoner.instructions[0]
