"""Recovery faults use real Runner/control/storage; no model service or device."""
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl, RunStopped
from seetouch.core.exceptions import DeviceError, VLMAPIError
from seetouch.core.recovery import (
    RecoveryPolicy, classify_device_failure, detect_target_app_failure,
    list_resume_checkpoints, load_resume_checkpoint, model_failure, write_checkpoint,
)
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.history import HistoryStore
from seetouch.safety.guard import Guard
from seetouch.safety.screen import ScreenSafety


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Device:
    def __init__(self):
        self.captures = 0
        self.capture_errors = []
        self.click_errors = []
        self.clicks = []
        self.opens = []
        self.context = ""
        self.package = "com.example.target"
        self.still_crashed = False

    def screen_safety(self):
        return ScreenSafety("clear")

    def screenshot(self):
        self.captures += 1
        if self.capture_errors:
            value = self.capture_errors.pop(0)
            if value:
                raise value
        return Image.new("RGB", (100, 200))

    def screen_size(self):
        return 100, 200

    def current_app(self):
        return self.package

    def ui_context(self):
        return self.context

    def click(self, x, y):
        if self.click_errors:
            raise self.click_errors.pop(0)
        self.clicks.append((x, y))

    def open_app(self, app):
        self.opens.append(app)
        if not self.still_crashed:
            self.context = ""


class Model:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.histories = []
        self.instructions = []

    def predict(self, instruction, screenshot, history):
        self.histories.append(list(history))
        self.instructions.append(instruction)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output


def output(action="COMPLETE", summary="", *, risk="medium", **parameters):
    return ActionOutput(Action(action, parameters), action_summary=summary, risk=risk)


def runner(tmp_path, device, model, requests=None, **kwargs):
    requests = requests if requests is not None else []
    control = ExecutionControl()

    def resume(request):
        requests.append(request)
        control.set_mode("running")

    control._pause_request = resume
    clock = Clock()
    policy = RecoveryPolicy(clock=clock, sleep=clock.sleep, retry_delay_seconds=1)
    return Runner(device, model, runs_dir=tmp_path, control=control, recovery_policy=policy,
                  action_settle_seconds=0, validate_effects=False, **kwargs)


@pytest.mark.parametrize("code,category", [
    ("device_offline", "device_disconnected"), ("service_unavailable", "accessibility_unavailable"),
    ("screenshot_failed", "screenshot_failed"), ("app_crashed", "target_app_crashed"),
    ("app_anr", "target_app_anr"), ("gesture_failed", "gesture_failed"),
])
def test_shared_failure_codes(code, category):
    failure = classify_device_failure(DeviceError("opaque", code=code))
    assert failure.category == category
    assert not failure.dispatch_unknown


def test_uncertain_dispatch_pauses_immediately_but_explicit_rejection_counts():
    unknown = classify_device_failure(DeviceError("transport lost"), "dispatch")
    assert unknown.dispatch_unknown
    assert RecoveryPolicy().failure(unknown) == (True, 1)
    rejected = classify_device_failure(DeviceError("rejected", code="gesture_failed",
                                                  context={"dispatched": False}), "dispatch")
    policy = RecoveryPolicy()
    assert [policy.failure(rejected)[0] for _ in range(3)] == [False, False, True]
    policy.reset()
    assert policy.failure(rejected) == (False, 1)


def test_disconnect_has_ten_second_reconnect_grace():
    clock = Clock()
    policy = RecoveryPolicy(clock=clock, sleep=clock.sleep)
    failure = classify_device_failure(DeviceError("device offline"))
    for _ in range(10):
        assert policy.failure(failure)[0] is False
        clock.sleep(1)
    assert policy.failure(failure) == (True, 11)


@pytest.mark.parametrize("kwargs", [{"grace_seconds": -1}, {"max_device_failures": 0},
                                    {"retry_delay_seconds": -1}])
def test_invalid_recovery_policy(kwargs):
    with pytest.raises(ValueError):
        RecoveryPolicy(**kwargs)


def test_reconnect_before_grace_uses_new_capture_without_pause(tmp_path):
    device = Device()
    device.capture_errors = [DeviceError("offline", code="device_disconnected")] * 2
    requests = []
    result = runner(tmp_path, device, Model([output()]), requests).run(Task("test"))
    assert result.completed and device.captures == 3 and requests == []


def test_capture_three_failures_pauses_then_reobserves(tmp_path):
    device = Device()
    device.capture_errors = [DeviceError("capture failed", code="screenshot_failed")] * 3
    requests = []
    result = runner(tmp_path, device, Model([output()]), requests).run(Task("test"))
    assert result.completed and device.captures == 4
    assert len(requests) == 1 and requests[0]["failures"] == 3
    assert requests[0]["category"] == "screenshot_failed"


def test_unknown_dispatch_is_not_replayed_on_continue(tmp_path):
    device = Device()
    device.click_errors = [DeviceError("lost after send", code="device_disconnected")]
    model = Model([output("CLICK", point=[200, 300]), output()])
    requests = []
    result = runner(tmp_path, device, model, requests).run(Task("test"))
    assert result.completed and len(requests) == 1 and requests[0]["dispatch_unknown"]
    assert device.clicks == [] and len(model.histories) == 2 and device.captures == 2
    assert "device_disconnected" in model.instructions[1]
    assert "结果不确定" in model.instructions[1] and "不能直接重复" in model.instructions[1]
    trace = [json.loads(row) for row in (tmp_path / result.task_id / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert trace[0]["execution"]["dispatched"] is True
    assert trace[0]["execution"]["effect"] == "not_checked"


def test_three_explicit_gesture_rejections_pause_instead_of_terminal(tmp_path):
    device = Device()
    device.click_errors = [DeviceError("rejected", code="gesture_failed", context={"dispatched": False})] * 3
    requests = []
    model = Model([output("CLICK", point=[200, 300])] * 3 + [output()])
    result = runner(tmp_path, device, model, requests).run(Task("test"))
    assert result.completed and requests[0]["failures"] == 3
    assert len(model.histories) == 4 and device.clicks == []


@pytest.mark.parametrize("status,category", [(401, "model_auth"), (402, "model_quota"),
                                             (503, "model_error")])
def test_model_failure_pauses_and_continue_reobserves(tmp_path, status, category):
    error = VLMAPIError("synthetic")
    error.status_code = status
    device, requests = Device(), []
    result = runner(tmp_path, device, Model([error, output()]), requests,
                    max_model_retries=0).run(Task("test"))
    assert result.completed and device.captures == 2
    assert requests[0]["category"] == category
    assert requests[0]["auto_resume"] is False


def test_network_failure_recovers_from_pause(tmp_path):
    error = VLMAPIError("synthetic")
    error.__cause__ = ConnectionError("offline")
    requests = []
    result = runner(tmp_path, Device(), Model([error, output()]), requests,
                    max_model_retries=0).run(Task("test"))
    assert result.completed and requests[0]["category"] == "network_error"


def test_stop_while_paused_is_terminal_and_cannot_continue(tmp_path):
    control = ExecutionControl()
    control._pause_request = lambda _: control.set_mode("stopped")
    device = Device()
    device.capture_errors = [DeviceError("offline", code="accessibility_unavailable")]
    result = Runner(device, Model([]), runs_dir=tmp_path, control=control).run(Task("test"))
    assert not result.completed and result.aborted_reason == "user_stopped"
    control.set_mode("running")
    with pytest.raises(RunStopped):
        control.checkpoint()


def test_external_pause_must_be_acknowledged():
    control = ExecutionControl(lambda: {"mode": "running", "revision": 0}, pause_request=lambda _: None)
    with pytest.raises(RuntimeError, match="not acknowledged"):
        control.pause_for_recovery({"type": "recovery_pause"})
    assert not ExecutionControl(lambda: {"mode": "running", "revision": 0}).can_pause


@pytest.mark.parametrize("context", ["app keeps stopping", "应用已停止运行", "app isn't responding", "应用无响应"])
def test_target_crash_or_anr_reopens_at_most_once(tmp_path, context):
    device = Device()
    device.context = context
    result = runner(tmp_path, device, Model([output()])).run(Task("test"))
    assert result.completed and device.opens == [device.package]
    assert detect_target_app_failure("normal app") is None


def test_persistent_crash_returns_explicit_failure_after_one_reopen(tmp_path):
    device = Device()
    device.context, device.still_crashed = "keeps stopping", True
    result = runner(tmp_path, device, Model([])).run(Task("test"))
    assert not result.completed and result.aborted_reason == "target_app_recovery_failed"
    assert len(device.opens) == 1 and device.captures == 0


def test_resume_new_epoch_copies_only_history_and_reobserves(tmp_path):
    first = runner(tmp_path, Device(), Model([output("CLICK", point=[100, 200])]))
    first.start(Task("old", task_id="source"))
    first.step()
    first.session.dispatch_started(Action("CLICK", {"point": [900, 900]}), "synthetic-fingerprint")
    first.session.mark_interrupted()
    first.session.summarize()
    checkpoint = load_resume_checkpoint(tmp_path, "source")
    assert checkpoint.inflight["dispatched"] == "unknown"
    assert list_resume_checkpoints(tmp_path)[0]["task_id"] == "source"
    device, model = Device(), Model([output()])
    resumed = runner(tmp_path, device, model)
    result = resumed.run(Task("new user instruction", task_id="child"), resume_from="source")
    assert result.completed and result.parent_task_id == "source"
    assert result.epoch != checkpoint.epoch and device.clicks == [] and device.captures == 1
    assert model.histories[0][0].action.type == "CLICK"
    assert "process_interrupted" in model.instructions[0]
    assert "结果不确定" in model.instructions[0] and "旧批准均已失效" in model.instructions[0]
    assert resumed.session.task.instruction == "new user instruction"
    assert resumed.guard.last_decision == {}
    trace = [json.loads(row) for row in (tmp_path / "child" / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert trace[0]["historical_context"] is True and trace[1]["step"] == 2
    assert load_resume_checkpoint(tmp_path, "source").epoch == checkpoint.epoch
    with pytest.raises(ValueError, match="not resumable"):
        load_resume_checkpoint(tmp_path, "child")
    with pytest.raises(ValueError, match="new task identifier"):
        resumed.start(Task("test", task_id="source"), resume_from="source")


def test_resume_preserves_user_facts_but_not_old_confirmation(tmp_path):
    first = runner(tmp_path, Device(), Model([output("ASK_USER", question="选择城市？")]),
                   interaction=lambda _: {"status": "answered", "answer": "上海"})
    first.start(Task("test", task_id="answer-source"))
    first.step()
    first.session.record_interaction({"type": "confirmation", "approved": True,
                                      "description": "OLD_APPROVAL_MUST_NOT_AUTHORIZE"})
    first.session.mark_interrupted()
    first.session.summarize()
    model = Model([output()])
    r = runner(tmp_path, Device(), model)
    assert r.run(Task("test", task_id="answer-child"), resume_from="answer-source").completed
    assert "选择城市" in model.instructions[0] and "上海" in model.instructions[0]
    assert "OLD_APPROVAL_MUST_NOT_AUTHORIZE" not in model.instructions[0]
    child_events = HistoryStore(tmp_path).get_detail("answer-child")["events"]
    assert any(event.get("type") == "user_answer" and event.get("answer") == "上海" for event in child_events)
    assert not any(event.get("type") == "confirmation" for event in child_events)
    assert r.guard.last_decision == {}


def test_restart_requested_preserves_interrupted_history_not_stopped(tmp_path):
    state = {"mode": "stopped", "revision": 2, "restart_requested": True,
             "events": [{"type": "stopped"}]}
    control = ExecutionControl(lambda: {**state, "events": state.pop("events", [])})
    r = Runner(Device(), Model([]), runs_dir=tmp_path, control=control)
    result = r.run(Task("test", task_id="restart"))
    assert result.status == "INTERRUPTED" and result.aborted_reason == "process_interrupted"
    assert HistoryStore(tmp_path).get_detail("restart")["task"]["status"] == "INTERRUPTED"
    assert load_resume_checkpoint(tmp_path, "restart").status == "INTERRUPTED"


def test_duplicate_sensitive_action_gets_new_confirmation_and_warning(tmp_path):
    requests = []
    guard = Guard(request_fn=lambda request: requests.append(request) or {"approved": True})
    device = Device()
    r = runner(tmp_path, device, Model([output("CLICK", "发送消息", point=[500, 500], risk="high"),
                                      output("CLICK", "发送消息", point=[500, 500], risk="high"), output()]), guard=guard)
    assert r.run(Task("test")).completed
    assert len(requests) == 2 and not requests[0].get("repeat_warning")
    assert requests[1]["repeated_sensitive_action"] is True
    assert device.clicks == [(500, 500), (500, 500)]


def test_policy_blocks_task_open_and_foreground_in_real_runner(tmp_path):
    task = Runner(Device(), Model([]), runs_dir=tmp_path).run(Task("自动抢票"))
    assert task.aborted_reason == "policy_prohibited_task"
    device = Device()
    opened = Runner(device, Model([output("OPEN", app_name="支付宝")]), runs_dir=tmp_path).run(Task("test"))
    assert opened.aborted_reason == "policy_blocked_app" and device.opens == []
    device = Device()
    device.package = "com.eg.android.AlipayGphone"
    foreground = Runner(device, Model([]), runs_dir=tmp_path).run(Task("test"))
    # C 模块接入安全策略后，进入支付/银行应用的判定改为「先请求接管」；
    # 该用例没有交互通道，因此以 interaction_unavailable 结束，且不额外截图。
    assert foreground.aborted_reason == "interaction_unavailable" and device.captures == 0


def test_checkpoint_validation_and_no_secret_or_approval_storage(tmp_path):
    r = runner(tmp_path, Device(), Model([]))
    r.start(Task("test", task_id="valid"))
    data = json.loads((tmp_path / "valid" / "checkpoint.json").read_text())
    assert not {"api_key", "config", "approved", "raw_output", "parameters"} & data.keys()
    with pytest.raises(ValueError):
        load_resume_checkpoint(tmp_path, "../bad")
    data["current_step"] = data["max_steps"]
    write_checkpoint(tmp_path, data)
    with pytest.raises(ValueError, match="remaining steps"):
        load_resume_checkpoint(tmp_path, "valid")
    assert list_resume_checkpoints(tmp_path) == []
    r.session.mark_aborted("fixture_finished")
    r.session.summarize()


@pytest.mark.parametrize("code,category", [("permission_missing", "model_auth"), ("quota", "model_quota"),
                                           ("timeout", "network_error"), ("server_error", "model_error")])
def test_model_classification(code, category):
    assert model_failure(code).category == category


def test_controller_dimensions_are_refreshed(tmp_path):
    from seetouch.device.android.controller import AndroidController
    from seetouch.device.android_native.controller import NativeAndroidController

    sizes = iter([(100, 200), (200, 100)])
    pc = AndroidController.__new__(AndroidController)
    pc._d = SimpleNamespace(window_size=lambda: next(sizes))
    pc._screen_geometry = None
    assert pc.screen_size() == (100, 200)
    # main 起改为缓存 + 显式刷新（截图后自动刷新），这里按新 API 断言
    assert pc.refresh_screen_geometry()[:2] == (200, 100)
    assert pc.screen_size() == (200, 100)
    native = NativeAndroidController.__new__(NativeAndroidController)
    native._b = SimpleNamespace(screenWidth=lambda: 200, screenHeight=lambda: 100,
                                screenRotation=lambda: 0)
    native._screen_geometry = (100, 200, 0)
    assert native.refresh_screen_geometry()[:2] == (200, 100)
    assert native.screen_size() == (200, 100)


class PcTransport:
    """u2/ADB boundary double; all AndroidController and Runner code is real."""
    def __init__(self, clock, reconnect_at=None, offline_state="offline"):
        self.clock, self.reconnect_at, self.offline_state = clock, reconnect_at, offline_state
        self.connected = False
        self.tree_readable = True
        self.captures = self.offline_tree_reads = 0
        self.adb_device = SimpleNamespace(get_state=self.get_state)

    def get_state(self):
        if self.connected or (self.reconnect_at is not None and self.clock() >= self.reconnect_at):
            return "device"
        if self.offline_state == "exception":
            raise ConnectionError("device 'fixture-serial' not found")
        return self.offline_state

    def dump_hierarchy(self, **kwargs):
        if self.get_state() != "device":
            self.offline_tree_reads += 1
            raise ConnectionError("device 'fixture-serial' not found")
        if not self.tree_readable:
            raise ValueError("incomplete hierarchy")
        return '<hierarchy><node text="ordinary" package="com.fixture"/></hierarchy>'

    def screenshot(self):
        assert self.get_state() == "device" and self.tree_readable
        self.captures += 1
        return Image.new("RGB", (100, 200))

    def app_current(self):
        return {"package": "com.fixture"}

    def window_size(self):
        return 100, 200


def pc_adapter(transport, controller_type=None):
    from seetouch.device.android.controller import AndroidController

    controller_type = controller_type or AndroidController
    device = controller_type.__new__(controller_type)
    device._d, device._screen_geometry = transport, None
    device._launcher = SimpleNamespace(label_for=lambda _: "Fixture")
    return device


def test_real_pc_adapter_reconnects_within_grace_without_takeover(tmp_path):
    clock, control = Clock(), ExecutionControl()
    transport = PcTransport(clock, reconnect_at=3)
    policy = RecoveryPolicy(clock=clock, sleep=clock.sleep, retry_delay_seconds=1)
    requests = []
    result = Runner(pc_adapter(transport), Model([output()]), runs_dir=tmp_path,
                    control=control, interaction=lambda request: requests.append(request),
                    recovery_policy=policy).run(Task("connectivity"))
    assert result.completed and clock() == 3 and requests == []
    assert transport.captures == 1 and transport.offline_tree_reads == 0


@pytest.mark.parametrize("offline_state", ["offline", "bootloader", "exception"])
def test_real_pc_adapter_disconnect_pauses_after_grace_then_fresh_capture(tmp_path, offline_state):
    clock, control = Clock(), ExecutionControl()
    transport = PcTransport(clock, offline_state=offline_state)
    policy = RecoveryPolicy(clock=clock, sleep=clock.sleep, retry_delay_seconds=1)
    pauses, takeovers = [], []
    model = Model([output()])

    def reconnect(request):
        assert clock() == 10 and transport.captures == 0 and model.histories == []
        pauses.append(request)
        transport.connected = True
        control.set_mode("running")

    control._pause_request = reconnect
    result = Runner(pc_adapter(transport), model, runs_dir=tmp_path, control=control,
                    interaction=lambda request: takeovers.append(request), recovery_policy=policy).run(Task("connectivity"))
    assert result.completed and len(pauses) == 1 and takeovers == []
    assert pauses[0]["category"] == "device_disconnected" and pauses[0]["grace_seconds"] == 10
    assert transport.captures == 1 and transport.offline_tree_reads == 0
    assert "device_disconnected" in model.instructions[0]


def test_pc_transport_ready_does_not_downgrade_unknown_screen(tmp_path):
    clock, control = Clock(), ExecutionControl()
    transport = PcTransport(clock)
    transport.connected, transport.tree_readable = True, False
    takeovers, pauses = [], []

    def repair(request):
        assert request["type"] == "TAKE_OVER" and transport.captures == 0
        takeovers.append(request)
        transport.tree_readable = True
        return {"status": "resumed"}

    control._pause_request = pauses.append
    result = Runner(pc_adapter(transport), Model([output()]), runs_dir=tmp_path,
                    control=control, interaction=repair).run(Task("connectivity"))
    assert result.completed and len(takeovers) == 1 and pauses == []
    assert transport.captures == 1


def test_quoted_adb_device_not_found_is_shared_disconnect_category():
    failure = classify_device_failure(ConnectionError("device 'fixture-serial' not found"))
    assert failure.category == "device_disconnected"


def test_recovery_cannot_spend_a_second_step_or_overwrite_failed_trace(tmp_path):
    device, requests = Device(), []
    device.click_errors = [DeviceError("rejected", code="gesture_failed", context={"dispatched": False})]
    model = Model([output("CLICK", point=[200, 300]), output("CLICK", point=[500, 500])])
    result = runner(tmp_path, device, model, requests).run(Task("test", max_steps=1))
    assert result.aborted_reason == "max_steps_reached" and len(model.histories) == 1
    assert device.clicks == [] and requests == []
    trace = [json.loads(row) for row in (tmp_path / result.task_id / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(trace) == 1 and trace[0]["step"] == 1
    assert trace[0]["execution"]["error_code"] == "gesture_failed"


def test_token_exhaustion_blocks_dispatch(tmp_path):
    device = Device()
    action = output("CLICK", point=[200, 300])
    action.usage = {"input_tokens": 100, "output_tokens": 5}
    result = runner(tmp_path, device, Model([action]), max_tokens=100).run(Task("test"))
    assert result.aborted_reason == "token_budget" and device.clicks == []


def test_active_task_cannot_be_resumed_or_listed(tmp_path):
    r = runner(tmp_path, Device(), Model([]))
    r.start(Task("test", task_id="active"))
    with pytest.raises(ValueError, match="active task"):
        load_resume_checkpoint(tmp_path, "active")
    assert list_resume_checkpoints(tmp_path) == []
    r.session.close_history()
    assert load_resume_checkpoint(tmp_path, "active").status == "ERROR"


def test_service_readiness_pauses_before_any_capture_or_model(tmp_path):
    class Unready(Device):
        status = "accessibility_unavailable"

        def recovery_status(self):
            return self.status

    device, requests = Unready(), []
    model = Model([output()])
    r = runner(tmp_path, device, model, requests)
    previous = r.control._pause_request

    def ready(request):
        assert device.captures == 0 and model.histories == []
        device.status = "ready"
        previous(request)

    r.control._pause_request = ready
    assert r.run(Task("test")).completed
    assert requests[0]["category"] == "accessibility_unavailable"


def test_native_readiness_contract():
    from seetouch.device.android_native.controller import NativeAndroidController

    native = NativeAndroidController.__new__(NativeAndroidController)
    native._b = SimpleNamespace()
    assert native.recovery_status() == "ready"
    native._b.recoveryStatus = lambda: "ready"
    assert native.recovery_status() == "ready"
    native._b.recoveryStatus = lambda: "unexpected"
    assert native.recovery_status() == "accessibility_unavailable"

    def broken():
        raise RuntimeError("not connected")

    native._b.recoveryStatus = broken
    assert native.recovery_status() == "accessibility_unavailable"


def test_native_construction_during_service_loss_is_lazy_and_recoverable(monkeypatch):
    import seetouch.device.android_native.controller as module

    bridge = SimpleNamespace(isServiceReady=lambda: False,
                             recoveryStatus=lambda: "accessibility_unavailable")
    monkeypatch.setattr(module, "_bridge", lambda: bridge)
    device = module.NativeAndroidController()
    assert device._screen_geometry is None
    assert device.recovery_status() == "accessibility_unavailable"
    assert device.screen_safety().status == "unknown"


def test_model_retry_is_bounded_to_three_then_manual_continue(tmp_path):
    error = VLMAPIError("synthetic")
    error.status_code = 503
    device, requests = Device(), []
    model = Model([error] * 4 + [output()])
    result = runner(tmp_path, device, model, requests, max_model_retries=8,
                    model_retry_backoff_seconds=0).run(Task("test"))
    assert result.completed and len(model.histories) == 5 and device.captures == 2
    assert requests[0]["failures"] == 4


def test_target_reopen_limit_survives_process_rebuild(tmp_path):
    device = Device()
    device.context = "keeps stopping"
    first = runner(tmp_path, device, Model([output("CLICK", point=[200, 300])]))
    first.start(Task("test", task_id="crash-source"))
    first.step()
    first.session.mark_interrupted()
    first.session.summarize()
    assert device.opens == [device.package]
    device.context = "keeps stopping"
    result = runner(tmp_path, device, Model([])).run(Task("test", task_id="crash-child"),
                                                   resume_from="crash-source")
    assert result.aborted_reason == "target_app_recovery_failed"
    assert len(device.opens) == 1


@pytest.mark.parametrize("field,value", [("version", 999), ("task_id", "other"), ("epoch", None),
                                         ("max_steps", True), ("inflight", []),
                                         ("dispatched_fingerprints", [{}]), ("target_reopens", [None]),
                                         ("target_package", 4)])
def test_malformed_checkpoint_is_not_offered_as_resume(tmp_path, field, value):
    r = runner(tmp_path, Device(), Model([]))
    r.start(Task("test", task_id="malformed"))
    r.session.mark_interrupted()
    r.session.summarize()
    path = tmp_path / "malformed" / "checkpoint.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[field] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_resume_checkpoint(tmp_path, "malformed")
    assert list_resume_checkpoints(tmp_path) == []


def load_error_xml(message, *, retry="重试", landmark=False, clickable=False, password=False):
    node_id = "error_message" if landmark else "message"
    action = ('<node text="' + retry + '" class="android.widget.Button" clickable="true" '
              'bounds="[0,100][100,180]"/>') if retry else ""
    secret = '<node password="true" class="android.widget.EditText" bounds="[0,80][100,100]"/>' if password else ""
    return (f'<hierarchy><node text="{message}" resource-id="com.fixture:id/{node_id}" '
            f'class="android.widget.TextView" clickable="{str(clickable).lower()}" '
            f'bounds="[0,0][100,80]"/>{action}{secret}</hierarchy>')


class LoadErrorTransport(PcTransport):
    def __init__(self, message, persistent=False):
        super().__init__(Clock())
        self.connected, self.failed = True, True
        self.message, self.persistent, self.password = message, persistent, False
        self.opens = []

    def dump_hierarchy(self, **kwargs):
        if self.failed:
            return load_error_xml(self.message, password=self.password)
        return super().dump_hierarchy(**kwargs)

    def open(self, package):
        self.opens.append(package)
        if not self.persistent:
            self.failed = False


@pytest.mark.parametrize("message", ["页面加载失败", "网络连接失败，请重试", "Network error, tap to retry"])
def test_load_error_page_real_xml_adapter_reopens_once_and_explains_recovery(tmp_path, message):
    transport = LoadErrorTransport(message)
    device = pc_adapter(transport)
    device._launcher.open = transport.open
    model = Model([output()])
    result = Runner(device, model, runs_dir=tmp_path, control=ExecutionControl(),
                    action_settle_seconds=0).run(Task("connectivity"))
    assert result.completed and transport.failed is False and transport.opens == ["com.fixture"]
    assert transport.captures == 1 and len(model.instructions) == 1
    assert "target_app_load_failed" in model.instructions[0] and "已尝试一次" in model.instructions[0]
    checkpoint = json.loads((tmp_path / result.task_id / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["target_reopens"] == ["com.fixture"]


def test_persistent_load_error_page_has_one_reopen_and_corresponding_terminal_reason(tmp_path):
    transport = LoadErrorTransport("Network error, tap to retry", persistent=True)
    device = pc_adapter(transport)
    device._launcher.open = transport.open
    model = Model([])
    result = Runner(device, model, runs_dir=tmp_path, control=ExecutionControl()).run(Task("connectivity"))
    assert result.completed is False and result.aborted_reason == "target_app_load_failed"
    assert result.reason_code == "target_app_load_failed"
    assert transport.opens == ["com.fixture"] and transport.captures == 0 and model.histories == []


@pytest.mark.parametrize("message", ["打开设置检查网络，然后重试任务", "网络连接失败的处理教程", "Learn about network error recovery"])
def test_ordinary_network_prose_is_not_a_load_error_page(message):
    from seetouch.harness.nodes import nodes_from_xml, render_nodes

    assert detect_target_app_failure(message) is None
    context = render_nodes(nodes_from_xml(load_error_xml(message)), (100, 200))
    assert detect_target_app_failure(context) is None


@pytest.mark.parametrize("landmark,clickable,message", [
    (True, False, "页面加载失败"), (False, True, "Network error, tap to retry"),
])
def test_load_error_page_requires_retry_control_or_explicit_error_landmark(landmark, clickable, message):
    from seetouch.harness.nodes import nodes_from_xml, render_nodes

    context = render_nodes(nodes_from_xml(load_error_xml(message, retry=None,
                           landmark=landmark, clickable=clickable)), (100, 200))
    assert detect_target_app_failure(context) == "target_app_load_failed"
    ordinary = render_nodes(nodes_from_xml(load_error_xml("页面加载失败", retry=None)), (100, 200))
    assert detect_target_app_failure(ordinary) is None


def test_sensitive_screen_precedes_load_error_auto_reopen(tmp_path):
    transport = LoadErrorTransport("页面加载失败")
    transport.password = True
    device = pc_adapter(transport)
    device._launcher.open = transport.open
    takeovers = []

    def repair(request):
        assert request["type"] == "TAKE_OVER" and transport.opens == [] and transport.captures == 0
        takeovers.append(request)
        transport.password, transport.failed = False, False
        return {"status": "resumed"}

    result = Runner(device, Model([output()]), runs_dir=tmp_path, control=ExecutionControl(),
                    interaction=repair).run(Task("connectivity"))
    assert result.completed and len(takeovers) == 1 and transport.opens == []


@pytest.mark.parametrize("phase", ["inspection", "screenshot_guard"])
def test_pc_disconnect_between_ready_probe_and_unknown_inspection_uses_grace(tmp_path, phase):
    from adbutils.errors import AdbError
    from seetouch.device.android.controller import AndroidController

    clock, control = Clock(), ExecutionControl()

    class RaceTransport(PcTransport):
        tree_loss_injected = False

        def dump_hierarchy(self, **kwargs):
            if phase == "inspection" and not self.tree_loss_injected:
                self.tree_loss_injected, self.connected = True, False
            if not self.connected:
                self.offline_tree_reads += 1
                raise AdbError("device 'fixture-serial' not found")
            return super().dump_hierarchy(**kwargs)

    class RaceController(AndroidController):
        screenshot_loss_injected = False

        def screenshot(self):
            if phase == "screenshot_guard" and not self.screenshot_loss_injected:
                self.screenshot_loss_injected, self._d.connected = True, False
            return super().screenshot()

    transport = RaceTransport(clock)
    transport.connected = True
    device = pc_adapter(transport, RaceController)
    model, pauses, takeovers = Model([output()]), [], []

    def reconnect(request):
        assert clock() == 10 and transport.captures == 0 and model.histories == []
        pauses.append(request)
        transport.connected = True
        control.set_mode("running")

    control._pause_request = reconnect
    policy = RecoveryPolicy(clock=clock, sleep=clock.sleep, retry_delay_seconds=1)
    result = Runner(device, model, runs_dir=tmp_path, control=control,
                    interaction=lambda request: takeovers.append(request), recovery_policy=policy).run(Task("connectivity"))
    assert result.completed and takeovers == [] and len(pauses) == 1
    assert pauses[0]["category"] == "device_disconnected" and not pauses[0]["dispatch_unknown"]
    assert transport.offline_tree_reads == 1 and transport.captures == 1


@pytest.mark.parametrize("max_steps", [1, 5])
def test_raw_adb_dispatch_error_retains_unknown_execution_and_step_budget(tmp_path, max_steps):
    from adbutils.errors import AdbError

    clock, control = Clock(), ExecutionControl()

    class DispatchTransport(PcTransport):
        received_clicks = 0

        def click(self, *_):
            self.received_clicks += 1
            self.connected = False
            raise AdbError("device 'fixture-serial' not found after request")

    transport = DispatchTransport(clock)
    transport.connected = True
    device = pc_adapter(transport)
    model = Model([output("CLICK", point=[100, 200]), output()])
    pauses = []

    def reconnect(request):
        assert clock() == 0 and request["dispatch_unknown"] is True
        pauses.append(request)
        transport.connected = True
        control.set_mode("running")

    control._pause_request = reconnect
    policy = RecoveryPolicy(clock=clock, sleep=clock.sleep, retry_delay_seconds=1)
    result = Runner(device, model, runs_dir=tmp_path, control=control, recovery_policy=policy,
                    action_settle_seconds=0, validate_effects=False).run(Task("connectivity", max_steps=max_steps))
    records = HistoryStore(tmp_path).get_detail(result.task_id)["steps"]
    assert records[0]["execution"]["dispatched"] is True
    assert records[0]["execution"]["effect"] == "not_checked"
    assert records[0]["execution"]["error_code"] == "device_disconnected"
    assert transport.received_clicks == 1
    if max_steps == 1:
        assert result.aborted_reason == "max_steps_reached" and len(model.histories) == 1
        assert pauses == [] and len(records) == 1
    else:
        assert result.completed and len(pauses) == 1 and len(model.histories) == 2
        assert "结果不确定" in model.instructions[1]


@pytest.mark.parametrize("response_lost", [False, True])
def test_popup_transport_loss_retains_dispatched_result_without_automatic_replay(tmp_path, response_lost):
    from adbutils.errors import AdbError

    clock, control = Clock(), ExecutionControl()

    class PopupTransport(PcTransport):
        received_clicks = 0
        popup_visible = True

        def dump_hierarchy(self, **kwargs):
            if self.popup_visible:
                return ('<hierarchy><node text="发现新版本" class="android.widget.TextView" bounds="[0,20][100,80]"/>'
                        '<node text="稍后" class="android.widget.Button" clickable="true" bounds="[0,100][100,180]"/></hierarchy>')
            return super().dump_hierarchy(**kwargs)

        def click(self, *_):
            self.received_clicks += 1
            self.connected = False
            self.popup_visible = response_lost
            if response_lost:
                raise AdbError("device 'fixture-serial' not found after dismissal")

    transport = PopupTransport(clock)
    transport.connected = True
    device = pc_adapter(transport)
    pauses = []

    def reconnect(request):
        assert clock() == (0 if response_lost else 10)
        pauses.append(request)
        transport.connected = True
        control.set_mode("running")

    control._pause_request = reconnect
    policy = RecoveryPolicy(clock=clock, sleep=clock.sleep, retry_delay_seconds=1)
    result = Runner(device, Model([output()]), runs_dir=tmp_path, control=control,
                    recovery_policy=policy, action_settle_seconds=0).run(Task("connectivity"))
    events = HistoryStore(tmp_path).get_detail(result.task_id)["events"]
    popup = next(event for event in events if event.get("type") == "popup")
    assert result.completed and transport.received_clicks == 1 and len(pauses) == 1
    assert popup["execution"]["dispatched"] is True and popup["execution"]["effect"] == "not_checked"
    assert pauses[0]["dispatch_unknown"] is response_lost
