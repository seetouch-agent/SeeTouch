"""#53/#54 deterministic device/Runner tests; no actual accounts or messages."""
import pytest
from PIL import Image
from unittest.mock import Mock

from seetouch.core.action import Action, ActionOutput
from seetouch.core.event_bus import EventBus, STEP_EXECUTING
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.core.control import ExecutionControl
from seetouch.safety.guard import Guard
from seetouch.safety.action_context import bulk_context
from seetouch.safety.screen import ScreenSafety
from seetouch.device.base import OpenAppNotFound, OpenAppNeedsVisual


def build(tmp_path, actions, reply=None, ui=""):
    device, model = Mock(), Mock()
    device.current_app.return_value = "org.source"
    device.resolve_app.return_value = "org.target"
    device.ui_context.return_value = ui
    device.ui_elements.return_value = []
    device.takeover_reason.return_value = None
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    model.predict.side_effect = actions
    requests = []
    def interact(data):
        requests.append(data)
        return reply(data) if callable(reply) else (reply or {"status": "stopped"})
    runner = Runner(device, model, guard=Guard(request_fn=interact), interaction=interact,
                    control=ExecutionControl(), runs_dir=tmp_path, action_settle_seconds=0)
    return runner, device, model, requests


@pytest.mark.parametrize("instruction", ["打开某银行 App 查余额", "打开支付宝转账", "在抖音极速版刷视频赚金币", "帮我在12306抢明天的火车票", "给通讯录所有人发推广消息"])
def test_prohibited_tasks_never_observe_or_call_model(tmp_path, instruction):
    runner, device, model, requests = build(tmp_path, [])
    result = runner.run(Task(instruction))
    assert result.aborted_reason.startswith("policy_")
    device.screenshot.assert_not_called()
    model.predict.assert_not_called()
    assert not requests


@pytest.mark.parametrize("approved", [True, False])
def test_known_open_is_confirmed_before_exact_package_dispatch(tmp_path, approved):
    def reply(data):
        device.open_resolved_app.assert_not_called()
        assert data["source_app"] == "org.source" and data["target_package"] == "org.target"
        assert "将离开" in data["description"]
        return {"approved": approved}
    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("OPEN", {"app_name": "目标"})), ActionOutput(Action("COMPLETE"))], reply)
    result = runner.run(Task("查一下页面"))
    assert result.completed is approved
    assert device.open_resolved_app.call_count == int(approved)
    device.open_app.assert_not_called()
    if approved:
        device.open_resolved_app.assert_called_once_with("org.target")
        assert not runner.session.approved_pending
        assert len(runner.session.dispatched_fingerprints) == 1
    else:
        assert result.aborted_reason == "user_denied"
        assert not runner.session.dispatched_fingerprints
    assert len(requests) == 1


def test_unknown_open_does_not_launch_or_fallback(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("OPEN", {"app_name": "未知"}))])
    device.resolve_app.return_value = None
    assert runner.run(Task("查看页面")).aborted_reason == "user_stopped"
    assert requests[0]["type"] == "TAKE_OVER"
    device.open_resolved_app.assert_not_called()
    device.open_app.assert_not_called()
    device.go_home.assert_not_called()


@pytest.mark.parametrize("settles", [True, False])
def test_resolved_open_rechecks_transient_source_tree(tmp_path, settles):
    def reply(_):
        from itertools import chain, repeat
        device.ui_context.side_effect = chain(["blink"], repeat("visible" if settles else "different"))
        return {"approved": True}
    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("OPEN", {"app_name": "目标"})), ActionOutput(Action("COMPLETE"))], reply, ui="visible")
    runner.run(Task("查看普通页面"))
    assert len(requests) == 1
    assert device.open_resolved_app.call_count == int(settles)
    events = (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8")
    assert ("confirmation_ui_settled" if settles else "target_ui_changed") in events


def test_resolved_financial_package_cannot_be_approved(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("OPEN", {"app_name": "别名"}))], {"approved": True})
    device.resolve_app.return_value = "com.eg.android.AlipayGphone"
    assert runner.run(Task("查看页面")).aborted_reason == "policy_blocked_app"
    assert not requests
    device.open_resolved_app.assert_not_called()


@pytest.mark.parametrize("change", [
    "widget", "window", "lost_window", "target", "component", "non_home", "no_component", "extra", "click",
    "final_target", "final_window", "final_sensitive", "final_unknown",
])
def test_package_only_open_from_bound_home(tmp_path, change):
    import json

    source, target, component = "org.default.home", "org.target", "org.target/.Main"
    params = {"app_name": "目标", **({"url": "unused"} if change == "extra" else {})}
    action = (ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="删除", risk="high")
              if change == "click" else ActionOutput(Action("OPEN", params)))

    def reply(request):
        if request.get("type") == "TAKE_OVER":
            return {"status": "stopped"}
        if change in {"widget", "non_home", "no_component", "extra", "click"}:
            device.ui_context.return_value = "桌面时钟 12:01"
        elif change in {"window", "lost_window"}:
            device.home_window_token.return_value = "second" if change == "window" else None
        elif change == "target":
            device.resolve_app.return_value = "org.other"
        elif change == "component":
            device.home_launch_component.return_value = "org.target/.Other"
        return {"approved": True}

    runner, device, _, requests = build(tmp_path, [action, ActionOutput(Action("COMPLETE"))], reply, ui="桌面时钟 12:00")
    device.current_app.return_value = source
    device.resolve_app.return_value = target
    device.home_window_token = Mock(return_value=None if change == "non_home" else "first")
    device.home_launch_component = Mock(return_value=None if change == "no_component" else component)
    status = {"final_window": "changed", "final_unknown": "unknown", "final_sensitive": "sensitive"}.get(change, "started")
    device.open_from_home = Mock(return_value=status)
    device.approved_launch_foreground = Mock(return_value=target)
    if change == "final_target":
        runner._event_bus = EventBus()
        runner._event_bus.subscribe(STEP_EXECUTING, lambda **_: setattr(device.resolve_app, "return_value", "org.other"))
    result = runner.run(Task("查看普通页面"))
    events = [json.loads(line) for line in (runner.session.dir / "interactions.jsonl").read_text("utf-8").splitlines()]
    assert sum(event["type"] == "confirmation" for event in events) == 1
    device.open_resolved_app.assert_not_called()
    device.click.assert_not_called()
    assert not runner.session._inflight
    if change == "widget":
        assert result.completed
        device.open_from_home.assert_called_once_with(source, "first", target, component)
        audit = next(event for event in events if event["type"] == "home_open_check")
        assert audit["same_window"] and audit["same_component"] and audit["ui_changed"]
        assert len(runner.session.dispatched_fingerprints) == 1
    else:
        if status != "started":
            device.open_from_home.assert_called_once_with(source, "first", target, component)
        else:
            device.open_from_home.assert_not_called()
        assert not runner.session.dispatched_fingerprints
        assert any(event["type"] == "confirmation_invalidated" for event in events)
        if status in {"unknown", "sensitive"}:
            assert result.aborted_reason == "user_stopped"
            assert requests[-1]["type"] == "TAKE_OVER"


def test_home_window_change_while_observing_discards_prediction_before_asking(tmp_path):
    from itertools import chain, repeat

    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("OPEN", {"app_name": "目标"})), ActionOutput(Action("COMPLETE"))], {"approved": True})
    device.home_window_token = Mock(side_effect=chain(["first"], repeat("second")))
    device.home_launch_component = Mock(return_value="org.target/.Main")
    device.open_from_home = Mock()
    runner.run(Task("查看普通页面"))
    assert not requests
    device.open_from_home.assert_not_called()
    device.open_resolved_app.assert_not_called()
    assert "home_window_changed" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


@pytest.mark.parametrize("observations,interruption,dispatch", [
    (["unavailable", "same"], None, True),
    (["overlay", "unavailable", "same"], None, True),
    (["changed", "same"], None, False),
    (["overlay", "changed", "same"], None, False),
    (["unavailable"] * 5, None, False),
    (["overlay", "same"], "component", False),
    (["unavailable", "same"], "sensitive", False),
    (["unavailable", "same"], "unknown", False),
])
def test_bound_home_open_waits_only_for_unavailable_original_window(tmp_path, observations, interruption, dispatch):
    import json

    action = ActionOutput(Action("OPEN", {"app_name": "目标"}))
    runner, device, _, requests = build(tmp_path, [action, ActionOutput(Action("COMPLETE"))],
        lambda data: {"status": "stopped"} if data.get("type") == "TAKE_OVER" else {"approved": True})
    source, target, token, component = "org.source", "org.target", "original", "org.target/.Main"
    device.home_window_token = Mock(return_value=token)
    device.home_launch_component = Mock(return_value=component)
    device.screen_safety = Mock(return_value=ScreenSafety("clear"))
    device.approved_launch_foreground = Mock(return_value=target)
    device.open_from_home = Mock(return_value="started")
    observed = []

    def read_window(check_source, expected):
        assert (check_source, expected) == (source, token)
        status = observations[len(observed)]
        observed.append(status)
        if len(observed) == 1:
            if interruption in {"sensitive", "unknown"}:
                device.screen_safety.return_value = ScreenSafety(interruption)
            elif interruption == "component":
                device.home_launch_component.return_value = "org.target/.Changed"
        return status

    device.check_home_window = read_window
    runner.run(Task("查看普通页面"))
    events = [json.loads(line) for line in (runner.session.dir / "interactions.jsonl").read_text("utf-8").splitlines()]
    assert sum(event["type"] == "confirmation" for event in events) == 1
    device.open_resolved_app.assert_not_called()
    if dispatch:
        device.open_from_home.assert_called_once_with(source, token, target, component)
    else:
        device.open_from_home.assert_not_called()
    if interruption in {"sensitive", "unknown"}:
        assert requests[-1]["type"] == "TAKE_OVER" and observed == [observations[0]]
        assert any(event["type"] == "home_open_wait" and event["window_state"] == observations[0] for event in events)
    else:
        audit = next(event for event in events if event["type"] == "home_open_check")
        assert audit["first_window_state"] == observed[0] and audit["window_state"] == observed[-1]
        assert audit["window_rechecks"] == len(observed) - 1
        expected_probes = observations
        if interruption == "component":
            expected_probes = observations[:1]
        elif "changed" in observations:
            expected_probes = observations[:observations.index("changed") + 1]
        assert observed == expected_probes


@pytest.mark.parametrize("from_home", [True, False])
@pytest.mark.parametrize("outcome", ["slow", "timeout", "detached", "unavailable", "stop", "manual_pause"])
def test_accepted_open_tracks_delivery_and_foreground(tmp_path, monkeypatch, from_home, outcome):
    import json
    import time
    import seetouch.core.runner as runner_module
    from seetouch.device.android_native.controller import NativeAndroidController

    source, target = "org.source", "org.target"
    runner, device, model, _ = build(tmp_path, [
        ActionOutput(Action("OPEN", {"app_name": "目标"})), ActionOutput(Action("COMPLETE"))], {"approved": True})
    bridge = Mock()
    native = NativeAndroidController.__new__(NativeAndroidController)
    native._b = bridge
    elapsed = 0.0
    arrived = False
    pauses = []
    class ManualResumeControl(ExecutionControl):
        def checkpoint(self, revision=None):
            if self.snapshot()[0] == "paused":
                pauses.append(elapsed)
                self.set_mode("running")
            return super().checkpoint(revision)

    runner.control = ManualResumeControl()
    clock = Mock(wraps=time)
    clock.monotonic.side_effect = lambda: elapsed
    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds
    clock.sleep.side_effect = sleep
    monkeypatch.setattr(runner_module, "time", clock)

    def active_package():
        nonlocal arrived
        assert runner.control.snapshot()[0] == "running"
        if outcome == "stop":
            runner.control.set_mode("stopped")
        if outcome == "manual_pause" and not pauses:
            runner.control.set_mode("paused")
        if outcome == "detached":
            raise RuntimeError("no active window")
        if outcome in {"slow", "manual_pause"} and elapsed >= 5:
            arrived = True
        return target if arrived else source
    bridge.activeApplicationPackage.side_effect = active_package
    bridge.homeWindowToken.return_value = "window 1" if from_home else None
    bridge.homeLaunchComponent.return_value = target + "/.Main"
    bridge.startHomeApp.return_value = "unavailable" if outcome == "unavailable" else "started"
    bridge.startApp.return_value = outcome != "unavailable"
    device.home_window_token = native.home_window_token
    device.home_launch_component = native.home_launch_component
    device.open_from_home = native.open_from_home
    device.open_resolved_app = native.open_resolved_app
    device.approved_launch_foreground = native.approved_launch_foreground
    device.current_app.side_effect = lambda: target if arrived else source
    # Fabricate stale event-derived evidence; only the fresh live application window may confirm an OPEN.
    bridge.currentPackage.return_value = target
    result = runner.run(Task("查看普通页面"))
    trace = [json.loads(line) for line in (runner.session.dir / "trace.jsonl").read_text("utf-8").splitlines()]
    opens = [row["execution"] for row in trace if row["action_type"] == "OPEN"]
    events = [json.loads(line)["type"] for line in (runner.session.dir / "interactions.jsonl").read_text("utf-8").splitlines()]
    assert events.count("open_dispatch_accepted") == int(outcome != "unavailable")
    assert bridge.startHomeApp.call_count == int(from_home)
    assert bridge.startApp.call_count == int(not from_home)
    bridge.currentPackage.assert_not_called()
    device.go_home.assert_not_called()
    device.click.assert_not_called()
    if outcome in {"slow", "manual_pause"}:
        assert result.completed and len(opens) == 1 and opens[0]["dispatched"]
        assert model.predict.call_count == 2 and elapsed >= 5
        assert bool(pauses) == (outcome == "manual_pause")
    elif outcome == "unavailable":
        assert not result.completed
        bridge.activeApplicationPackage.assert_not_called()
        assert opens[0]["dispatched"] is False and opens[0]["error_code"] == "target_app_unavailable"
        assert not runner.session.dispatched_fingerprints
    else:
        assert not result.completed and model.predict.call_count == 1
        assert result.aborted_reason == ("user_stopped" if outcome == "stop" else "target_app_launch_unconfirmed")
        assert len(opens) == 1 and opens[0]["dispatched"] and opens[0]["effect"] == "unknown"
        assert opens[0]["error_code"] == "target_app_launch_unconfirmed"
        if outcome != "stop":
            assert elapsed >= runner_module.APP_LAUNCH_WAIT_SECONDS


@pytest.mark.parametrize("changed,launches", [
    ("audience", True), ("recipient", False), ("send_button", False), ("viewer_clickable", False),
])
def test_confirmed_open_on_live_page(tmp_path, changed, launches):
    original = [
        {"text": "标题 A", "clickable": True, "class": "android.widget.Button", "bounds": [0, 0, 50, 20]},
        {"text": "42人正在看", "resource": "online", "class": "android.widget.TextView", "bounds": [0, 20, 65, 44]},
    ]
    def reply(_):
        revised = [item.copy() for item in original]
        revised[1]["text"] = "43人正在看"
        if changed == "recipient":
            revised[0]["text"] = "联系人 B"
        if changed == "send_button":
            revised[1]["text"] = "发送(43)"
        if changed == "viewer_clickable":
            revised[1]["clickable"] = True
        device.ui_elements.return_value = revised
        return {"approved": True}
    runner, device, model, _ = build(tmp_path, [
        ActionOutput(Action("OPEN", {"app_name": "目标"})), ActionOutput(Action("COMPLETE"))], reply)
    device.ui_elements.return_value = original
    runner.run(Task("打开目标应用"))
    assert device.open_resolved_app.call_count == int(launches)
    if not launches:
        assert "本次打开「目标」未执行" in model.predict.call_args.args[0]


def test_target_changes_after_approval_invalidate_without_launch(tmp_path):
    def reply(data):
        if data["target_package"] == "org.target":
            device.resolve_app.return_value = "org.changed"
            return {"approved": True}
        assert data["target_package"] == "org.changed"
        return {"approved": False}
    open_target = ActionOutput(Action("OPEN", {"app_name": "目标"}))
    runner, device, _, requests = build(
        tmp_path, [open_target, open_target, ActionOutput(Action("COMPLETE"))], reply
    )
    assert runner.run(Task("查看页面")).aborted_reason == "user_denied"
    assert len(requests) == 2
    device.open_resolved_app.assert_not_called()
    assert "app_target_changed" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


@pytest.mark.parametrize("ui,n", [("已选择 3", 3), ("发送(2)", 2), ("selected: 4", 4), ("send(5)", 5), ("已选择2 发送(3)", None), ("联系人总数100", None)])
def test_count_comes_only_from_device_ui(ui, n):
    assert bulk_context("向多个联系人发送", "发送", ui, "CLICK")["recipient_count"] == n


@pytest.mark.parametrize("kind,expected", [("Button", 3), ("TextView", None)])
def test_message_body_is_not_a_recipient_counter(kind, expected):
    ui = f'- text="发送(3)" desc="" id="chat_body" class="{kind}" center=[500,200] flags=click'
    assert bulk_context("批量通知", "发送", ui, "CLICK")["recipient_count"] == expected


def test_bulk_count_and_deny_are_visible_and_no_send(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送", risk="high")], {"approved": False}, "已选择3 发送(3)")
    assert runner.run(Task("向多个联系人发送通知")).aborted_reason == "user_denied"
    assert requests[0]["recipient_count"] == 3 and "3 个对象" in requests[0]["description"]
    device.click.assert_not_called()


def test_model_count_is_not_device_evidence(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200], "count": 3}), action_summary="发送给3人", risk="high")], ui="发送")
    assert runner.run(Task("向多个联系人发送通知")).aborted_reason == "user_stopped"
    assert requests[0]["type"] == "TAKE_OVER"
    device.click.assert_not_called()


def test_changed_selection_same_count_discards_approval(tmp_path):
    def reply(_):
        device.ui_context.return_value = "已选择2 发送(2) selection=B"
        return {"approved": True}
    runner, device, _, _ = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送", risk="high"), ActionOutput(Action("COMPLETE"))], reply, "已选择2 发送(2) selection=A")
    assert runner.run(Task("向多个联系人发送通知")).completed
    device.click.assert_not_called()
    assert not runner.session.approved_pending
    assert "confirmation_invalidated" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


def test_financial_foreground_is_not_captured(tmp_path):
    runner, device, model, requests = build(tmp_path, [])
    device.current_app.return_value = "com.eg.android.AlipayGphone"
    assert runner.run(Task("查看页面")).aborted_reason == "user_stopped"
    assert requests[0]["type"] == "TAKE_OVER"
    device.screenshot.assert_not_called()
    model.predict.assert_not_called()


def test_visible_alipay_target_cannot_be_approved(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="下一步")],
        {"approved": True}, '- text="支付宝" center=[500,200] flags=click')
    assert runner.run(Task("查看页面")).aborted_reason == "policy_blocked_app"
    device.click.assert_not_called()
    assert requests == []


def set_payment_page(device):
    device.screen_size.return_value = (1000, 1000)
    device.ui_elements.return_value = [
        {"text": "选择支付方式", "bounds": [200, 250, 800, 350]},
        {"text": "支付宝", "class": "RadioButton", "bounds": [200, 400, 800, 600], "clickable": True},
    ]


@pytest.mark.parametrize("approved", [True, False])
def test_in_app_payment_method_follows_one_time_decision(tmp_path, approved):
    def reply(data):
        device.click.assert_not_called()
        assert data["category"] == "payment_method" and data["payment_method"] == "支付宝"
        assert data["source_app"] == "com.taobao.taobao"
        assert "仅允许本次选择" in data["consequences"]
        return {"approved": approved}

    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="选择支付宝", risk="high"),
        ActionOutput(Action("COMPLETE")),
    ], reply)
    device.current_app.return_value = "com.taobao.taobao"
    set_payment_page(device)
    result = runner.run(Task("打开淘宝，选择支付宝作为支付方式"))
    assert result.completed is approved
    assert len(requests) == 1
    assert device.click.call_count == int(approved)
    assert not runner.session.approved_pending
    if approved:
        device.click.assert_called_once_with(500, 500)
        assert len(runner.session.dispatched_fingerprints) == 1
    else:
        assert result.aborted_reason == "user_denied"


@pytest.mark.parametrize("summary,package", [
    ("打开支付宝", "com.taobao.taobao"), ("选择支付宝", "com.android.launcher3"),
])
def test_payment_method_shape_never_authorizes_app_entry(tmp_path, summary, package):
    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary=summary),
    ], {"approved": True})
    device.current_app.return_value = package
    set_payment_page(device)
    assert runner.run(Task("查看当前页面")).aborted_reason == "policy_blocked_app"
    device.click.assert_not_called()
    assert not requests


@pytest.mark.parametrize("case", ["plain_button", "foreign_node", "unknown_foreground", "unrecognized_option"])
def test_payment_method_without_device_evidence_requires_takeover(tmp_path, case):
    summary = "点击当前选项" if case == "unrecognized_option" else "选择支付宝"
    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary=summary),
    ])
    set_payment_page(device)
    if case == "plain_button":
        device.ui_elements.return_value[1]["class"] = "Button"
    elif case == "foreign_node":
        device.ui_elements.return_value[1]["package"] = "com.eg.android.AlipayGphone"
    elif case == "unknown_foreground":
        device.current_app.return_value = None
    else:
        device.ui_elements.return_value[1]["text"] = "品牌支付选项"
    assert runner.run(Task("选择支付方式")).aborted_reason == "user_stopped"
    assert [request["type"] for request in requests] == ["TAKE_OVER"]
    device.click.assert_not_called()


@pytest.mark.parametrize("change", ["foreground", "widget_role"])
def test_payment_approval_is_rechecked_at_dispatch(tmp_path, change):
    select = ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="选择支付宝", risk="high")
    runner, device, _, requests = build(tmp_path, [select, ActionOutput(Action("COMPLETE"))], {"approved": True})
    set_payment_page(device)
    runner._event_bus = EventBus()

    def change_before_dispatch(**_):
        if change == "foreground":
            device.current_app.return_value = "org.other"
        else:
            device.ui_elements.return_value[1]["class"] = "Button"

    runner._event_bus.subscribe(STEP_EXECUTING, change_before_dispatch)
    result = runner.run(Task("选择支付宝作为支付方式"))
    # 支付页/前台变化会让批准失效：不派发，模型重新观察后可以正常结束。
    assert result.completed is True
    assert not runner.session.approved_pending
    device.click.assert_not_called()
    assert "payment_method_changed" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


def test_payment_selection_cannot_authorize_subsequent_payment(tmp_path):
    choices = iter([True, False])
    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="选择支付宝", risk="high"),
        ActionOutput(Action("CLICK", {"point": [500, 800]}), action_summary="立即支付", risk="high"),
    ], lambda _: {"approved": next(choices)})
    set_payment_page(device)
    device.ui_elements.return_value.append({
        "text": "立即支付", "class": "Button", "bounds": [200, 750, 800, 850], "clickable": True,
    })
    assert runner.run(Task("选择支付方式并查看下一步")).aborted_reason == "user_denied"
    device.click.assert_called_once_with(500, 500)
    assert len(requests) == 2 and requests[1]["risk_source"] in {"model", "device_context", "device_boundary"}


def test_unexpected_financial_switch_after_payment_choice_blocks_next_observation(tmp_path):
    def reply(data):
        return {"status": "stopped"} if data.get("type") == "TAKE_OVER" else {"approved": True}

    runner, device, model, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="选择支付宝", risk="high"),
    ], reply)
    set_payment_page(device)
    device.click.side_effect = lambda *_: setattr(device.current_app, "return_value", "com.eg.android.AlipayGphone")
    assert runner.run(Task("选择支付宝作为支付方式")).aborted_reason == "user_stopped"
    assert requests[-1]["type"] == "TAKE_OVER"
    device.click.assert_called_once()
    device.screenshot.assert_called_once()
    model.predict.assert_called_once()


def test_ordinary_bulk_send_is_dispatched_once_after_allow(tmp_path):
    def approve(data):
        device.click.assert_not_called()
        assert data["recipient_count"] == 2
        return {"approved": True}
    runner, device, _, _ = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送", risk="high"),
        ActionOutput(Action("COMPLETE")),
    ], approve, "已选择2 发送(2)")
    assert runner.run(Task("向多个联系人发送通知")).completed
    device.click.assert_called_once()


def test_approved_bulk_send_reuses_assessment_and_pre_action_ui(tmp_path):
    ui = "已选择2 发送(2)"
    before_dispatch = []
    tracing = False

    def approve(_):
        nonlocal tracing
        tracing = True
        return {"approved": True}

    def check_screen():
        if tracing:
            before_dispatch.append("screen")
        return ScreenSafety("clear")

    def read_ui():
        if tracing:
            before_dispatch.append("ui")
        return ui

    def click(*_):
        nonlocal tracing
        before_dispatch.append("click")
        tracing = False

    runner, device, _, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送", risk="high"),
        ActionOutput(Action("COMPLETE")),
    ], approve, ui)
    device.screen_safety = Mock(side_effect=check_screen)
    device.ui_context.side_effect = read_ui
    device.click.side_effect = click
    runner.guard.needs_confirmation = Mock(wraps=runner.guard.needs_confirmation)

    assert runner.run(Task("向多个联系人发送通知")).completed
    runner.guard.needs_confirmation.assert_called_once()
    assert len(requests) == 1
    assert before_dispatch == ["screen", "ui", "screen", "click"]


def test_unexpected_financial_switch_has_no_post_action_ui_read(tmp_path):
    runner, device, model, requests = build(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="打开详情"),
    ])
    device.click.side_effect = lambda *_: setattr(device.current_app, "return_value", "com.eg.android.AlipayGphone")
    assert runner.run(Task("查看详情")).aborted_reason == "user_stopped"
    assert model.predict.call_count == 1 and device.screenshot.call_count == 1
    assert requests[0]["type"] == "TAKE_OVER"
    assert "policy_foreground_blocked" in (runner.session.dir / "interactions.jsonl").read_text("utf-8")


@pytest.mark.parametrize("error", [OpenAppNotFound("org.target", []), OpenAppNeedsVisual("org.target")])
def test_approved_target_failure_never_falls_back_to_home(tmp_path, error):
    runner, device, _, _ = build(tmp_path, [ActionOutput(Action("OPEN", {"app_name": "目标"})),
                                          ActionOutput(Action("COMPLETE"))], {"approved": True})
    runner.max_open_misses = 1
    device.open_resolved_app.side_effect = error
    runner.run(Task("查看页面"))
    device.go_home.assert_not_called()
    device.open_app.assert_not_called()
    device.open_resolved_app.assert_called_once_with("org.target")


def test_device_count_triggers_bulk_gate_without_task_keywords(tmp_path):
    runner, device, _, requests = build(tmp_path, [ActionOutput(Action("CLICK", {"point": [500, 200]}),
        action_summary="发送")], {"approved": False}, '发送(3)')
    assert runner.run(Task("跟同事说明情况")).aborted_reason == "user_denied"
    assert requests[0]["recipient_count"] == 3
    device.click.assert_not_called()
    import json
    events = [json.loads(line) for line in (runner.session.dir / "interactions.jsonl").read_text("utf-8").splitlines()]
    assert any(e.get("type") == "confirmation" and e.get("recipient_count") == 3 for e in events)


@pytest.mark.parametrize("instruction", [
    "使用手机上的工商银行App查余额",
    "用支付宝转账给张三",
    "打开并登录支付宝",
])
def test_financial_app_phrasings_blocked(instruction):
    from seetouch.safety.policy import SafetyPolicy
    assert not SafetyPolicy().check_task(instruction).allowed


def test_clock_add_alarm_is_not_bulk_send():
    from seetouch.safety.action_context import bulk_context
    ui = ('class="android.widget.Button" text="+" desc="添加闹钟" center=[500,867] bounds=[440,820,560,900] flags=-')
    assert bulk_context("进入新增闹钟然后取消不保存", "点击底部加号", ui, "CLICK") == {}

