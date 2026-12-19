"""Checkpoint faults exercise real storage/Runner paths, never a live device/model."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
from seetouch.core.exceptions import DeviceError
from seetouch.core import recovery
from seetouch.core.runner import Runner
from seetouch.core.session import CheckpointWriteError, Session
from seetouch.core.task import Task
from seetouch.history import HistoryStore
from seetouch.safety.screen import ScreenSafety


class Device:
    def __init__(self):
        self.clicks = []
        self.opens = []
        self.captures = 0
        self.context = ""

    def screen_safety(self):
        return ScreenSafety("clear")

    def screenshot(self):
        self.captures += 1
        return Image.new("RGB", (100, 200))

    def screen_size(self):
        return 100, 200

    def current_app(self):
        return "com.example.target"

    def ui_context(self):
        return self.context

    def click(self, x, y):
        self.clicks.append((x, y))

    def open_app(self, target):
        self.opens.append(target)
        self.context = ""


class Model:
    def __init__(self, *actions):
        self.actions = list(actions)
        self.instructions = []
        self.histories = []

    def predict(self, instruction, screenshot, history):
        self.instructions.append(instruction)
        self.histories.append(list(history))
        return ActionOutput(self.actions.pop(0))


def make_runner(tmp_path, device=None, model=None, **kwargs):
    return Runner(device or Device(), model or Model(Action("COMPLETE")), runs_dir=tmp_path,
                  action_settle_seconds=0, validate_effects=False, **kwargs)


def inject_failure(monkeypatch, condition, message="injected checkpoint storage fault"):
    original = recovery.write_checkpoint

    def write(root, payload):
        if condition(payload):
            raise OSError(message)
        return original(root, payload)

    monkeypatch.setattr(recovery, "write_checkpoint", write)


def trace(session):
    return [json.loads(line) for line in session.trace_path.read_text(encoding="utf-8").splitlines()]


def test_normal_checkpoint_and_dispatch_remain_compatible(tmp_path):
    device, model = Device(), Model(Action("CLICK", {"point": [20, 30]}), Action("COMPLETE"))
    r = make_runner(tmp_path, device, model)
    r.start(Task("检查页面", task_id="normal"))
    assert r.session.checkpoint() is True
    step = r.step()
    assert step.execution_success is True and not step.terminal
    assert device.clicks == [(20, 30)] and r._ledger.last.outcome == "ok"
    assert not r.session.checkpoint_failed
    assert r.step().terminal
    result = r.session.summarize()
    assert result.completed and result.history_status == "saved"


@pytest.mark.parametrize("operation", ["fsync", "replace"])
def test_failed_atomic_save_retains_previous_checkpoint_and_cleans_temporary(tmp_path, monkeypatch, operation):
    s = Session(Task("fixture", task_id="atomic"), tmp_path)
    path = s.dir / "checkpoint.json"
    previous = path.read_bytes()

    def fail(*_):
        raise OSError("injected atomic write failure")

    # Limit the low-level fault to checkpoint I/O, not HistoryStore/pytest I/O.
    monkeypatch.setattr(recovery, "os", SimpleNamespace(
        fsync=fail if operation == "fsync" else recovery.os.fsync,
        replace=fail if operation == "replace" else recovery.os.replace))
    assert s.checkpoint("PAUSED", "fixture") is False
    assert s.checkpoint_failed and path.read_bytes() == previous
    assert list(s.dir.glob(".checkpoint-*.tmp")) == []
    s.close_history()  # Cleanup remains best effort.


def test_write_ahead_failure_rolls_back_only_new_fingerprint_and_preserves_prior_uncertainty(tmp_path, monkeypatch):
    s = Session(Task("fixture", task_id="rollback"), tmp_path)
    s.dispatch_started(Action("CLICK"), "earlier")
    previous = dict(s._inflight)
    inject_failure(monkeypatch, lambda _: True)
    for fingerprint in ("new", "earlier"):
        with pytest.raises(CheckpointWriteError) as failure:
            s.dispatch_started(Action("TYPE", {"text": "fixture"}), fingerprint)
        assert failure.value.dispatched is False
        assert failure.value.action.type == "TYPE"
        assert s._inflight == previous
    assert s.dispatched_fingerprints == {"earlier"}
    s.close_history()


def test_initial_save_failure_stops_start_and_releases_history(tmp_path, monkeypatch):
    r = make_runner(tmp_path)
    inject_failure(monkeypatch, lambda _: True)
    with pytest.raises(CheckpointWriteError, match="initialization"):
        r.start(Task("fixture", task_id="initial"))
    assert r.is_finished and r.device.captures == 0
    assert r.device.clicks == [] and r.reasoner.instructions == []
    detail = HistoryStore(tmp_path).get_detail("initial")
    assert not detail["task"]["active"]
    assert detail["task"]["status"] == "ABORTED"
    assert json.loads(r.session.summary_path.read_text(encoding="utf-8"))["history_status"] == "partial"


def test_required_write_failure_is_not_device_recovery_or_dispatch(tmp_path, monkeypatch):
    r = make_runner(tmp_path, model=Model(Action("CLICK", {"point": [20, 30]})))
    r.start(Task("fixture", task_id="before"))
    inject_failure(monkeypatch, lambda p: p["inflight"] is not None)
    step = r.step()
    assert step.terminal_reason == "checkpoint_write_failed"
    assert step.action.type == "CLICK" and step.execution_success is False
    assert r.device.clicks == [] and r._ledger.last.outcome == "rejected"
    record = trace(r.session)[-1]
    assert record["execution"]["dispatched"] is False
    assert "device_recovery_required" not in record["notes"]
    summary = r.session.summarize()
    assert not summary.completed and summary.reason_code == "checkpoint_write_failed"


@pytest.mark.parametrize("transient", [False, True])
def test_after_action_failure_preserves_success_and_ledger_and_stops_next_action(tmp_path, monkeypatch, transient):
    r = make_runner(tmp_path, model=Model(Action("CLICK", {"point": [20, 30]}),
                                         Action("CLICK", {"point": [40, 50]})))
    r.start(Task("fixture", task_id="after"))
    failures = []

    def fail_after_action(payload):
        fail = bool(r.device.clicks) and payload["inflight"] is None and (not transient or not failures)
        if fail:
            failures.append(payload["status"])
        return fail

    inject_failure(monkeypatch, fail_after_action)
    step = r.step()
    assert step.terminal_reason == "checkpoint_write_failed"
    assert step.action.type == "CLICK" and step.execution_success is True
    assert r.device.clicks == [(20, 30)] and len(r.reasoner.instructions) == 1
    assert r._ledger.last.outcome == "ok"
    assert trace(r.session)[-1]["execution"]["dispatched"] is True
    with pytest.raises(RuntimeError, match="finished"):
        r.step()
    summary = r.session.summarize()
    assert not summary.completed and summary.history_status == "partial"
    assert "checkpoint_write_failed" in summary.history_error
    with pytest.raises(ValueError, match="not resumable"):
        recovery.load_resume_checkpoint(tmp_path, "after")


@pytest.mark.parametrize("dispatched", [True, False])
@pytest.mark.parametrize("interactive", [True, False])
def test_dispatch_fault_and_result_save_failure_finish_original_step_without_recovery(
        tmp_path, monkeypatch, dispatched, interactive):
    device, control, requests = Device(), ExecutionControl(), []
    calls = []

    def dispatch_fault(x, y):
        calls.append((x, y))
        raise DeviceError("injected response loss" if dispatched else "injected rejection",
                          code="gesture_failed", context={} if dispatched else {"dispatched": False})

    def resume(request):
        requests.append(request)
        control.set_mode("running")

    device.click = dispatch_fault
    control._pause_request = resume
    r = make_runner(tmp_path, device, Model(Action("CLICK", {"point": [20, 30]})),
                    control=control if interactive else None)
    r.start(Task("fixture", task_id="combined"))
    failed = []

    def lose_result_once(payload):
        if payload["current_step"] == 1 and not failed:
            failed.append(True)
            return True
        return False

    inject_failure(monkeypatch, lose_result_once)
    step = r.step()
    assert step.terminal_reason == "checkpoint_write_failed" and step.step == 1
    assert step.action.type == "CLICK" and step.execution_success is False
    assert calls == [(20, 30)] and requests == []
    assert len(r.session.history) == 1 and len(r._ledger.entries) == 1
    assert r._ledger.last.action == "CLICK"
    assert r._ledger.last.outcome == ("failed" if dispatched or not interactive else "rejected")
    assert trace(r.session)[0]["execution"]["dispatched"] is dispatched
    r.session.summarize()


def test_failure_before_next_step_does_not_return_previous_success_again(tmp_path, monkeypatch):
    r = make_runner(tmp_path, model=Model(Action("CLICK", {"point": [20, 30]})))
    r.start(Task("fixture", task_id="next-step"))
    assert r.step().execution_success is True
    inject_failure(monkeypatch, lambda p: p["status"] == "PAUSED")
    r.session.record_interaction({"type": "paused", "reason": "fixture storage fault"})
    step = r.step()
    assert step.step == 2 and step.action.type == "WAIT" and step.execution_success is False
    assert step.terminal_reason == "checkpoint_write_failed"
    assert r.device.clicks == [(20, 30)] and len(r.reasoner.instructions) == 1
    r.session.summarize()


@pytest.mark.parametrize("action,status,completed,reason", [
    ("COMPLETE", "COMPLETED", True, "completed"),
    ("FAIL", "ABORTED", False, "model_unable"),
])
def test_terminal_save_failure_keeps_execution_outcome_and_discloses_partial_storage(
        tmp_path, monkeypatch, action, status, completed, reason):
    r = make_runner(tmp_path, model=Model(Action(action)))
    r.start(Task("fixture", task_id="terminal"))
    inject_failure(monkeypatch, lambda p: p["status"] == status)
    step = r.step()
    assert step.terminal_reason == reason and "checkpoint_write_failed" in step.notes
    summary = r.session.summarize()
    assert summary.completed is completed and summary.terminal_reason == reason
    assert summary.history_status == "partial" and "checkpoint_write_failed" in summary.history_error
    assert json.loads((r.session.dir / "checkpoint.json").read_text(encoding="utf-8"))["status"] == "RUNNING"
    with pytest.raises(ValueError, match="History task is not resumable"):
        recovery.load_resume_checkpoint(tmp_path, "terminal")


def test_finally_save_failure_does_not_mask_original_error_and_releases_task(tmp_path, monkeypatch):
    s = Session(Task("fixture", task_id="finally"), tmp_path)
    inject_failure(monkeypatch, lambda _: True)
    with pytest.raises(ValueError, match="original worker error"):
        try:
            raise ValueError("original worker error")
        finally:
            s.close_history()
    assert not HistoryStore(tmp_path).get_detail("finally")["task"]["active"]
    assert s.checkpoint_failed


def test_checkpoint_error_logs_and_domain_exception_do_not_leak_historical_pii(tmp_path, monkeypatch, caplog):
    s = Session(Task("fixture", task_id="privacy"), tmp_path)
    inject_failure(monkeypatch, lambda _: True,
                   "historical.user@example.com phone=13800138000 password=fixture-password")
    with pytest.raises(CheckpointWriteError) as error:
        s.dispatch_started(Action("CLICK"))
    assert "checkpoint_write_failed" in caplog.text
    for private in ("historical.user@example.com", "13800138000", "fixture-password"):
        assert private not in caplog.text + str(error.value)
    s.close_history()


def test_old_checkpoint_uncertainty_survives_repeated_restart_without_replay_or_approval(tmp_path):
    source = Session(Task("fixture", task_id="old"), tmp_path)
    source.record_interaction({"type": "sensitive_confirmation", "approved": True})
    source.dispatch_started(Action("CLICK", {"point": [90, 90]}), "old-fingerprint")
    source.close_history()
    first = make_runner(tmp_path)
    first.start(Task("", task_id="child"), resume_from="old")
    assert first.device.captures == 0 and first.device.clicks == []
    assert first.session._inflight == {"action_type": "CLICK", "dispatched": "unknown"}
    assert first.guard.last_decision == {}
    first.session.close_history()
    checkpoint = recovery.load_resume_checkpoint(tmp_path, "child")
    assert checkpoint.inflight["dispatched"] == "unknown"
    second = make_runner(tmp_path)
    result = second.run(Task("", task_id="grandchild"), resume_from="child")
    assert result.completed and second.device.captures == 1 and second.device.clicks == []
    assert "结果不确定" in second.reasoner.instructions[0]
    assert "旧批准均已失效" in second.reasoner.instructions[0]
    assert second.guard.last_decision == {}
    assert "old-fingerprint" in second.session.dispatched_fingerprints


def test_stale_checkpoint_after_action_uses_recorded_result_as_context_without_replay(tmp_path, monkeypatch):
    r = make_runner(tmp_path, model=Model(Action("CLICK", {"point": [20, 30]})))
    r.start(Task("fixture", task_id="stale"))
    with monkeypatch.context() as fault:
        inject_failure(fault, lambda p: bool(r.device.clicks) and p["inflight"] is None)
        assert r.step().execution_success is True
        # Simulate worker death before summarize commits the terminal lifecycle.
        r.session.close_history()
    checkpoint = recovery.load_resume_checkpoint(tmp_path, "stale")
    assert checkpoint.inflight and checkpoint.steps[-1]["execution"]["dispatched"] is True
    resumed = make_runner(tmp_path)
    result = resumed.run(Task("", task_id="stale-child"), resume_from="stale")
    assert result.completed and resumed.device.captures == 1 and resumed.device.clicks == []
    record = resumed.reasoner.histories[0][-1]
    assert record.execution_success is True and record.execution_result["dispatched"] is True
    assert "historical_context_only" in record.notes


def test_failed_restore_save_blocks_new_epoch_before_any_device_operation(tmp_path, monkeypatch):
    old = Session(Task("fixture", task_id="restore-old"), tmp_path)
    old.close_history()
    r = make_runner(tmp_path)
    inject_failure(monkeypatch, lambda p: p["parent_task_id"] == "restore-old")
    with pytest.raises(CheckpointWriteError, match="initialization"):
        r.start(Task("", task_id="restore-new"), resume_from="restore-old")
    assert r.device.captures == 0 and r.device.clicks == [] and r.is_finished
    assert not HistoryStore(tmp_path).get_detail("restore-new")["task"]["active"]


@pytest.mark.parametrize("after", [False, True])
def test_target_reopen_has_required_write_and_truthful_post_action_failure(tmp_path, monkeypatch, after):
    device = Device()
    device.context = "keeps stopping"
    r = make_runner(tmp_path, device)
    r.start(Task("fixture", task_id="reopen"))
    inject_failure(monkeypatch, lambda p: (bool(device.opens) and p["inflight"] is None) if after
                   else bool(p["inflight"] and p["inflight"]["action_type"] == "OPEN"))
    step = r.step()
    assert step.terminal_reason == "checkpoint_write_failed" and step.action.type == "OPEN"
    assert step.execution_success is after
    assert device.opens == (["com.example.target"] if after else [])
    assert device.captures == 0 and r.reasoner.instructions == []
    assert trace(r.session)[-1]["execution"]["dispatched"] is after
    r.session.summarize()


POPUP = '\n'.join([
    '- text="发现新版本" desc="" id="" class="TextView" center=[50,20] bounds=[0,0,100,40] flags=-',
    '- text="立即更新" desc="" id="" class="android.widget.Button" center=[20,100] bounds=[0,80,40,120] flags=click',
    '- text="以后再说" desc="" id="" class="android.widget.Button" center=[70,100] bounds=[50,80,90,120] flags=click',
])


@pytest.mark.parametrize("after", [False, True])
def test_popup_dispatch_has_required_write_and_truthful_post_action_failure(tmp_path, monkeypatch, after):
    device = Device()
    device.context = POPUP
    r = make_runner(tmp_path, device)
    r.start(Task("fixture", task_id="popup"))
    inject_failure(monkeypatch, lambda p: (bool(device.clicks) and p["inflight"] is None) if after
                   else bool(p["inflight"] and p["inflight"]["action_type"] == "CLICK"))
    step = r.step()
    assert step.terminal_reason == "checkpoint_write_failed" and step.action.type == "CLICK"
    assert step.execution_success is after
    assert device.clicks == ([(70, 100)] if after else [])
    assert device.captures == 0 and r.reasoner.instructions == []
    assert trace(r.session)[-1]["execution"]["dispatched"] is after
    r.session.summarize()


def test_popup_post_click_control_checkpoint_failure_preserves_actual_click(tmp_path, monkeypatch):
    device, control = Device(), ExecutionControl()
    device.context = POPUP
    r = make_runner(tmp_path, device, control=control)
    r.start(Task("fixture", task_id="popup-control"))
    original_click = device.click

    def click_and_lose_state_write(x, y):
        original_click(x, y)
        inject_failure(monkeypatch, lambda p: p["status"] == "PAUSED")
        r.session.record_interaction({"type": "paused", "reason": "injected control storage fault"})

    monkeypatch.setattr(device, "click", click_and_lose_state_write)
    step = r.step()
    assert step.terminal_reason == "checkpoint_write_failed"
    assert step.action.type == "CLICK" and step.execution_success is True
    assert device.clicks == [(70, 100)] and r._ledger.last.outcome == "ok"
    assert trace(r.session)[-1]["execution"]["dispatched"] is True
    r.session.summarize()


@pytest.mark.parametrize("dispatched", [True, False])
def test_popup_response_fault_and_save_failure_preserve_dispatch_uncertainty(tmp_path, monkeypatch, dispatched):
    device, attempts = Device(), []
    device.context = POPUP

    def response_fault(x, y):
        attempts.append((x, y))
        raise DeviceError("injected popup response fault", code="gesture_failed",
                          context={} if dispatched else {"dispatched": False})

    device.click = response_fault
    r = make_runner(tmp_path, device)
    r.start(Task("fixture", task_id="popup-response"))
    inject_failure(monkeypatch, lambda p: bool(attempts) and p["inflight"] is None)
    step = r.step()
    assert step.step == 1 and step.action.type == "CLICK" and step.execution_success is False
    assert step.terminal_reason == "checkpoint_write_failed" and attempts == [(70, 100)]
    assert r.reasoner.instructions == []
    assert trace(r.session)[0]["execution"]["dispatched"] is dispatched
    if dispatched:
        assert "dispatch_result_unknown" in step.notes
    r.session.summarize()


@pytest.fixture
def android_entry(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[2] / "android/app/src/main/python/seetouchapp/task_entry.py"
    spec = importlib.util.spec_from_file_location("android_checkpoint_task_entry", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("com", "com.seetouch", "com.seetouch.app", "com.seetouch.app.bridge"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    sys.modules["com.seetouch.app.bridge"].DeviceBridge = SimpleNamespace(filesDir=lambda: tmp_path)
    device = Mock()
    device.screenshot.return_value = Image.new("RGB", (100, 200))
    monkeypatch.setattr("seetouch.device.android_native.controller.NativeAndroidController", lambda: device)
    model = Mock(return_value=ActionOutput(Action("COMPLETE")))
    monkeypatch.setattr(module, "_create_reasoner", lambda _: SimpleNamespace(predict=model))
    return module, device, model


def test_android_initial_checkpoint_failure_prevents_home_and_preserves_domain_error(android_entry, monkeypatch):
    module, device, model = android_entry
    inject_failure(monkeypatch, lambda _: True)
    result = json.loads(module.run_task("fixture", '{"task_id":"android-initial"}'))
    assert result["status"] == "error"
    assert "CheckpointWriteError: checkpoint_write_failed (initialization)" in result["detail"]
    device.go_home.assert_not_called()
    device.screenshot.assert_not_called()
    model.assert_not_called()


def test_android_action_then_checkpoint_failure_returns_truthful_partial_result(android_entry, monkeypatch):
    module, device, model = android_entry
    model.return_value = ActionOutput(Action("CLICK", {"point": [20, 30]}))
    inject_failure(monkeypatch, lambda p: device.click.called and p["inflight"] is None)
    monkeypatch.setattr("seetouch.core.runner.time.sleep", lambda _: None)
    result = json.loads(module.run_task("fixture", '{"task_id":"android-after","start_from_current":true}'))
    assert not result["completed"] and result["aborted_reason"] == "checkpoint_write_failed"
    assert result["reason_code"] == "checkpoint_write_failed" and result["history_status"] == "partial"
    device.click.assert_called_once_with(20, 30)
    model.assert_called_once()


@pytest.mark.parametrize("fault", ["write_ahead", "unknown", "rejected"])
def test_rebase_node_trace_flags_survive_checkpoint_failure_boundaries(tmp_path, monkeypatch, fault):
    from tests.unit.test_node_assist_trace import ELEMENTS, FakeDevice

    device, control, calls, requests = FakeDevice(ELEMENTS), ExecutionControl(), [], []

    def click(x, y):
        calls.append((x, y))
        raise DeviceError("injected node action response fault", code="gesture_failed",
                          context={"dispatched": False} if fault == "rejected" else {})

    def resume(request):
        requests.append(request)
        control.set_mode("running")

    device.click = click
    control._pause_request = resume
    r = make_runner(tmp_path, device, Model(Action("CLICK", {"point": [510, 305]})), control=control)
    r.start(Task("打开深色主题", task_id="rebase-node-flags"))
    inject_failure(monkeypatch, lambda p: p["inflight"] is not None if fault == "write_ahead"
                   else p["current_step"] == 1)
    step = r.step()
    record = trace(r.session)[0]
    assert step.step == 1 and step.action.type == "CLICK"
    assert step.terminal_reason == "checkpoint_write_failed" and step.execution_success is False
    assert record["ui_nodes_read"] is True and record["node_assist_used"] is True
    assert record["execution"]["dispatched"] is (fault == "unknown")
    assert calls == ([] if fault == "write_ahead" else [(500, 250)])
    assert requests == [] and len(r.session.history) == 1
    r.session.summarize()


def test_rebase_historical_context_keeps_original_node_trace_metadata(tmp_path):
    source = Session(Task("fixture", task_id="rebase-node-source"), tmp_path)
    source.record_step(1, ActionOutput(Action("CLICK", {"point": [20, 30]})), True,
                       ui_nodes_read=True, node_assist_used=True)
    source.close_history()
    child = Session(Task("fixture", task_id="rebase-node-child"), tmp_path)
    child.restore_context(recovery.load_resume_checkpoint(tmp_path, "rebase-node-source"))
    copied = trace(child)[0]
    assert copied["historical_context"] is True
    assert copied["ui_nodes_read"] is True and copied["node_assist_used"] is True
    child.close_history()


def test_rebase_not_installed_feedback_survives_result_checkpoint_failure(tmp_path, monkeypatch):
    from tests.unit.test_open_not_installed import FakeDevice
    from seetouch.device.base import OpenAppNotInstalled
    from seetouch.safety.guard import Guard

    device = FakeDevice(OpenAppNotInstalled("微信", "com.tencent.mm"))
    model = Model(Action("OPEN", {"app_name": "微信"}), Action("COMPLETE"))
    r = make_runner(tmp_path, device, model, guard=Guard(prompt_fn=lambda _: True))
    r.start(Task("打开微信", task_id="rebase-not-installed"))
    inject_failure(monkeypatch, lambda p: p["current_step"] == 1)
    step = r.step()
    record = trace(r.session)[0]
    assert step.terminal_reason == "checkpoint_write_failed" and step.action.type == "OPEN"
    assert step.execution_success is False and record["execution"]["dispatched"] is False
    assert record["execution"]["error_code"] == "app_not_installed"
    assert any("未安装" in note for note in record["notes"])
    assert record["ui_nodes_read"] is True and record["node_assist_used"] is False
    assert device.opened == ["com.tencent.mm"] and device.home_calls == 0 and device.clicks == []
    assert len(model.instructions) == 1
    r.session.summarize()
