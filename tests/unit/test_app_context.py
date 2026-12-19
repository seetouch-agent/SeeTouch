"""跨应用上下文:切换识别、桌面映射、显示名反查、摘要截断与访问序列。"""

from seetouch.core.action import ACTION_CLICK, Action
from seetouch.core.app_context import (
    DESKTOP_LABEL,
    MAX_SNAPSHOT_CHARS,
    AppTracker,
    is_desktop_package,
)
from seetouch.harness.context import ContextBudget, compact_history
from seetouch.reasoning.base import StepRecord
from seetouch.reasoning.prompts import build_history_summary


LABELS = {
    "com.android.settings": "设置",
    "com.xingin.xhs": "小红书",
}


def label_for(package):
    return LABELS.get(package)


def test_first_observation_is_not_a_switch():
    tracker = AppTracker(label_for=label_for)

    assert tracker.observe("com.android.settings") is None
    assert tracker.current.label == "设置"
    assert tracker.prompt_note(None) == "当前前台应用：设置（com.android.settings）"


def test_switch_carries_left_screen_summary():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")
    tracker.record_summary("  设置页：\n蓝牙已开启 ")

    switch = tracker.observe("com.xingin.xhs")

    assert switch.before.label == "设置"
    assert switch.after.label == "小红书"
    assert switch.left_summary == "设置页： 蓝牙已开启"


def test_unlabelled_system_component_is_not_a_switch():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")
    tracker.record_summary("设置搜索页")

    # 设置内搜索运行在独立包名里,用户仍停留在设置
    assert tracker.observe("com.google.android.settings.intelligence") is None
    assert tracker.current.package == "com.android.settings"

    switch = tracker.observe("com.miui.home")
    assert switch.before.package == "com.android.settings"
    assert switch.left_summary == "设置搜索页"


def test_unlabelled_app_switch_is_tracked_without_index():
    # 索引整体不可用时不能把所有切换都当成系统界面
    tracker = AppTracker(label_for=lambda package: None)
    tracker.observe("com.example.a")

    switch = tracker.observe("com.example.b")

    assert switch is not None
    assert switch.before.package == "com.example.a"


def test_same_app_is_not_a_switch():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")

    assert tracker.observe("com.android.settings") is None


def test_desktop_packages_are_labelled():
    tracker = AppTracker()
    tracker.observe("com.miui.home")

    assert tracker.current.label == DESKTOP_LABEL
    assert is_desktop_package("com.android.launcher3") is True
    assert is_desktop_package("com.example.launcher") is True
    assert is_desktop_package("com.example.app") is False
    assert is_desktop_package(None) is False


def test_unknown_package_falls_back_to_package_name():
    tracker = AppTracker(label_for=lambda package: None)
    tracker.observe("com.example.unknown")

    assert tracker.current.label == "com.example.unknown"
    # 显示名与包名相同时不重复打印
    assert tracker.prompt_note(None) == "当前前台应用：com.example.unknown"


def test_label_lookup_error_falls_back_to_package_name():
    def boom(package):
        raise RuntimeError("index unavailable")

    tracker = AppTracker(label_for=boom)
    tracker.observe("com.example.app")

    assert tracker.current.label == "com.example.app"


def test_unreadable_foreground_keeps_previous_state():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")

    assert tracker.observe(None) is None
    assert tracker.current.package == "com.android.settings"


def test_summary_is_truncated_for_prompt():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")
    tracker.record_summary("字" * 500)

    switch = tracker.observe("com.xingin.xhs")

    assert len(switch.left_summary) == MAX_SNAPSHOT_CHARS
    assert switch.left_summary.endswith("…")


def test_visited_is_deduped_and_bounded():
    tracker = AppTracker(max_visited=3)
    for package in ("com.a", "com.b", "com.c", "com.d"):
        tracker.observe(package)

    assert [ref.package for ref in tracker.visited] == ["com.b", "com.c", "com.d"]

    tracker.observe("com.b")  # 回到旧应用,移到末尾
    assert [ref.package for ref in tracker.visited] == ["com.c", "com.d", "com.b"]


def test_prompt_note_lists_switch_and_visited_apps():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")
    tracker.record_summary("设置页：蓝牙已开启")
    switch = tracker.observe("com.xingin.xhs")

    note = tracker.prompt_note(switch)

    assert "当前前台应用：小红书（com.xingin.xhs）" in note
    assert "本步已从 设置（com.android.settings） 切换到 小红书（com.xingin.xhs）" in note
    assert "离开 设置 时的界面：设置页：蓝牙已开启" in note
    assert "本次已访问：设置 → 小红书" in note


def test_no_visited_line_for_single_app():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")

    assert "本次已访问" not in tracker.prompt_note(None)


def test_reset_clears_state():
    tracker = AppTracker(label_for=label_for)
    tracker.observe("com.android.settings")
    tracker.record_summary("设置页")

    tracker.reset()

    assert tracker.current is None
    assert tracker.visited == []
    assert tracker.observe("com.xingin.xhs") is None
    assert tracker.prompt_note(None) == "当前前台应用：小红书（com.xingin.xhs）"


def test_history_summary_includes_app_attribution():
    history = [
        StepRecord(step=1, action=Action(type=ACTION_CLICK, parameters={"point": [1, 2]}),
                   app="设置", screen_summary="蓝牙页"),
        StepRecord(step=2, action=Action(type=ACTION_CLICK, parameters={"point": [3, 4]}),
                   app="小红书", screen_summary="首页"),
    ]

    text = build_history_summary(history)

    assert "- 应用: 设置" in text
    assert "- 应用: 小红书" in text


def test_history_summary_omits_empty_app():
    record = StepRecord(step=1, action=Action(type=ACTION_CLICK, parameters={"point": [1, 2]}))

    assert "应用:" not in build_history_summary([record])


def test_compact_history_keeps_app_attribution():
    history = [
        StepRecord(step=1, action=Action(type=ACTION_CLICK, parameters={"point": [1, 2]}),
                   app="设置", screen_summary="蓝牙页"),
    ]

    assert "- 应用: 设置" in compact_history(history).text


def test_compact_history_keeps_app_attribution_when_compressed():
    budget = ContextBudget(max_tokens=1024, reserve_output_tokens=0)
    history = [
        StepRecord(step=i, action=Action(type=ACTION_CLICK, parameters={"point": [1, 2]}),
                   app=f"应用{i}", screen_summary="字" * 200)
        for i in range(1, 11)
    ]

    result = compact_history(history, budget=budget)

    assert result.compressed is True
    assert "- 应用: 应用10" in result.text
