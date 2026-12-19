"""Current-main recovery contracts; real Runner/storage/control, isolated I/O.

Reuse the existing recovery boundary doubles so the two suites exercise the
same PC adapter contract. No Android device, network or model service is used.
"""
from __future__ import annotations

import json
import threading

import pytest

from seetouch.core.action import Action
from seetouch.core.control import ExecutionControl, RunStopped
from seetouch.core.recovery import RecoveryPolicy, list_resume_checkpoints, load_resume_checkpoint
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.history import HistoryStore
from seetouch.safety.guard import Guard
from seetouch.safety.screen import ScreenSafety

from tests.unit.test_recovery import Clock, Device, Model, PcTransport, output, pc_adapter, runner


def events(runs_dir, task_id):
    return HistoryStore(runs_dir).get_detail(task_id)["events"]


def test_pc_reconnect_does_not_release_an_acknowledged_pause(tmp_path):
    clock, control = Clock(), ExecutionControl()
    transport, model = PcTransport(clock), Model([output()])
    paused, results, errors = threading.Event(), [], []

    def acknowledge(request):
        assert request["category"] == "device_disconnected"
        assert request["auto_resume"] is False and clock() == 10
        paused.set()

    control._pause_request = acknowledge
    r = Runner(pc_adapter(transport), model, runs_dir=tmp_path, control=control,
               recovery_policy=RecoveryPolicy(clock=clock, sleep=clock.sleep,
                                              retry_delay_seconds=1))

    def run():
        try:
            results.append(r.run(Task("connectivity", task_id="pc-manual-resume")))
        except Exception as exc:
            errors.append(exc)
            paused.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        assert paused.wait(5), "Runner did not acknowledge recovery pause"
        assert not errors
        transport.connected = True
        assert r.device.recovery_status() == "ready"
        assert control.snapshot()[0] == "paused"
        assert thread.is_alive() and model.histories == [] and transport.captures == 0
        control.set_mode("running")
        thread.join(5)
        assert not thread.is_alive() and not errors and results[0].completed
        assert transport.captures == 1 and len(model.histories) == 1
        assert [event["type"] for event in events(tmp_path, results[0].task_id)
                if event["type"] in {"recovery_pause", "recovery_resumed"}] == [
                    "recovery_pause", "recovery_resumed"]
    finally:
        control.set_mode("stopped")
        thread.join(5)
        assert not thread.is_alive(), "Test worker did not stop"


def test_stop_during_pc_disconnect_grace_prevents_pause_and_capture(tmp_path):
    clock, control = Clock(), ExecutionControl()
    transport, model, pauses = PcTransport(clock), Model([]), []
    control._pause_request = pauses.append

    def stop_during_wait(seconds):
        clock.sleep(seconds)
        control.set_mode("stopped")

    result = Runner(pc_adapter(transport), model, runs_dir=tmp_path, control=control,
                    recovery_policy=RecoveryPolicy(clock=clock, sleep=stop_during_wait,
                                                   retry_delay_seconds=1)).run(Task("connectivity"))
    assert result.aborted_reason == "user_stopped" and result.status == "STOPPED"
    assert 0 < clock() < 1 and pauses == []
    assert transport.captures == 0 and model.histories == []
    assert list_resume_checkpoints(tmp_path) == []
    control.set_mode("running")
    with pytest.raises(RunStopped):
        control.checkpoint()


def test_stop_interrupts_configured_long_recovery_delay(tmp_path):
    clock, control = Clock(), ExecutionControl()
    transport, model, waits = PcTransport(clock), Model([]), []

    def stop_at_wait_start(seconds):
        waits.append(seconds)
        control.set_mode("stopped")
        clock.sleep(seconds)

    policy = RecoveryPolicy(clock=clock, sleep=stop_at_wait_start, retry_delay_seconds=30)
    result = Runner(pc_adapter(transport), model, runs_dir=tmp_path, control=control,
                    recovery_policy=policy).run(Task("connectivity"))
    assert result.aborted_reason == "user_stopped"
    assert len(waits) == 1 and 0 < clock() < policy.retry_delay_seconds
    assert transport.captures == 0 and model.histories == []


@pytest.mark.parametrize("status", ["sensitive", "unknown"])
def test_pc_reconnect_rechecks_screen_safety_before_capture(tmp_path, status):
    class ScreenAfterReconnect(Device):
        connected = False
        check = ScreenSafety("clear")

        def recovery_status(self):
            return "ready" if self.connected else "device_disconnected"

        def screen_safety(self):
            return self.check

    device, model, takeovers = ScreenAfterReconnect(), Model([]), []
    r = runner(tmp_path, device, model,
               interaction=lambda request: takeovers.append(request) or {"status": "stopped"})

    def reconnect(request):
        assert request["category"] == "device_disconnected"
        device.connected, device.check = True, ScreenSafety(status)
        r.control.set_mode("running")

    r.control._pause_request = reconnect
    result = r.run(Task("connectivity"))
    assert result.aborted_reason == "user_stopped"
    assert len(takeovers) == 1 and takeovers[0]["type"] == "TAKE_OVER"
    assert device.captures == 0 and model.histories == [] and device.opens == []
    assert any(event.get("type") == "sensitive_screen" and event["status"] == status
               for event in events(tmp_path, result.task_id))


@pytest.mark.parametrize("context", ["app keeps stopping", "app isn't responding"])
@pytest.mark.parametrize("status", ["sensitive", "unknown"])
def test_screen_safety_precedes_crash_or_anr_reopen(tmp_path, context, status):
    class UnsafeDevice(Device):
        def screen_safety(self):
            return ScreenSafety(status)

    device, model, takeovers = UnsafeDevice(), Model([]), []
    device.context = context
    result = runner(tmp_path, device, model, interaction=lambda request:
                    takeovers.append(request) or {"status": "stopped"}).run(Task("test"))
    assert result.aborted_reason == "user_stopped"
    assert len(takeovers) == 1 and device.opens == []
    assert device.captures == 0 and model.histories == []


@pytest.mark.parametrize("context", ["app keeps stopping", "app isn't responding"])
@pytest.mark.parametrize("mode", ["exception", "wrong_foreground", "persistent"])
def test_target_reopen_failure_is_terminal_and_never_retried(tmp_path, context, mode):
    class FailedReopen(Device):
        def open_app(self, app):
            self.opens.append(app)
            if mode == "exception":
                raise RuntimeError("synthetic launch failure")
            if mode == "wrong_foreground":
                self.package = "com.example.other"

    device, model = FailedReopen(), Model([])
    device.context = context
    r = runner(tmp_path, device, model)
    result = r.run(Task("test"))
    assert not result.completed and result.aborted_reason == "target_app_recovery_failed"
    assert device.opens == ["com.example.target"]
    assert device.captures == 0 and model.histories == []
    detail = HistoryStore(tmp_path).get_detail(result.task_id)
    assert detail["task"]["status"] == "ABORTED"
    assert len([event for event in detail["events"] if event["type"] == "target_app_reopen"]) == 1
    assert list_resume_checkpoints(tmp_path) == []


@pytest.mark.parametrize("context", ["app keeps stopping", "app isn't responding"])
def test_stop_during_target_reopen_prevents_observation_and_prediction(tmp_path, context):
    control = ExecutionControl()

    class StopDuringReopen(Device):
        def open_app(self, app):
            super().open_app(app)
            control.set_mode("stopped")

    device, model = StopDuringReopen(), Model([])
    device.context = context
    result = Runner(device, model, runs_dir=tmp_path, control=control).run(Task("test"))
    assert result.aborted_reason == "user_stopped" and device.opens == [device.package]
    assert device.captures == 0 and model.histories == []
    assert list_resume_checkpoints(tmp_path) == []


@pytest.mark.parametrize("context", ["app keeps stopping", "app isn't responding"])
def test_stop_during_second_target_fault_precedes_reopen_limit(tmp_path, context):
    class StopOnFaultRead(Device):
        stop_on_read = False

        def ui_context(self):
            if self.stop_on_read:
                self.control.set_mode("stopped")
            return self.context

    device, model = StopOnFaultRead(), Model([output("CLICK", point=[200, 300])])
    device.context = context
    r = runner(tmp_path, device, model, adaptive_settle=False)
    device.control = r.control
    r.start(Task("test", task_id="stop-before-reopen-limit"))
    assert not r.step().terminal and device.opens == [device.package]
    device.context, device.stop_on_read = context, True
    result = r.step()
    summary = r.session.summarize()
    assert result.terminal_reason == "user_stopped"
    assert summary.status == "STOPPED" and summary.aborted_reason == "user_stopped"
    assert device.opens == [device.package] and len(model.histories) == 1
    assert list_resume_checkpoints(tmp_path) == []


def test_process_resume_requires_new_confirmation_with_same_guard(tmp_path):
    confirmations = []
    replies = iter([True, False])
    guard = Guard(request_fn=lambda request:
                  confirmations.append(request) or {"approved": next(replies)})
    first_device = Device()
    first = runner(tmp_path, first_device,
                   Model([output("CLICK", "发送消息", point=[500, 500], risk="high")]), guard=guard)
    first.start(Task("test", task_id="approved-source"))
    assert not first.step().terminal and first_device.clicks == [(500, 500)]
    first.session.dispatch_started(Action("CLICK", {"point": [900, 900]}), "uncertain-marker")
    first.session.mark_interrupted()
    first.session.summarize()
    checkpoint = load_resume_checkpoint(tmp_path, "approved-source")
    device, model = Device(), Model([output("CLICK", "发送消息", point=[500, 500], risk="high")])
    resumed = runner(tmp_path, device, model, guard=guard)
    resumed.start(Task("test", task_id="approved-child"), resume_from="approved-source")
    assert resumed.guard.last_decision == {}
    # Retain the unknown-effect marker through repeated restarts, without
    # restoring parameters or an executable prediction/approval.
    assert resumed.session._inflight == checkpoint.inflight
    assert set(resumed.session._inflight) == {"action_type", "dispatched"}
    step = resumed.step()
    resumed.session.summarize()
    assert step.terminal_reason == "user_denied" and device.clicks == []
    assert device.captures == 1 and len(model.histories) == 1
    assert resumed.session.epoch != checkpoint.epoch
    assert len(confirmations) == 2 and confirmations[1]["repeated_sensitive_action"] is True
    assert confirmations[1]["repeat_warning"]
    assert confirmations[1]["screenshot_path"] != confirmations[0]["screenshot_path"]
    assert "结果不确定" in model.instructions[0] and "旧批准均已失效" in model.instructions[0]
    child_events = events(tmp_path, "approved-child")
    assert [event["approved"] for event in child_events if event["type"] == "confirmation"] == [False]
    trace = [json.loads(row) for row in (tmp_path / "approved-child" / "trace.jsonl").read_text(
        encoding="utf-8").splitlines()]
    assert trace[0]["historical_context"] is True
    assert trace[-1]["step"] == 2 and trace[-1]["execution_success"] is None


def test_process_resume_discards_prediction_approved_at_interruption(tmp_path):
    state = {"mode": "running", "revision": 0, "events": []}
    # Exercise Python's owner-snapshot boundary. The owner has paused after
    # confirmation and then requested restart; Kotlin event delivery is not
    # exercised here. Stopped is translated before history records it.
    control = ExecutionControl(lambda: {**state, "events": state.pop("events", [])})
    confirmations = []

    def confirm(request):
        confirmations.append(request)
        if len(confirmations) == 1:
            state.update(mode="stopped", revision=2, restart_requested=True,
                         events=[{"type": "paused", "revision": 1},
                                 {"type": "stopped", "revision": 2}])
            return {"approved": True}
        return {"approved": False}

    guard, device = Guard(request_fn=confirm), Device()
    first_model = Model([output("CLICK", "发送消息", point=[100, 200], risk="high")])
    first = Runner(device, first_model, runs_dir=tmp_path, control=control, guard=guard,
                   action_settle_seconds=0, validate_effects=False)
    result = first.run(Task("test", task_id="pending-approved-source"))
    assert result.status == "INTERRUPTED" and result.aborted_reason == "process_interrupted"
    assert device.clicks == [] and guard.last_decision["approved"] is True
    checkpoint = load_resume_checkpoint(tmp_path, result.task_id)
    assert checkpoint.current_step == 0 and checkpoint.inflight is None
    device, model = Device(), Model([output("CLICK", "发送消息", point=[600, 700], risk="high")])
    resumed = runner(tmp_path, device, model, guard=guard)
    resumed.start(Task("test", task_id="pending-approved-child"), resume_from=result.task_id)
    assert guard.last_decision == {}
    step = resumed.step()
    resumed.session.summarize()
    assert step.terminal_reason == "user_denied" and device.clicks == []
    assert device.captures == 1 and len(model.histories) == 1 and model.histories[0] == []
    assert len(confirmations) == 2
    assert confirmations[1]["parameters"]["point"] == [600, 700]
    assert not confirmations[1]["repeated_sensitive_action"]
    assert [event["approved"] for event in events(tmp_path, "pending-approved-child")
            if event["type"] == "confirmation"] == [False]


@pytest.mark.parametrize("source_fault,resumed_fault", [
    ("app keeps stopping", "app isn't responding"),
    ("app isn't responding", "app keeps stopping"),
    ("app isn't responding", "app isn't responding"),
])
def test_reopen_limit_survives_new_device_and_changed_failure_category(
        tmp_path, source_fault, resumed_fault):
    first_device = Device()
    first_device.context = source_fault
    first = runner(tmp_path, first_device, Model([output("CLICK", point=[200, 300])]))
    first.start(Task("test", task_id="reopened-source"))
    assert not first.step().terminal and first_device.opens == [first_device.package]
    first.session.mark_interrupted()
    first.session.summarize()
    device, model = Device(), Model([])
    device.context = resumed_fault
    result = runner(tmp_path, device, model).run(
        Task("test", task_id="reopened-child"), resume_from="reopened-source")
    assert result.aborted_reason == "target_app_recovery_failed"
    assert device.opens == [] and device.captures == 0 and model.histories == []
    child_checkpoint = json.loads((tmp_path / "reopened-child" / "checkpoint.json").read_text(
        encoding="utf-8"))
    assert child_checkpoint["target_reopens"] == [device.package]


@pytest.mark.parametrize("kwargs", [
    {"grace_seconds": float("nan")}, {"grace_seconds": float("inf")},
    {"retry_delay_seconds": float("nan")}, {"retry_delay_seconds": float("inf")},
    {"max_device_failures": float("nan")}, {"max_device_failures": float("inf")},
])
def test_nonfinite_recovery_limits_are_rejected_before_start(kwargs):
    # NaN grace never expires; infinity turns a bounded recovery into an
    # unbounded loop. Reject these before a Runner can enter device recovery.
    with pytest.raises(ValueError, match="Invalid recovery policy"):
        RecoveryPolicy(**kwargs)
