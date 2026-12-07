"""Exercise the exported viewer's real script using a minimal DOM and Node.js."""
import json
import os
import shutil
import subprocess
import time
import zipfile
from html.parser import HTMLParser
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.history import HistoryStore
from seetouch.safety.guard import Guard


class _ReplayPage(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=False)
        self.ids = []
        self.payload = ""
        self.script = ""
        self.active_script = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get("id"):
            self.ids.append(attributes["id"])
        if tag == "script":
            self.active_script = attributes.get("id", "viewer")

    def handle_endtag(self, tag):
        if tag == "script":
            self.active_script = None

    def handle_data(self, data):
        if self.active_script == "history-data":
            self.payload += data
        elif self.active_script == "viewer":
            self.script += data


_VIEWER_HARNESS = r"""
const vm = require('node:vm');
const input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
class Element {
  constructor() { this.textContent = ''; this.children = []; }
  appendChild(child) { this.children.push(child); }
  replaceChildren() { this.children = []; }
  setAttribute(name, value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
}
const nodes = new Map(input.ids.map(id => [id, new Element()]));
nodes.get('history-data').textContent = input.payload;
const document = {
  getElementById: id => nodes.get(id),
  createElement: () => new Element(),
  createElementNS: () => new Element(),
  addEventListener: () => {},
};
vm.runInNewContext(input.script, {document, setInterval, clearInterval}, {timeout: 2000});
if (input.next) nodes.get('next').onclick();
const textList = id => nodes.has(id) ? nodes.get(id).children.map(child => child.textContent) : null;
process.stdout.write(JSON.stringify({
  taskEvents: textList('task-events'),
  stepEvents: textList('events'),
  counter: nodes.get('counter').textContent,
  selectedShot: Number(nodes.get('shots').value),
  imageSource: nodes.get('image').src || null,
  missingImage: nodes.get('missing').textContent,
}));
"""


def _render_export(store, tmp_path, *, next_step=False, include_screenshots=False):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed to execute the offline replay viewer regression")
    exported = store.export_task("example", tmp_path / "exports", include_screenshots)
    assert exported["ok"]
    with zipfile.ZipFile(exported["path"]) as archive:
        page = _ReplayPage(archive.read("replay.html").decode("utf-8"))
    result = subprocess.run(
        [node, "-e", _VIEWER_HARNESS],
        input=json.dumps({
            "ids": page.ids, "payload": page.payload, "script": page.script, "next": next_step,
        }),
        encoding="utf-8", capture_output=True, check=True, timeout=10,
    )
    return json.loads(result.stdout)


@pytest.mark.parametrize("note", ["", "不要发消息，改为保存草稿"])
def test_real_runner_confirmation_redirect_survives_export(tmp_path, note):
    device = Mock()
    device.screenshot.return_value = Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = None
    responses = iter([
        ActionOutput(Action("CLICK", {"point": [500, 200]}), risk="high"),
        ActionOutput(Action("CLICK", {"point": [500, 200]}), risk="high"),
        ActionOutput(Action("COMPLETE")),
    ])
    confirmation = Mock(side_effect=[
        {"approved": False, "choice": "deny", "note": note},
        {"approved": True, "choice": "allow"},
    ])
    runs = tmp_path / "runs"
    runner = Runner(device, Mock(predict=lambda *_: next(responses)), runs_dir=runs,
                    guard=Guard(request_fn=confirmation), action_settle_seconds=0)
    result = runner.run(Task("处理通知", task_id="example"))
    assert result.completed is bool(note)
    assert device.click.call_count == int(bool(note))
    rendered = _render_export(HistoryStore(runs), tmp_path)
    if note:
        assert rendered["stepEvents"][:2] == [
            "你已拒绝本次操作并补充新指示，将重新观察页面",
            "已补充新指示，将重新观察页面：" + note,
        ]
    else:
        assert len(rendered["stepEvents"]) == 1
        assert "补充新指示" not in rendered["stepEvents"][0]


def test_exported_replay_explains_runtime_safety_events_without_debug_payload(tmp_path):
    store = _store(tmp_path)
    store.save_step("example", {"step": 1, "action_type": "CLICK"})
    store.save_interaction("example", {
        "type": "unexpected_foreground", "step": 1, "from": "test.source", "to": "test.other",
        "reason": "private-debug-canary", "raw_output": "private-model-canary",
    })
    store.save_interaction("example", {
        "type": "takeover_unresolved", "count": 4, "status": "sensitive",
        "reason": "private-debug-canary", "raw_output": "private-model-canary",
    })
    store.finish_task("example", {"status": "ABORTED", "finished_at": 1002})
    rendered = _render_export(store, tmp_path)
    assert rendered["stepEvents"] == ["观察到任务以外的应用，执行器已提示模型核对目标"]
    assert rendered["taskEvents"] == ["多次人工接管后界面仍未恢复，自动执行已停止"]
    assert "canary" not in json.dumps(rendered)

def _store(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    store.start_task("example", "检查设置", {}, 1000)
    return store


def test_exported_replay_keeps_task_events_when_moving_between_steps(tmp_path):
    store = _store(tmp_path)
    store.save_interaction("example", {"type": "paused", "timestamp": 1001})
    store.save_interaction("example", {"type": "recovery_resumed", "timestamp": 1002})
    store.save_step("example", {"step": 1, "action_type": "OPEN"})
    store.save_interaction("example", {
        "type": "user_answer", "step": 1, "timestamp": 1003, "answer": "打开声音设置",
    })
    store.save_step("example", {"step": 2, "action_type": "COMPLETE"})
    store.finish_task("example", {"completed": True, "finished_at": 1005})

    first = _render_export(store, tmp_path)
    second = _render_export(store, tmp_path, next_step=True)
    assert first["taskEvents"] == ["已暂停", "恢复执行"]
    assert second["taskEvents"] == first["taskEvents"]
    assert first["stepEvents"] == ["用户回答：打开声音设置"]
    assert second["stepEvents"] == []
    assert second["counter"] == "2 / 2"


@pytest.mark.parametrize("step", [None, 0, 1])
def test_exported_replay_shows_stop_before_any_step_was_recorded(tmp_path, step):
    store = _store(tmp_path)
    store.save_interaction("example", {"type": "user_stopped", "timestamp": 1001, "step": step})
    store.finish_task("example", {
        "status": "STOPPED", "terminal_reason": "user_stopped", "finished_at": 1001,
    })
    rendered = _render_export(store, tmp_path)
    assert rendered["taskEvents"] == ["用户终止"]
    assert rendered["counter"] == "没有保存步骤"


def test_exported_replay_explains_recovery_and_invalidated_confirmation(tmp_path):
    store = _store(tmp_path)
    for kind in ("recovery_pause", "device_recovery_attempt", "target_app_reopen",
                 "recovery_failed", "confirmation_invalidated", "interrupted", "model_decision"):
        store.save_interaction("example", {"type": kind, "timestamp": 1001})
    store.finish_task("example", {"status": "INTERRUPTED", "finished_at": 1002})
    rendered = _render_export(store, tmp_path)
    assert rendered["taskEvents"] == [
        "异常暂停", "检查设备连接", "重新打开目标应用", "异常处理未完成",
        "敏感操作确认已取消", "执行已中断",
    ]


def test_exported_replay_distinguishes_confirmation_outcomes(tmp_path):
    store = _store(tmp_path)
    store.save_step("example", {"step": 1, "action_type": "CLICK"})
    for choice, approved in (
        ("interrupted", False), ("allow", True), ("deny", False),
        ("timeout", False), ("unavailable", False),
    ):
        store.save_interaction("example", {
            "type": "confirmation", "step": 1, "choice": choice, "approved": approved,
        })
    for kind in ("confirmation_interrupted", "confirmation_reused"):
        store.save_interaction("example", {"type": kind, "step": 1})
    store.finish_task("example", {"completed": False, "finished_at": 1005})

    assert _render_export(store, tmp_path)["stepEvents"] == [
        "敏感操作确认被系统打断，未收到用户决定", "敏感操作确认：允许本次", "敏感操作确认：拒绝",
        "敏感操作确认：等待超时", "敏感操作确认：确认功能不可用",
        "敏感操作确认被系统打断，稍后重试", "敏感操作确认：复用上次批准",
    ]


@pytest.mark.parametrize("retry_image", ["present", "missing", "expired"])
def test_export_defaults_to_the_executed_retry_even_without_its_image(tmp_path, retry_image):
    store = _store(tmp_path)
    folder = store.runs_dir / "example"
    folder.mkdir()
    original = folder / "step_001.png"
    retry = folder / "step_001_retry_2.png"
    original.write_bytes(b"original screenshot")
    if retry_image != "missing":
        retry.write_bytes(b"retry screenshot")
    store.add_screenshot("example", 1, 0, str(original))
    store.save_step("example", {"step": 1, "action_type": "CLICK", "screenshot": str(retry)})
    store.finish_task("example", {"completed": True, "finished_at": 1005})
    if retry_image == "expired":
        old = time.time() - 8 * 86400
        os.utime(retry, (old, old))
        assert store.cleanup_expired(7)["deleted_screenshots"] == 1
    rendered = _render_export(store, tmp_path, include_screenshots=True)
    assert rendered["selectedShot"] == 1
    if retry_image == "present":
        assert rendered["imageSource"] == "screenshots/step_001_retry_2.png"
    else:
        assert rendered["imageSource"] is None
        assert ("过保留期" if retry_image == "expired" else "没有可用截图") in rendered["missingImage"]

