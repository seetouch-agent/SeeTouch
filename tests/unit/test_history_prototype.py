"""Prototype contracts: image expiry, real application filtering and offline export."""
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import zipfile

import pytest

from seetouch.history import HistoryStore
from seetouch.history import store as history_module
from seetouch.history.replay import replay_html


def finished(store, task_id, started=1000):
    store.start_task(task_id, "查询课程", {}, started)
    store.finish_task(task_id, {"completed": True, "finished_at": started + 10})


def image(store, task_id, step, mtime, attempt=0):
    folder = store.runs_dir / task_id
    folder.mkdir(parents=True, exist_ok=True)
    suffix = f"_retry_{attempt}" if attempt else ""
    path = folder / f"step_{step:03d}{suffix}.png"
    path.write_bytes(b"image fixture")
    os.utime(path, (mtime, mtime))
    store.add_screenshot(task_id, step, attempt, str(path))
    return path


def test_expiry_uses_image_age_retains_text_feedback_and_marks_expected_missing_image(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    now, old = time.time(), time.time() - 8 * 86400
    finished(store, "recent_task", started=now)
    expired = image(store, "recent_task", 1, old)
    retained = image(store, "recent_task", 1, now, attempt=1)
    store.save_step("recent_task", {"step": 1, "action_type": "CLICK", "parameters": {"point": [100, 200]},
                                  "screenshot": str(expired), "action_summary": "点击搜索"})
    store.save_interaction("recent_task", {"type": "ASK_USER", "question": "选哪个？", "step": 1})
    store.save_feedback("recent_task", True, "完成得好")
    # Make re-import read the original path too. It must not restore an expired image.
    (store.runs_dir / "recent_task" / "trace.jsonl").write_text(json.dumps({
        "step": 1, "action_type": "CLICK", "screenshot": str(expired)}) + "\n", encoding="utf-8")
    result = store.cleanup_expired(7)
    assert result["ok"] and result["deleted_screenshots"] == 1
    assert not expired.exists() and retained.exists()
    store.sync_legacy()
    reopened = HistoryStore(tmp_path / "runs")
    detail = reopened.get_detail("recent_task")
    assert detail["task"]["feedback"]["positive"] is True
    assert detail["steps"][0]["step"] == 1 and len(detail["events"]) == 1
    assert detail["screenshots"][0]["expired"] and detail["screenshots"][0]["expired_at"] > 0
    assert detail["screenshots"][0]["missing"] and not detail["screenshots"][1]["missing"]
    assert any("保留期" in warning for warning in detail["warnings"])
    assert reopened.cleanup_expired(7)["deleted_screenshots"] == 0
    # A genuinely new capture at the same step is a fresh image, not expired forever.
    expired.write_bytes(b"new image")
    reopened.add_screenshot("recent_task", 1, 0, str(expired))
    assert reopened.get_detail("recent_task")["screenshots"][0]["expired"] is False


def test_expiry_skips_refreshed_and_unsafe_screenshots_without_deleting_tasks(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path / "runs")
    old = time.time() - 20 * 86400
    finished(store, "one")
    shot = image(store, "one", 1, old)
    outside = tmp_path / "private.png"
    outside.write_bytes(b"keep")
    with sqlite3.connect(store.db_path) as db:
        db.execute("INSERT INTO screenshots(task_id,step,attempt,path) VALUES('one',2,0,?)", (str(outside),))
    unlink = Path.unlink
    def fail_image(path, *args, **kwargs):
        if path == shot:
            raise PermissionError("image is open")
        return unlink(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_image)
        result = store.cleanup_expired(7)
    assert result["ok"] is False and result["deleted_screenshots"] == 0
    assert "deleted_task_ids" not in result
    assert store.get_detail("one")["task"] is not None
    assert shot.exists() and outside.read_bytes() == b"keep"


@pytest.mark.parametrize("days", [-1, 31, 3650, True, 7.5])
def test_invalid_screenshot_retention_is_rejected(tmp_path, days):
    with pytest.raises(ValueError):
        HistoryStore(tmp_path / "runs").cleanup_expired(days)


def test_old_refusal_results_are_reclassified_without_changing_real_failures(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    for task_id, code in (("denied", "user_denied"), ("timeout", "confirmation_timeout"),
                          ("failed", "task_timeout")):
        finished(store, task_id)
        with sqlite3.connect(store.db_path) as db:
            raw = json.loads(db.execute("SELECT data FROM tasks WHERE task_id=?", (task_id,)).fetchone()[0])
            raw.update(status="ABORTED", completed=False, reason_code=code, terminal_reason=code)
            db.execute("UPDATE tasks SET status='ABORTED',data=? WHERE task_id=?", (json.dumps(raw), task_id))
            db.execute("PRAGMA user_version=2")
    reopened = HistoryStore(tmp_path / "runs")
    assert reopened.get_detail("denied")["task"]["status"] == "STOPPED"
    assert reopened.get_detail("timeout")["task"]["status"] == "STOPPED"
    assert reopened.get_detail("failed")["task"]["status"] == "ABORTED"
    assert reopened.list_tasks(status="STOPPED")["total"] == 2
    with sqlite3.connect(store.db_path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == history_module.SCHEMA_VERSION
    live = HistoryStore(tmp_path / "live")
    live.start_task("refused", "测试", {}, 100)
    live.finish_task("refused", {"completed": False, "aborted_reason": "user_denied"})
    assert live.get_detail("refused")["task"]["status"] == "STOPPED"


def test_application_filter_paginates_500_records_and_does_not_guess_from_instruction(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    with sqlite3.connect(store.db_path) as db:
        for index in range(500):
            task_id = f"task_{index:03d}"
            task = {"task_id": task_id, "instruction": "任务中提到了微信但不推断应用", "status": "COMPLETED",
                    "started_at": 1000+index, "finished_at": 1010+index, "total_steps": 1}
            db.execute("INSERT INTO tasks(task_id,instruction,status,started_at,finished_at,search_text,data) VALUES(?,?,?,?,?,?,?)",
                       (task_id, task["instruction"], task["status"], task["started_at"], task["finished_at"],
                        task["instruction"], json.dumps(task)))
            db.execute("INSERT INTO steps(task_id,step,data) VALUES(?,1,?)", (task_id, json.dumps({
                "step": 1, "action_type": "CLICK", "app": "京东" if index % 2 else "淘宝"})))
    page = store.list_tasks(app="京东", status="COMPLETED", started_after=1100, offset=20, limit=20)
    assert page["total"] == 200 and len(page["tasks"]) == 20
    assert [task["task_id"] for task in page["tasks"]] == [f"task_{n:03d}" for n in range(459, 420, -2)]
    assert store.list_tasks(app="微信")["total"] == 0
    store.save_step("task_001", {"step": 2, "action_type": "OPEN", "parameters": {"app": "Chrome"}})
    store.save_interaction("task_001", {"type": "app_switch", "to": "com.android.chrome", "to_label": "浏览器"})
    assert store.list_tasks(app="CHROME")["total"] == 1
    apps = store.get_detail("task_001")["task"]["apps"]
    assert {"京东", "Chrome", "com.android.chrome", "浏览器"} <= set(apps)
    with pytest.raises(ValueError):
        store.list_tasks(app={"invalid": "value"})


def test_export_has_offline_html_and_core_trace_files_that_can_be_reimported(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    store.start_task("portable", "查天气", {}, 1000)
    shot = image(store, "portable", 1, time.time())
    store.save_step("portable", {"step": 1, "app": "天气", "action_type": "ANSWER", "action_summary": "读取天气",
                                "parameters": {"answer": "晴"}, "screenshot": str(shot)})
    store.save_interaction("portable", {"event_id": "ask", "type": "ASK_USER", "step": 1, "question": "哪个城市？"})
    store.finish_task("portable", {"completed": True, "answer": "晴", "answer_source_step": 1, "answer_screenshot": str(shot)})
    result = store.export_task("portable", tmp_path / "exports", True)
    with zipfile.ZipFile(result["path"]) as archive:
        assert {"manifest.json", "trace.jsonl", "summary.json", "interactions.jsonl", "replay.html", "screenshots/step_001.png"} <= set(archive.namelist())
        html = archive.read("replay.html").decode("utf-8")
        assert "Content-Security-Policy" in html and "开始播放" in html and "上一步" in html
        assert "fetch(" not in html and 'src="http' not in html and '<link' not in html
        trace = json.loads(archive.read("trace.jsonl").decode("utf-8"))
        summary = json.loads(archive.read("summary.json"))
        assert trace["screenshot"] == "screenshots/step_001.png"
        assert summary["completed"] is True and summary["answer_screenshot"] == trace["screenshot"]
        imported_root = tmp_path / "imported" / "runs"
        target = imported_root / "portable"
        archive.extractall(target)
    imported = HistoryStore(imported_root)
    imported.sync_legacy()
    detail = imported.get_detail("portable")
    assert detail["task"]["answer"] == "晴" and detail["task"]["status"] == "COMPLETED"
    assert detail["steps"][0]["app"] == "天气"
    assert len(detail["events"]) == 1 and detail["screenshots"][0]["missing"] is False


def test_offline_html_embeds_untrusted_data_as_inert_json_not_executable_markup():
    hostile = '</script><script>window.compromised=1</script><img src=x onerror="alert(1)">\u2028\u2029&'
    manifest = {"task": {"instruction": hostile, "answer": hostile}, "steps": [
        {"step": 1, "action_summary": hostile, "screenshot": "javascript:alert(1)"}],
        "events": [], "screenshots": [], "includes_screenshots": False}
    html = replay_html(manifest)
    assert '<script>window.compromised' not in html and '<img src=x' not in html
    assert '\u2028' not in html and '\u2029' not in html
    payload = re.search(r'<script id="history-data" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert '\\u003c/script\\u003e' in payload and '\\u2028' in payload
    assert json.loads(payload) == manifest
    assert '.innerHTML' not in html and 'textContent' in html
    assert 'javascript:' in payload  # data only; the viewer's image allowlist rejects it
