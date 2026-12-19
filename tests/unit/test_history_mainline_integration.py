"""Mainline HOME/password outcomes must survive the Android history/export boundary.

Only the device and reasoner are fakes: Runner, Session, SQLite history, Android
bridge and ZIP import/export all use their real implementations and tmp_path.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import socket
import zipfile

from PIL import Image
import pytest

from seetouch.core.action import Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.history import HistoryStore
from seetouch.safety.guard import Guard


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")

    def reject_network(*args, **kwargs):
        raise AssertionError("History integration must not connect to a network")

    monkeypatch.setattr(socket, "create_connection", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)


class Device:
    """A settings page that can return HOME or expose a protected password field."""

    secret = "SyntheticPasswordNeverForExport"

    def __init__(self, *, password=False):
        self.package = "com.android.settings"
        self.password = password
        self.actions = []
        self.captures = 0

    def current_app(self):
        return self.package

    def app_label(self, package):
        return {"com.android.settings": "设置"}.get(package)

    def screen_size(self):
        return 1000, 1000

    def ui_context(self):
        return "设置首页" if self.package == "com.android.settings" else "系统桌面"

    def ui_elements(self):
        if self.password:
            return [{"password": True, "text": self.secret, "desc": self.secret,
                     "editable": True, "bounds": [0, 0, 300, 100]}]
        return []

    def screenshot(self):
        assert not self.password, "A password page must not be captured"
        self.captures += 1
        color = "blue" if self.package == "com.android.settings" else "green"
        return Image.new("RGB", (64, 128), color)

    def go_home(self):
        self.actions.append("HOME")
        self.package = "com.android.launcher3"

    def click(self, *args):
        self.actions.append("CLICK")


class Reasoner:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def predict(self, instruction, screenshot, history):
        self.calls += 1
        assert self.outputs, "Unexpected extra prediction"
        return self.outputs.pop(0)


def bridge(tmp_path):
    path = Path(__file__).resolve().parents[2] / (
        "android/app/src/main/python/seetouchapp/history_entry.py"
    )
    spec = importlib.util.spec_from_file_location("history_mainline_bridge", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def call(action, **fields):
        response = json.loads(module.handle(
            str(tmp_path / "files"), str(tmp_path / "cache"),
            json.dumps({"action": action, **fields}),
        ))
        assert response["ok"], response
        return response["data"]

    return call


def export_and_reimport(call, tmp_path, task_id, *, screenshots):
    exported = call("export", task_id=task_id, include_screenshots=screenshots)
    target = tmp_path / "portable" / "runs" / task_id
    with zipfile.ZipFile(exported["path"]) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        text_files = "\n".join(
            archive.read(name).decode("utf-8") for name in archive.namelist()
            if name.endswith((".json", ".jsonl", ".html"))
        )
        archive.extractall(target)
    imported = HistoryStore(target.parent)
    imported.sync_legacy()
    return manifest, imported.get_detail(task_id), text_files


def test_home_action_effect_app_switch_and_screenshots_survive_portable_history(tmp_path):
    device = Device()
    reasoner = Reasoner(
        ActionOutput(Action("HOME"), screen_summary="设置首页", action_summary="回到桌面"),
        ActionOutput(Action("COMPLETE"), screen_summary="桌面", action_summary="任务结束"),
    )
    result = Runner(device, reasoner, runs_dir=tmp_path / "files" / "runs",
                    action_settle_seconds=0).run(Task("回到桌面", task_id="home_history"))
    assert result.completed and result.history_status == "saved"
    assert device.actions == ["HOME"]
    call = bridge(tmp_path)
    detail = call("detail", task_id=result.task_id)
    home = detail["steps"][0]
    assert home["action_type"] == "HOME"
    assert home["execution"]["dispatched"] is True
    assert home["execution"]["effect"] == "changed"
    assert home["execution"]["foreground_before"] == "com.android.settings"
    assert home["execution"]["foreground_after"] == "com.android.launcher3"
    switches = [event for event in detail["events"] if event["type"] == "app_switch"]
    assert len(switches) == 1 and switches[0]["to_label"] == "桌面"
    assert call("list", app="桌面")["tasks"][0]["task_id"] == result.task_id

    manifest, imported, _ = export_and_reimport(
        call, tmp_path, result.task_id, screenshots=True,
    )
    assert manifest["steps"][0]["execution"] == home["execution"]
    assert imported["task"]["status"] == "COMPLETED"
    assert imported["steps"][0]["execution"] == home["execution"]
    assert {"设置", "桌面"} <= set(imported["task"]["apps"])
    assert len(imported["screenshots"]) == 2
    assert all(not image["missing"] for image in imported["screenshots"])


@pytest.mark.parametrize("choice,expected_status", [
    ("stopped", "STOPPED"), ("resumed", "COMPLETED"),
])
def test_password_takeover_outcome_and_private_boundary_survive_android_export(
    tmp_path, choice, expected_status,
):
    device = Device(password=True)
    reasoner = Reasoner(ActionOutput(Action("COMPLETE"), action_summary="任务结束"))
    requests = []

    def interact(request):
        requests.append(request)
        assert request["type"] == "TAKE_OVER"
        assert device.captures == reasoner.calls == 0
        device.password = False
        return {"status": choice}

    result = Runner(device, reasoner, interaction=interact, action_settle_seconds=0,
                    runs_dir=tmp_path / "files" / "runs").run(
        Task("查看页面", task_id="password_history")
    )
    assert len(requests) == 1 and device.actions == []
    assert device.captures == reasoner.calls == (1 if choice == "resumed" else 0)
    call = bridge(tmp_path)
    detail = call("detail", task_id=result.task_id)
    assert detail["task"]["status"] == expected_status
    assert any(event["type"] == "sensitive_screen" for event in detail["events"])
    if choice == "stopped":
        assert detail["steps"] == detail["screenshots"] == []
        assert detail["task"]["terminal_reason"] == "user_stopped"

    manifest, imported, exported_text = export_and_reimport(
        call, tmp_path, result.task_id, screenshots=False,
    )
    assert Device.secret not in json.dumps(detail, ensure_ascii=False)
    assert Device.secret not in exported_text
    assert imported["task"]["status"] == expected_status
    assert len(imported["events"]) == len(manifest["events"]) == len(detail["events"])
    assert all(image["path"] is None for image in manifest["screenshots"])


def test_declined_sensitive_click_remains_stopped_after_bridge_sync_and_export(tmp_path):
    device = Device()
    reasoner = Reasoner(ActionOutput(
        Action("CLICK", {"point": [500, 500]}), action_summary="确认删除", risk="high",
    ))
    result = Runner(device, reasoner, guard=Guard(prompt_fn=lambda _: False),
                    action_settle_seconds=0, runs_dir=tmp_path / "files" / "runs").run(
        Task("检查页面", task_id="declined_history")
    )
    assert not result.completed and result.aborted_reason == "user_denied"
    assert device.actions == []
    call = bridge(tmp_path)
    detail = call("detail", task_id=result.task_id)
    assert detail["task"]["status"] == "STOPPED"
    assert detail["steps"][0]["execution_success"] is None
    confirmation = next(event for event in detail["events"] if event["type"] == "confirmation")
    assert confirmation["approved"] is False and confirmation["choice"] == "deny"
    assert call("list", status="COMPLETED")["total"] == 0

    _, imported, _ = export_and_reimport(call, tmp_path, result.task_id, screenshots=False)
    assert imported["task"]["status"] == "STOPPED"
    assert imported["task"]["terminal_reason"] == "user_denied"
    assert imported["steps"][0]["execution_success"] is None
    assert any(event.get("approved") is False for event in imported["events"])
