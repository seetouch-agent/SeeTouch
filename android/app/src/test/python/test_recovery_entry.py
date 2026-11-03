"""Android bridge tests run on a host; no Java import, account, model or device required."""
import importlib.util
import json
from pathlib import Path

import pytest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock
import sys


def load_entry():
    path = Path(__file__).resolve().parents[2] / "main/python/seetouchapp/recovery_entry.py"
    spec = importlib.util.spec_from_file_location("android_recovery_entry", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_discovery_excludes_active_and_pending_save_tasks_and_preserves_interrupted_history(tmp_path, monkeypatch):
    import seetouch.core.recovery as recovery

    captured = []
    def discover(runs_dir):
        captured.append(runs_dir)
        return [{"task_id": "task_active", "instruction": "active"},
                {"task_id": "task_pending", "instruction": "pending"},
                {"task_id": "task_interrupted", "instruction": "继续检查目标", "status": "INTERRUPTED"}]
    monkeypatch.setattr(recovery, "list_resume_checkpoints", discover)
    result = json.loads(load_entry().handle(str(tmp_path), json.dumps({
        "protected_task_ids": ["task_active", "task_pending"]})))
    assert [task["task_id"] for task in result["tasks"]] == ["task_interrupted"]
    assert captured == [str(tmp_path / "runs")]
    assert result["tasks"][0]["status"] == "INTERRUPTED"


def test_discovery_is_read_only_and_never_accepts_a_start_operation(tmp_path, monkeypatch):
    import seetouch.core.recovery as recovery

    monkeypatch.setattr(recovery, "list_resume_checkpoints", lambda *_: pytest.fail("unsupported operation reached storage"))
    with pytest.raises(ValueError, match="unsupported recovery operation"):
        load_entry().handle(str(tmp_path), '{"op":"resume"}')
    assert list(tmp_path.iterdir()) == []


def test_unavailable_storage_is_not_reported_as_an_empty_recovery_list(tmp_path, monkeypatch):
    import seetouch.core.recovery as recovery

    def unavailable(*_):
        raise OSError("injected local storage failure")
    monkeypatch.setattr(recovery, "list_resume_checkpoints", unavailable)
    with pytest.raises(OSError, match="injected local storage"):
        load_entry().handle(str(tmp_path))


@pytest.fixture
def task_entry(tmp_path, monkeypatch):
    from PIL import Image
    from seetouch.core.action import Action, ActionOutput

    path = Path(__file__).resolve().parents[2] / "main/python/seetouchapp/task_entry.py"
    spec = importlib.util.spec_from_file_location("android_recovery_task_entry", path)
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
    monkeypatch.setattr("seetouch.core.runner.time.sleep", lambda _: None)
    return module, device, model


def test_intent_and_epoch_are_persisted_before_initial_home(task_entry, tmp_path):
    module, device, _ = task_entry
    checkpoint = tmp_path / "runs/task_initial_intent/checkpoint.json"
    def navigate():
        data = json.loads(checkpoint.read_text(encoding="utf-8"))
        assert data["task_id"] == "task_initial_intent"
        assert data["epoch"]
        assert data["status"] == "RUNNING"
        assert "api_key" not in data
    device.go_home.side_effect = navigate
    result = json.loads(module.run_task("打开时钟", '{"task_id":"task_initial_intent"}'))
    assert result["completed"]
    device.go_home.assert_called_once()


def test_initial_navigation_failure_pauses_then_reobserves_without_replaying_home(task_entry, tmp_path):
    from seetouch.core.exceptions import DeviceError

    module, device, model = task_entry
    checkpoint = tmp_path / "runs/task_initial_failure/checkpoint.json"
    requests = []
    state = {"mode": "running", "revision": 1}
    def navigate():
        assert checkpoint.is_file()
        raise DeviceError("injected service loss")
    device.go_home.side_effect = navigate
    def progress(raw):
        message = json.loads(raw)
        if message.get("type") == "recovery_pause":
            requests.append(message)
            assert json.loads(checkpoint.read_text(encoding="utf-8"))["status"] == "PAUSED"
            state.update(mode="paused", revision=2)
    def control(_):
        value = json.dumps(state)
        if state["mode"] == "paused":
            # Return the authoritative pause acknowledgement, then simulate
            # the user's subsequent explicit Continue, with a new revision.
            state.update(mode="running", revision=3)
        return value
    result = json.loads(module.run_task("打开时钟", '{"task_id":"task_initial_failure"}',
                                       progress_callback=progress, control_callback=control))
    assert result["completed"]
    assert len(requests) == 1 and requests[0]["auto_resume"] is False
    device.go_home.assert_called_once()
    assert device.screenshot.call_count == model.call_count == 1
