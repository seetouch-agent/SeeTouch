"""Issue #13: metadata survives adapters and prevents automatic observation."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.safety.screen import ScreenSafety, ScreenCheckRequired, inspect_screen, UNKNOWN_REASON
from seetouch.core.exceptions import DeviceError
from seetouch.core.control import RunStopped, ReobserveRequired

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
from seetouch.core.popups import detect_popup
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.android.controller import AndroidController
from seetouch.device.android_native.controller import NativeAndroidController
from seetouch.harness import UiNode, build_observation, nodes_from_rows, nodes_from_xml
from seetouch.safety.privacy import credential_screen_reason


SECRET = "ExamplePrivateField"
PASSWORD = {"password": True, "text": SECRET, "desc": SECRET,
            "bounds": [0, 100, 400, 200], "editable": True}
POPUP = '\n'.join([
    '- text="发现新版本" desc="" id="" class="TextView" center=[500,400] bounds=[450,380,550,420] flags=-',
    '- text="立即更新" desc="" id="" class="Button" center=[300,900] bounds=[250,880,350,920] flags=click',
    '- text="以后再说" desc="" id="" class="Button" center=[700,900] bounds=[650,880,750,920] flags=click',
])


def make_runner(tmp_path, *, interaction=None, control=None):
    device = Mock()
    device.takeover_reason.return_value = None
    device.ui_elements.return_value = []
    device.ui_context.return_value = ""
    device.screen_size.return_value = (1000, 1000)
    device.current_app.return_value = "com.example"
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    model = Mock()
    model.predict.return_value = ActionOutput(Action("COMPLETE"))
    runner = Runner(device, model, runs_dir=tmp_path, interaction=interaction,
                    control=control, action_settle_seconds=0)
    return runner, device, model


@pytest.mark.parametrize("adapter_refuses_capture", [True, False])
def test_three_consecutive_unknown_screen_checks_end_task(tmp_path, adapter_refuses_capture):
    resume = Mock(return_value={"status": "resumed"})
    runner, device, model = make_runner(tmp_path, interaction=resume)
    if adapter_refuses_capture:
        device.screenshot.side_effect = ScreenCheckRequired(ScreenSafety("unknown"))
    else:
        device.screen_safety = Mock(return_value=ScreenSafety("unknown"))

    result = runner.run(Task("查看长列表"))
    assert not result.completed
    assert result.aborted_reason == result.reason_code == "screen_safety_unavailable"
    assert resume.call_count == 2
    assert device.screenshot.call_count == (3 if adapter_refuses_capture else 0)
    assert "连续三次" in runner.session.history[-1].action_summary
    model.predict.assert_not_called()
    device.click.assert_not_called()


def test_screen_unknown_can_resume_before_limit(tmp_path):
    resume = Mock(return_value={"status": "resumed"})
    runner, device, model = make_runner(tmp_path, interaction=resume)
    device.screen_safety = Mock(side_effect=[
        ScreenSafety("unknown"), ScreenSafety("unknown"), *([ScreenSafety("clear")] * 10),
    ])
    assert runner.run(Task("查看长列表")).completed
    assert resume.call_count == 2
    device.screenshot.assert_called_once()
    model.predict.assert_called_once()


@pytest.mark.parametrize("source", ["elements", "rows", "xml"])
def test_password_metadata_survives_all_sources_and_excludes_values(source):
    kwargs = {"elements": [PASSWORD]}
    if source == "rows":
        kwargs = {"rows": [f"{SECRET}\t{SECRET}\tfield\tEditText\t0\t100\t400\t200\tedit,password"]}
    if source == "xml":
        kwargs = {"xml_text": f'<hierarchy><node password="true" text="{SECRET}" content-desc="{SECRET}" class="EditText" bounds="[0,100][400,200]"/></hierarchy>'}
    obs = build_observation(**kwargs, screen_size=(1000, 1000))
    assert obs.nodes[0].password is True
    assert not obs.nodes[0].actionable
    assert not obs.actionable_nodes
    assert SECRET not in obs.render() and "password" in obs.render()
    assert SECRET not in obs.nodes[0].stable_key()


def test_direct_password_node_construction_masks_values_and_changes_signature():
    plain = UiNode(text="", bounds=(0, 0, 100, 100))
    password = UiNode(text=SECRET, desc=SECRET, password=True, bounds=(0, 0, 100, 100))
    assert password.text == password.desc == ""
    assert password.stable_key() != plain.stable_key()
    assert SECRET not in repr(password)


def test_native_adapter_preserves_password_flag_in_legacy_bridge_rows():
    device = NativeAndroidController.__new__(NativeAndroidController)
    device._screen_geometry = (1000, 1000, 0)
    device._b = SimpleNamespace(uiNodes=lambda: [f"{SECRET}\t{SECRET}\tfield\tEditText\t0\t100\t400\t200\tedit,password"])
    assert device.ui_elements()[0]["password"] is True
    assert SECRET not in str(device.ui_elements())
    # Existing nine-field bridge rows without the new flag stay compatible.
    assert not nodes_from_rows(["Search\t\tfield\tEditText\t0\t0\t100\t100\tedit"])[0].password


def test_pc_adapter_preserves_password_flag_after_xml_filtering():
    xml = f'<hierarchy><node password="true" text="{SECRET}" class="EditText" bounds="[0,100][400,200]"/></hierarchy>'
    device = AndroidController.__new__(AndroidController)
    device._screen_geometry = (1000, 1000, 0)
    device._d = SimpleNamespace(dump_hierarchy=lambda **_: xml)
    assert nodes_from_xml(xml)[0].password is True
    assert device.ui_elements()[0]["password"] is True
    assert SECRET not in device.ui_context()


@pytest.mark.parametrize("flag", [True, "true", "True", 1])
def test_structured_password_flags_are_accepted_without_text(flag):
    assert credential_screen_reason([{"password": flag}])


def test_metadata_forces_takeover_before_screenshot_even_without_detector_reason(tmp_path):
    interaction = Mock()
    runner, device, model = make_runner(tmp_path, interaction=interaction)
    device.ui_elements.return_value = [PASSWORD]
    def resume(request):
        assert request["type"] == "TAKE_OVER"
        assert SECRET not in str(request)
        device.screenshot.assert_not_called()
        model.predict.assert_not_called()
        device.type_text.assert_not_called()
        device.ui_elements.return_value = []
        return {"status": "resumed"}
    interaction.side_effect = resume
    assert runner.run(Task("处理页面")).completed
    assert interaction.call_count == 1 and device.screenshot.call_count == 1
    assert SECRET not in runner.session.trace_path.read_text(encoding="utf-8")


def test_password_metadata_without_interaction_fails_closed(tmp_path):
    runner, device, model = make_runner(tmp_path)
    device.ui_elements.return_value = [PASSWORD]
    result = runner.run(Task("处理页面"))
    assert result.aborted_reason == "interaction_unavailable"
    device.screenshot.assert_not_called()
    model.predict.assert_not_called()


def test_normal_editable_search_is_not_password_page(tmp_path):
    interaction = Mock()
    runner, device, _ = make_runner(tmp_path, interaction=interaction)
    device.ui_elements.return_value = [{"text": "搜索", "editable": True,
                                        "password": False, "bounds": [0, 100, 400, 200]}]
    assert runner.run(Task("搜索页面")).completed
    interaction.assert_not_called()


def test_password_field_appearing_during_model_call_prevents_type(tmp_path):
    interaction = Mock()
    runner, device, model = make_runner(tmp_path, interaction=interaction)
    def predict(*_):
        device.ui_elements.return_value = [PASSWORD]
        return ActionOutput(Action("TYPE", {"text": "ordinary text"}))
    model.predict.side_effect = predict
    def resume(request):
        assert request["type"] == "TAKE_OVER"
        device.type_text.assert_not_called()
        device.ui_elements.return_value = []
        model.predict.side_effect = None
        return {"status": "resumed"}
    interaction.side_effect = resume
    assert runner.run(Task("处理页面")).completed
    assert interaction.call_count == 1
    device.type_text.assert_not_called()


def test_password_appearing_at_capture_is_not_saved_or_sent_to_model(tmp_path):
    interaction = Mock()
    runner, device, model = make_runner(tmp_path, interaction=interaction)
    def capture():
        device.ui_elements.return_value = [PASSWORD]
        return Image.new("RGB", (100, 200), "black")
    device.screenshot.side_effect = capture
    def resume(request):
        assert request["type"] == "TAKE_OVER"
        model.predict.assert_not_called()
        assert not list(runner.session.dir.glob("*.png"))
        device.ui_elements.return_value = []
        device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
        return {"status": "resumed"}
    interaction.side_effect = resume
    assert runner.run(Task("处理页面")).completed
    assert interaction.call_count == 1 and device.screenshot.call_count == 2
    assert not (runner.session.dir / "step_001.png").exists()


@pytest.mark.parametrize("mode", ["paused", "takeover", "stopped"])
def test_popup_post_action_observation_stops_with_user_control(tmp_path, mode):
    control = ExecutionControl()
    runner, device, _ = make_runner(tmp_path, control=control)
    runner.start(Task("查看页面"))
    device.click.side_effect = lambda *_: control.set_mode(mode)
    popup = detect_popup(POPUP, "com.example")
    runner._dismiss_popup(popup, runner.session, 1, control.snapshot()[1])
    device.ui_context.assert_not_called()
    event = json.loads((runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert event["execution"]["dispatched"] is True
    assert event["execution"]["effect"] == "not_checked"


def test_password_page_after_popup_is_not_captured_and_dispatch_is_preserved(tmp_path):
    interaction = Mock()
    runner, device, model = make_runner(tmp_path, interaction=interaction)
    device.ui_context.return_value = POPUP
    def click(*_):
        device.ui_elements.return_value = [PASSWORD]
    device.click.side_effect = click
    def resume(request):
        assert request["type"] == "TAKE_OVER"
        device.screenshot.assert_not_called()
        model.predict.assert_not_called()
        device.ui_context.return_value = ""
        device.ui_elements.return_value = []
        return {"status": "resumed"}
    interaction.side_effect = resume
    assert runner.run(Task("查看页面")).completed
    assert interaction.call_count == 1 and device.click.call_count == 1
    events = [json.loads(x) for x in (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()]
    popup = next(x for x in events if x.get("type") == "popup" and x.get("action") == "dismiss")
    assert popup["execution"]["dispatched"] is True
    assert popup["execution"]["effect"] == "not_checked"


@pytest.mark.parametrize("failure", ["metadata", "detector", "contract"])
def test_failed_inspection_never_reaches_capture_or_model(tmp_path, failure):
    runner, device, model = make_runner(tmp_path, interaction=lambda _: {"status": "stopped"})
    if failure == "metadata":
        device.ui_elements.side_effect = RuntimeError(SECRET)
    elif failure == "detector":
        device.takeover_reason.side_effect = RuntimeError(SECRET)
    else:
        device.screen_safety = lambda: None
    assert runner.run(Task("检查页面")).aborted_reason == "user_stopped"
    device.screenshot.assert_not_called()
    model.predict.assert_not_called()
    assert SECRET not in (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8")


def test_resuming_on_same_password_page_requires_takeover_again(tmp_path):
    calls = []
    def respond(request):
        calls.append(request)
        return {"status": "resumed" if len(calls) == 1 else "stopped"}
    runner, device, model = make_runner(tmp_path, interaction=respond)
    device.ui_elements.return_value = [PASSWORD]
    assert runner.run(Task("检查页面")).aborted_reason == "user_stopped"
    assert len(calls) == 2
    device.screenshot.assert_not_called()
    model.predict.assert_not_called()


def test_final_capture_gate_routes_to_takeover_not_generic_device_failure(tmp_path):
    runner, device, model = make_runner(tmp_path, interaction=lambda _: {"status": "stopped"})
    device.screenshot.side_effect = ScreenCheckRequired(ScreenSafety("unknown"))
    assert runner.run(Task("检查页面")).aborted_reason == "user_stopped"
    model.predict.assert_not_called()
    assert not list(runner.session.dir.glob("*.png"))


def test_credential_question_is_converted_to_manual_takeover(tmp_path):
    requests = []
    def answer(request):
        requests.append(request)
        return {"status": "stopped"}
    runner, _, model = make_runner(tmp_path, interaction=answer)
    model.predict.return_value = ActionOutput(Action("ASK_USER", {"question": "请输入验证码"}))
    runner.run(Task("检查页面"))
    assert len(requests) == 1 and requests[0]["type"] == "TAKE_OVER"
    assert "question" not in requests[0]


def test_dispatched_action_opening_password_page_keeps_record_without_readback(tmp_path):
    runner, device, model = make_runner(tmp_path, interaction=lambda _: {"status": "stopped"})
    model.predict.return_value = ActionOutput(Action("CLICK", {"point": [500, 500]}))
    device.click.side_effect = lambda *_: setattr(device.ui_elements, "return_value", [PASSWORD])
    result = runner.run(Task("检查页面"))
    assert result.aborted_reason == "user_stopped"
    assert len(runner.session.history) == 1
    record = json.loads(runner.session.trace_path.read_text(encoding="utf-8").splitlines()[0])
    assert record["execution"]["dispatched"] is True
    assert record["execution"]["effect"] == "not_checked"
    device.focused_text.assert_not_called()
    assert device.screenshot.call_count == 1


def pc_device(xml='<hierarchy><node text="搜索" class="EditText"/></hierarchy>'):
    device = AndroidController.__new__(AndroidController)
    device._screen_geometry = (1000, 1000, 0)
    device._d = Mock()
    device._d.dump_hierarchy.return_value = xml
    device._d.screenshot.return_value = Image.new("RGB", (100, 100))
    device._d.return_value.info = {"password": False, "text": ""}
    return device


@pytest.mark.parametrize("xml", ["", "not XML", "<hierarchy/>",
    '<hierarchy>' + '<node>' * 90 + '</node>' * 90 + '</hierarchy>'])
def test_pc_unreadable_empty_and_truncated_are_unknown(xml):
    assert pc_device(xml).screen_safety().status == "unknown"


@pytest.mark.parametrize("operation,args", [
    ("screenshot", ()), ("click", (500, 500)), ("long_press", (500, 500)),
    ("scroll", ((500, 500), (500, 100))), ("back", ()), ("go_home", ()),
    ("_start_app", ("com.example",)), ("type_text", ("ordinary",)), ("focused_text", ())])
def test_pc_final_entries_refuse_password(operation, args):
    device = pc_device('<hierarchy><node password="true"/></hierarchy>')
    with pytest.raises(ScreenCheckRequired):
        getattr(device, operation)(*args)
    for name in ("click", "long_click", "swipe", "press", "app_start", "screenshot", "send_keys"):
        getattr(device._d, name).assert_not_called()
    device._d.return_value.set_text.assert_not_called()


def test_pc_discards_capture_if_screen_becomes_sensitive_during_screenshot():
    device = pc_device()

    def capture():
        device._d.dump_hierarchy.return_value = '<hierarchy><node password="true"/></hierarchy>'
        return Image.new("RGB", (100, 200))

    device._d.screenshot.side_effect = capture
    with pytest.raises(ScreenCheckRequired) as exc:
        device.screenshot()

    assert exc.value.check.status == "sensitive"
    assert device._screen_geometry == (1000, 1000, 0)
    device._d.screenshot.assert_called_once()


def test_pc_focused_password_blocks_input_even_if_hierarchy_omits_it():
    device = pc_device()
    device._d.return_value.info = {"password": True}
    with pytest.raises(ScreenCheckRequired):
        device.type_text("ordinary")
    device._d.return_value.set_text.assert_not_called()
    device._d.send_keys.assert_not_called()


def test_pc_ambiguous_input_failure_does_not_fallback_or_log_content(caplog):
    device = pc_device()
    device._d.return_value.set_text.side_effect = RuntimeError(SECRET)
    with pytest.raises(DeviceError, match="manual verification") as exc:
        device.type_text(SECRET)
    device._d.send_keys.assert_not_called()
    assert SECRET not in str(exc.value) + caplog.text


@pytest.mark.parametrize("mode", ["paused", "takeover", "stopped", "resumed"])
def test_pc_control_change_during_inspection_blocks_final_dispatch(mode):
    device = pc_device()
    control = ExecutionControl()
    device.bind_control(control)
    device.set_control_revision(control.snapshot()[1])
    def scan(**_):
        control.set_mode("paused" if mode == "resumed" else mode)
        if mode == "resumed":
            control.set_mode("running")
        return '<hierarchy><node text="搜索"/></hierarchy>'
    device._d.dump_hierarchy.side_effect = scan
    with pytest.raises(RunStopped if mode == "stopped" else ReobserveRequired):
        device.click(500, 500)
    device._d.click.assert_not_called()


def test_structured_native_status_and_failed_bridge_are_distinct():
    device = NativeAndroidController.__new__(NativeAndroidController)
    device._b = Mock()
    for status in ("clear", "sensitive", "unknown"):
        device._b.screenSafety.return_value = [status, ""]
        assert inspect_screen(device).status == status
    device._b.screenSafety.side_effect = RuntimeError(SECRET)
    assert inspect_screen(device) == ScreenSafety("unknown")
    assert SECRET not in inspect_screen(device).reason
    assert UNKNOWN_REASON == inspect_screen(device).reason


def test_pc_ordinary_input_dispatches_once_without_fallback():
    device = pc_device()
    device._d.return_value.info = {"password": "false", "text": ""}
    device.type_text("ordinary")
    device._d.return_value.set_text.assert_called_once_with("ordinary")
    device._d.send_keys.assert_not_called()


def test_stale_post_action_revision_does_not_read_ui(tmp_path):
    control = ExecutionControl()
    runner, device, _ = make_runner(tmp_path, control=control)
    runner.start(Task("检查页面"))
    revision = control.snapshot()[1]
    control.set_mode("paused")
    control.set_mode("running")
    result = runner._build_action_result(Action("CLICK", {"point": [500, 500]}),
        success=True, before_ctx="", before_fg=None, reject_code=None,
        error_code=None, error_detail="", latency_ms=1, revision=revision)
    assert result.dispatched and result.effect == "not_checked"
    device.ui_context.assert_not_called()


def test_final_post_action_read_refusal_preserves_dispatch_and_requests_takeover(tmp_path):
    runner, device, model = make_runner(tmp_path, interaction=lambda _: {"status": "stopped"})
    model.predict.return_value = ActionOutput(Action("TYPE", {"text": "ordinary"}))
    device.focused_text.side_effect = ScreenCheckRequired(ScreenSafety("sensitive"))
    assert runner.run(Task("检查页面")).aborted_reason == "user_stopped"
    assert len(runner.session.history) == 1
    record = json.loads(runner.session.trace_path.read_text(encoding="utf-8").splitlines()[0])
    assert record["execution"]["dispatched"] is True
    assert record["execution"]["effect"] == "not_checked"
    assert device.type_text.call_count == 1


@pytest.mark.parametrize("live", ["clear", "unknown", "sensitive", "missing"])
def test_post_click_unknown_requires_one_current_complete_inspection(tmp_path, live):
    interaction = Mock(return_value={"status": "stopped"})
    runner, device, model = make_runner(tmp_path, interaction=interaction)
    runner.adaptive_settle = False
    model.predict.side_effect = [ActionOutput(Action("CLICK", {"point": [500, 782]})),
                                 ActionOutput(Action("COMPLETE"))]
    device.screen_safety = Mock(return_value=ScreenSafety("clear"))
    device.click.side_effect = lambda *_: setattr(device.screen_safety, "return_value", ScreenSafety("unknown"))
    runner.start(Task("打开应用"))
    assert runner.step().execution_success
    assert runner._pending_screen_check.status == "unknown"
    if live == "missing":
        del device.screen_safety
    else:
        device.screen_safety.return_value = ScreenSafety(live)
    result = runner.step()
    device.click.assert_called_once()
    if live == "clear":
        assert result.action.type == "COMPLETE"
        interaction.assert_not_called()
    else:
        assert result.terminal_reason == "user_stopped"
        interaction.assert_called_once()
        assert device.screenshot.call_count == model.predict.call_count == 1


@pytest.mark.parametrize("blocked_at", ["inspection", "focused_read"])
@pytest.mark.parametrize("live", ["clear", "sensitive", "unknown", "error", "missing"])
def test_native_takeover_rechecks_current_screen_before_next_step(tmp_path, blocked_at, live):
    control = ExecutionControl()
    interaction = Mock(return_value={"status": "stopped"})
    runner, device, model = make_runner(tmp_path, control=control, interaction=interaction)
    runner.adaptive_settle = False
    model.predict.side_effect = [ActionOutput(Action("TYPE", {"text": "ordinary"})),
                                 ActionOutput(Action("COMPLETE"))]
    device.screen_safety = Mock(return_value=ScreenSafety("clear"))
    if blocked_at == "inspection":
        def enter_login(_):
            device.screen_safety.return_value = ScreenSafety("sensitive")
        device.type_text.side_effect = enter_login
    else:
        device.focused_text.side_effect = ScreenCheckRequired(ScreenSafety("sensitive"))
    runner.start(Task("检查页面"))
    assert runner.step().execution_success
    record = json.loads(runner.session.trace_path.read_text(encoding="utf-8").splitlines()[0])
    assert record["execution"]["dispatched"] and record["execution"]["effect"] == "not_checked"

    # The Android overlay already showed the first card and the user pressed Continue.
    control.set_mode("takeover")
    control.set_mode("running")
    if live == "error":
        device.screen_safety.side_effect = RuntimeError("scan unavailable")
    elif live == "missing":
        del device.screen_safety
    else:
        device.screen_safety.return_value = ScreenSafety(live)
    result = runner.step()
    events = [json.loads(line) for line in (runner.session.dir / "interactions.jsonl")
              .read_text(encoding="utf-8").splitlines()]
    after_resume = events[next(i for i, event in enumerate(events) if event["type"] == "running") + 1:]
    expected = live if live in {"clear", "sensitive"} else "unknown"
    assert after_resume[0]["type"] == "screen_safety_check" and after_resume[0]["status"] == expected
    if live == "clear":
        assert result.action.type == "COMPLETE"
        interaction.assert_not_called()
        assert model.predict.call_count == device.screenshot.call_count == 2
    else:
        assert result.terminal_reason == "user_stopped"
        interaction.assert_called_once()
        assert after_resume[1]["type"] == "sensitive_screen" and after_resume[1]["status"] == expected
        assert model.predict.call_count == device.screenshot.call_count == 1
    device.type_text.assert_called_once_with("ordinary")


@pytest.mark.parametrize("phase", ["start", "fallback"])
def test_app_launcher_does_not_swallow_final_safety_refusal(phase):
    from seetouch.device.android.app_launcher import AppLauncher
    launcher = AppLauncher.__new__(AppLauncher)
    blocked = Mock(side_effect=ScreenCheckRequired(ScreenSafety("sensitive")))
    launcher._get_installed = lambda: []
    launcher._learned = {}
    launcher._index = None
    launcher._go_home = blocked
    launcher._start_app = blocked
    launcher._verify = None
    with pytest.raises(ScreenCheckRequired):
        if phase == "start":
            launcher._try_launch("package", "example", "com.example")
        else:
            launcher.open("example")
    assert blocked.call_count == 1


def test_popup_final_read_refusal_still_records_the_dispatched_click(tmp_path):
    runner, device, _ = make_runner(tmp_path)
    runner.start(Task("检查页面"))
    device.ui_context.side_effect = ScreenCheckRequired(ScreenSafety("unknown"))
    popup = detect_popup(POPUP, "com.example")
    with pytest.raises(ScreenCheckRequired):
        runner._dismiss_popup(popup, runner.session, 1, None)
    events = [json.loads(x) for x in (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()]
    event = next(x for x in events if x.get("action") == "dismiss")
    assert event["execution"]["dispatched"] is True
    assert event["execution"]["effect"] == "not_checked"
