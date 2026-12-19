"""History behavior without importing a model, device, Android, or optional runtime."""
import json
import os
import sqlite3
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from seetouch.history import HistoryStore
from seetouch.history import store as history_module


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in records) + "\n", encoding="utf-8")


def finish(store, task_id="example", started=1000, **overrides):
    store.start_task(task_id, "查找软件工程资料", {"reasoner": "mock", "model_id": "local"}, started)
    store.finish_task(task_id, {"completed": True, "finished_at": started + 5, **overrides})


def sql(store, statement, parameters=()):
    with sqlite3.connect(store.db_path) as db:
        return db.execute(statement, parameters).fetchall()


def test_schema_migration_and_restart_replay(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    assert sql(store, "PRAGMA user_version") == [(history_module.SCHEMA_VERSION,)]
    assert {row[1] for row in sql(store, "PRAGMA index_list(tasks)")} >= {
        "tasks_started", "tasks_status_started"}
    store.start_task("example", "打开课程资料", {"reasoner": "mock", "model_id": "cpu"}, 1000)
    store.save_step("example", {"step": 1, "action_type": "OPEN_APP", "parameters": {"app": "资料"},
                                "execution_success": True, "usage": {"input_tokens": 12, "output_tokens": 3}})
    store.save_interaction("example", {"type": "ASK_USER", "question": "选哪个？", "event_id": "event-1"})
    store.finish_task("example", {"completed": True, "answer": "找到资料", "finished_at": 1010})
    reopened = HistoryStore(tmp_path / "runs")
    detail = reopened.get_detail("example")
    assert detail["task"]["status"] == "COMPLETED"
    assert detail["task"]["active"] is False
    assert detail["task"]["reasoner"] == "mock"
    assert detail["task"]["model_id"] == "cpu"
    assert (detail["task"]["total_steps"], detail["task"]["input_usage"], detail["task"]["output_usage"]) == (1, 12, 3)
    assert detail["steps"][0]["parameters"] == {"app": "资料"}
    assert detail["events"][0]["event_id"] == "event-1"
    assert detail["events"][0]["sequence"] == 1


def test_version_one_database_upgrades_without_losing_history(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    with sqlite3.connect(store.db_path) as db:
        for table in ("legacy_sources", "import_warnings", "deletion_journal"):
            db.execute("DROP TABLE " + table)
        db.execute("PRAGMA user_version=1")
    reopened = HistoryStore(tmp_path / "runs")
    assert reopened.get_detail("example")["task"]["status"] == "COMPLETED"
    assert sql(reopened, "PRAGMA user_version") == [(history_module.SCHEMA_VERSION,)]
    with sqlite3.connect(store.db_path) as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(RuntimeError, match="newer"):
        HistoryStore(tmp_path / "runs")


def test_query_filters_count_before_paging_and_literal_search(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    for index in range(5):
        store.start_task(f"task_{index}", f"检索_{index}%资料", {}, 1000 + index)
        store.finish_task(f"task_{index}", {"status": "COMPLETED" if index % 2 else "STOPPED",
                                            "finished_at": 1100 + index})
    page = store.list_tasks(query="资料", started_after=1001, started_before=1004, offset=1, limit=2)
    assert page["total"] == 4
    assert [task["task_id"] for task in page["tasks"]] == ["task_3", "task_2"]
    assert store.list_tasks(status="stopped")["total"] == 3
    assert store.list_tasks(query="_2%", limit=30)["total"] == 1
    assert store.list_tasks(query="' OR 1=1 --")["total"] == 0
    assert store.list_tasks(started_after=1000000)["total"] == 0
    with pytest.raises(ValueError):
        store.list_tasks(started_after="bad date")


def test_events_deduplicate_ids_and_legacy_hashes_and_keep_retry_images(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    store.start_task("example", "测试", {}, 1000)
    folder = store.runs_dir / "example"
    folder.mkdir()
    for attempt in (0, 1, 2):
        suffix = f"_retry_{attempt}" if attempt else ""
        path = folder / f"step_001{suffix}.png"
        path.write_bytes(b"image")
        store.add_screenshot("example", 1, attempt, str(path))
    event = {"type": "paused", "timestamp": 1000, "event_id": "pause-1"}
    old_event = {"type": "ASK_USER", "timestamp": 1001, "question": "继续？"}
    store.save_interaction("example", event)
    store.save_interaction("example", old_event)
    store.save_step("example", {"step": 1, "action_type": "TAP", "screenshot": str(folder / "step_001_retry_2.png"),
                                "interactions": [event, old_event]})
    store.save_step("example", {"step": 1, "action_type": "TAP", "execution_success": True,
                                "screenshot": str(folder / "step_001_retry_2.png"), "interactions": [event]})
    detail = store.get_detail("example")
    assert len(detail["steps"]) == 1 and detail["steps"][0]["execution_success"] is True
    assert len(detail["events"]) == 2
    assert [event["sequence"] for event in detail["events"]] == [1, 2]
    assert [shot["attempt"] for shot in detail["screenshots"]] == [0, 1, 2]
    store.release_task("example")


def test_export_preserves_step_timings_without_exposing_reasoning(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    timings = {"screenshot": 0.1, "reasoning": 0.3, "execution": 0.2, "settle": 0}
    store.start_task("example", "打开设置", {}, 1000)
    store.save_step("example", {
        "step": 1, "action_type": "TAP", "execution_success": True,
        "phase_timings": {**timings, "safety": True, "observation": -0.1, "private_note": "hidden timing text"},
        "reasoning": "hidden reasoning text", "parameters": {"reasoning": 0.9},
    })
    store.save_step("example", {"step": 2, "action_type": "WAIT", "phase_timings": "hidden malformed timing"})
    store.save_step("example", {"step": 3, "action_type": "COMPLETE"})
    store.finish_task("example", {"completed": True, "finished_at": 1005})

    result = store.export_task("example", tmp_path / "exports")
    assert result["ok"]
    imported_dir = tmp_path / "imported" / "example"
    imported_dir.mkdir(parents=True)
    with zipfile.ZipFile(result["path"]) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        trace = [json.loads(line) for line in archive.read("trace.jsonl").splitlines()]
        for steps in (manifest["steps"], trace):
            assert steps[0]["phase_timings"] == timings
            assert "reasoning" not in steps[0]
            assert "reasoning" not in steps[0]["parameters"]
            assert "phase_timings" not in steps[1]
            assert "phase_timings" not in steps[2]
        for name in ("manifest.json", "trace.jsonl", "replay.html"):
            payload = archive.read(name)
            for private_text in (b"hidden reasoning text", b"hidden timing text", b"hidden malformed timing"):
                assert private_text not in payload
        for name in ("summary.json", "trace.jsonl", "interactions.jsonl"):
            (imported_dir / name).write_bytes(archive.read(name))

    imported = HistoryStore(imported_dir.parent)
    assert imported.sync_legacy()["imported"] == 1
    assert imported.get_detail("example")["steps"][0]["phase_timings"] == timings


def test_legacy_incremental_import_damage_milliseconds_and_missing_image(tmp_path):
    runs, results = tmp_path / "runs", tmp_path / "results"
    folder = runs / "legacy"
    event = {"type": "takeover_start", "step": 1, "timestamp": 1_800_000_000}
    write_jsonl(folder / "interactions.jsonl", [event, {"type": "takeover_end", "timestamp": 1_800_000_001}])
    write_jsonl(folder / "trace.jsonl", [{"step": 1, "action_type": "TAP", "interactions": [event],
                                         "screenshot": "step_001.png", "timestamp": 1_800_000_000}])
    with (folder / "trace.jsonl").open("a", encoding="utf-8") as stream:
        stream.write("{broken\n")
        stream.write(json.dumps({"step": 2, "action_type": "STOP"}) + "\n")
    write_json(results / "legacy.json", {"task_id": "legacy", "instruction": "查课程", "status": "COMPLETED",
        "finished_at": 1_800_000_010_000, "elapsed_seconds": 10, "input_usage": 14, "output_usage": 6})
    write_json(results / "legacy_feedback.json", {"task_id": "legacy", "positive": False,
        "comment": "缺少一页", "updated_at": 1_800_000_020_000})
    store = HistoryStore(runs)
    first = store.sync_legacy()
    assert first["imported"] == 1 and any("damaged JSON" in warning for warning in first["warnings"])
    detail = store.get_detail("legacy")
    assert len(detail["steps"]) == 2 and len(detail["events"]) == 2
    assert detail["task"]["finished_at"] == 1_800_000_010
    assert detail["task"]["started_at"] == 1_800_000_000
    assert detail["task"]["feedback"]["updated_at"] == 1_800_000_020
    assert detail["screenshots"][0]["missing"] is True
    assert any("Missing screenshot" in warning for warning in detail["warnings"])
    second = store.sync_legacy()
    assert second["imported"] == 0 and second["unchanged"] == 1
    assert any("damaged JSON" in warning for warning in second["warnings"])
    with (folder / "interactions.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"type": "paused", "timestamp": 1_800_000_002}) + "\n")
    assert store.sync_legacy()["imported"] == 1
    assert len(HistoryStore(runs).get_detail("legacy")["events"]) == 3


def test_import_detects_same_size_same_mtime_content_change(tmp_path):
    folder = tmp_path / "runs" / "legacy"
    write_jsonl(folder / "trace.jsonl", [{"step": 1, "action_type": "TAP"}])
    store = HistoryStore(tmp_path / "runs")
    store.sync_legacy()
    path = folder / "trace.jsonl"
    original = path.stat()
    path.write_text(path.read_text().replace("TAP", "KEY"), encoding="utf-8")
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert store.sync_legacy()["imported"] == 1
    assert store.get_detail("legacy")["steps"][0]["action_type"] == "KEY"


def test_recover_interrupted_respects_active_store_and_controller_ids(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    for task_id in ("active", "protected", "stale"):
        store.start_task(task_id, "测试", {}, 1000)
    store.release_task("protected")
    store.release_task("stale")
    other = HistoryStore(tmp_path / "runs")
    other.sync_legacy(protected_task_ids=["protected"], recover_interrupted=True)
    assert other.get_detail("stale")["task"]["status"] == "INTERRUPTED"
    assert other.get_detail("active")["task"]["active"] is True
    assert other.get_detail("active")["task"]["status"] == "RUNNING"
    assert other.get_detail("protected")["task"]["status"] == "RUNNING"
    store.release_task("active")


def test_final_state_is_monotonic_and_feedback_survives_duplicate_summary(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store, answer="第一次结果")
    assert store.save_feedback("example", False, "要补一页")["ok"] is True
    store.finish_task("example", {"status": "ERROR", "answer": "过期回调", "finished_at": 4000})
    store.set_task_state("example", "RUNNING")
    store.set_task_state("example", "ERROR", "late callback")
    task = store.get_detail("example")["task"]
    assert task["status"] == "COMPLETED" and task["answer"] == "第一次结果"
    assert task["finished_at"] == 1005
    assert task["terminal_reason"] is None
    assert task["feedback"]["comment"] == "要补一页"
    legacy = json.loads((store.results_dir / "example_feedback.json").read_text(encoding="utf-8"))
    assert legacy["positive"] is False and legacy["updated_at"] > 100_000_000_000


def test_stopped_control_state_still_accepts_first_final_summary(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    store.start_task("example", "测试", {}, 1000)
    store.set_task_state("example", "STOPPED", "user_stopped")
    assert store.get_detail("example")["task"]["active"] is True
    store.finish_task("example", {"status": "STOPPED", "terminal_reason": "user_stopped",
        "finished_at": 1010, "answer": "停止前结果", "total_input_tokens": 99})
    task = store.get_detail("example")["task"]
    assert task["status"] == "STOPPED" and task["finished_at"] == 1010
    assert task["answer"] == "停止前结果" and task["input_usage"] == 99
    assert task["active"] is False and "_history_finalized" not in task


def test_import_and_export_redact_whole_payload_and_remove_private_fields(tmp_path):
    folder = tmp_path / "runs" / "legacy"
    secret = "super-secret-7788"
    write_jsonl(folder / "trace.jsonl", [
        {"step": 1, "action_type": "TYPE", "parameters": {"text": secret}, "prompt_text": "secret prompt",
         "raw_output": "raw model", "reasoning_content": "hidden reasoning", "ui_context": "UI nodes"},
        {"step": 2, "action_type": "TAP", "screen_summary": f"password: {secret}"},
    ])
    write_jsonl(folder / "interactions.jsonl", [{"type": "model_decision", "event_id": "event-1",
        "raw_output": "raw event", "nested": {"prompt": "nested prompt", "ui_context": "nested UI"}}])
    write_json(folder / "summary.json", {"instruction": "查询课程", "completed": True,
                                          "answer": f"echo {secret}", "started_at": 1000})
    (folder / "step_001.png").write_bytes(b"image payload")
    store = HistoryStore(tmp_path / "runs")
    store.sync_legacy()
    stored = " ".join(row[0] for table in ("tasks", "steps", "events") for row in sql(store, "SELECT data FROM " + table))
    assert secret not in stored and "[已隐藏]" in stored
    response = store.export_task("legacy", tmp_path / "exports")
    assert response["ok"] is True
    with zipfile.ZipFile(response["path"]) as archive:
        assert set(archive.namelist()) == {"manifest.json", "summary.json", "trace.jsonl", "interactions.jsonl", "replay.html"}
        raw = archive.read("manifest.json").decode("utf-8")
        manifest = json.loads(raw)
    assert secret not in raw
    for value in ("secret prompt", "raw model", "hidden reasoning", "UI nodes", "raw event", "nested prompt", "nested UI"):
        assert value not in raw
    assert manifest["steps"][0]["parameters"]["text"] == "[已隐藏]"
    assert manifest["includes_screenshots"] is False
    response = store.export_task("legacy", tmp_path / "exports", include_screenshots=True)
    with zipfile.ZipFile(response["path"]) as archive:
        assert "screenshots/step_001.png" in archive.namelist()
        assert archive.read("screenshots/step_001.png") == b"image payload"
        assert all(not name.startswith("/") and ".." not in Path(name).parts for name in archive.namelist())


def test_result_task_id_ending_in_feedback_does_not_create_phantom_task(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    write_json(store.results_dir / "abc_feedback.json", {"task_id": "abc_feedback", "status": "COMPLETED",
                                                         "instruction": "真实任务", "answer": "结果"})
    write_json(store.results_dir / "abc_feedback_feedback.json", {"task_id": "abc_feedback", "positive": True,
                                                                  "comment": "评价", "updated_at": 1000})
    store.sync_legacy()
    assert [task["task_id"] for task in store.list_tasks()["tasks"]] == ["abc_feedback"]
    task = store.get_detail("abc_feedback")["task"]
    assert task["instruction"] == "真实任务" and task["answer"] == "结果"
    assert task["feedback"]["comment"] == "评价"


def test_legacy_name_collision_never_overwrites_or_deletes_another_task(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store, "abc")
    write_json(store.results_dir / "abc_feedback.json", {"task_id": "abc_feedback", "status": "COMPLETED",
                                                         "instruction": "另一个任务"})
    store.sync_legacy()
    result = store.save_feedback("abc", True, "评价")
    assert result["ok"] is False and "another task" in result["error"]
    result = store.delete_task("abc")
    assert result["ok"] is True
    assert (store.results_dir / "abc_feedback.json").is_file()
    assert store.get_detail("abc_feedback")["task"]["instruction"] == "另一个任务"


@pytest.mark.parametrize("bad_number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_nonfinite_legacy_json_is_reported_without_aborting_other_records(tmp_path, bad_number):
    folder = tmp_path / "runs" / "legacy"
    folder.mkdir(parents=True)
    (folder / "interactions.jsonl").write_text(
        '{"type":"paused","value":' + bad_number + '}\n{"type":"running","event_id":"valid"}\n', encoding="utf-8")
    write_jsonl(folder / "trace.jsonl", [{"step": 1, "action_type": "TAP"}])
    store = HistoryStore(tmp_path / "runs")
    response = store.sync_legacy()
    assert response["imported"] == 1
    assert any("Non-finite" in warning for warning in response["warnings"])
    detail = store.get_detail("legacy")
    assert len(detail["steps"]) == 1
    assert [event["event_id"] for event in detail["events"]] == ["valid"]


def test_invalid_unicode_json_is_reported_and_other_records_are_imported(tmp_path):
    folder = tmp_path / "runs" / "legacy"
    folder.mkdir(parents=True)
    (folder / "interactions.jsonl").write_text(
        '{"type":"paused","comment":"\\ud800"}\n{"type":"running","event_id":"valid"}\n', encoding="utf-8")
    (folder / "summary.json").write_text('{"completed":true,"answer":"\\ud800"}', encoding="utf-8")
    store = HistoryStore(tmp_path / "runs")
    result = store.sync_legacy()
    assert result["imported"] == 1
    assert sum("Invalid Unicode" in warning for warning in result["warnings"]) == 2
    assert len(store.get_detail("legacy")["events"]) == 1


def test_import_combines_trace_and_independent_events_chronologically(tmp_path):
    folder = tmp_path / "runs" / "legacy"
    write_jsonl(folder / "interactions.jsonl", [{"type": "running", "timestamp": 20}])
    write_jsonl(folder / "trace.jsonl", [{"step": 1, "interactions": [{"type": "paused", "timestamp": 10}]}])
    store = HistoryStore(tmp_path / "runs")
    store.sync_legacy()
    assert [event["type"] for event in store.get_detail("legacy")["events"]] == ["paused", "running"]


def test_protection_generator_is_frozen_before_iteration(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    for task_id in ("one", "two", "stale"):
        store.start_task(task_id, "测试", {}, 1000)
        store.release_task(task_id)
    store.sync_legacy(protected_task_ids=iter(["one", "two"]), recover_interrupted=True)
    assert store.get_detail("one")["task"]["status"] == "RUNNING"
    assert store.get_detail("two")["task"]["status"] == "RUNNING"
    finish(store, "expired")
    result = store.cleanup_expired(7, protected_task_ids=iter(["one", "two"]))
    assert set(result["skipped_task_ids"]) == {"one", "two"}
    assert result["deleted_screenshots"] == 0
    assert "deleted_task_ids" not in result
    assert store.get_detail("expired")["task"] is not None


def test_trusted_context_parent_alias_is_canonicalized_once(tmp_path, monkeypatch):
    real, alias = tmp_path / "real", tmp_path / "context_alias"
    real.mkdir()
    resolve = Path.resolve
    def aliased_resolve(path, *args, **kwargs):
        if path == alias or path.is_relative_to(alias):
            return resolve(real / path.relative_to(alias), *args, **kwargs)
        return resolve(path, *args, **kwargs)
    monkeypatch.setattr(Path, "resolve", aliased_resolve)
    store = HistoryStore(alias / "runs", alias / "results")
    assert store.runs_dir == real / "runs" and store.results_dir == real / "results"
    finish(store)
    folder = real / "runs" / "example"
    folder.mkdir()
    (folder / "step_001.png").write_bytes(b"image")
    store.add_screenshot("example", 1, 0, str(alias / "runs" / "example" / "step_001.png"))
    assert store.get_detail("example")["screenshots"][0]["missing"] is False


def test_artifact_root_redirect_is_rejected_even_under_trusted_parent(tmp_path, monkeypatch):
    runs, outside = tmp_path / "runs", tmp_path / "outside"
    runs.mkdir()
    outside.mkdir()
    resolve = Path.resolve
    def redirected_resolve(path, *args, **kwargs):
        if path == runs or path.is_relative_to(runs):
            return resolve(outside / path.relative_to(runs), *args, **kwargs)
        return resolve(path, *args, **kwargs)
    monkeypatch.setattr(Path, "resolve", redirected_resolve)
    with pytest.raises(ValueError, match="escapes|redirected"):
        HistoryStore(runs)


def test_export_rejects_an_image_handle_changed_during_open(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    folder = store.runs_dir / "example"
    folder.mkdir()
    image = folder / "step_001.png"
    image.write_bytes(b"allowed image")
    private = tmp_path / "private.png"
    private.write_bytes(b"private image")
    store.add_screenshot("example", 1, 0, str(image))
    original_open = os.open
    def changed_open(path, flags, *args, **kwargs):
        if Path(path) == image:
            return original_open(private, flags, *args, **kwargs)
        return original_open(path, flags, *args, **kwargs)
    monkeypatch.setattr(history_module.os, "open", changed_open)
    response = store.export_task("example", tmp_path / "exports", include_screenshots=True)
    assert response["ok"] is False and "changed" in response["error"]
    assert list((tmp_path / "exports").iterdir()) == []


def test_feedback_failure_restores_legacy_file_and_database(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    store.save_feedback("example", True, "原评价")
    target = store.results_dir / "example_feedback.json"
    original = target.read_bytes()
    sql(store, "CREATE TRIGGER block_vote BEFORE UPDATE ON feedback BEGIN SELECT RAISE(ABORT, 'injected'); END")
    with pytest.raises(sqlite3.IntegrityError, match="injected"):
        store.save_feedback("example", False, "新评价")
    assert target.read_bytes() == original
    assert store.get_detail("example")["task"]["feedback"]["comment"] == "原评价"


def test_delete_removes_linked_artifacts_and_latest_but_preserves_memory(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    folder = store.runs_dir / "example"
    write_json(folder / "summary.json", {"completed": True})
    (folder / "step_001.png").write_bytes(b"image")
    store.add_screenshot("example", 1, 0, str(folder / "step_001.png"))
    write_json(store.results_dir / "example.json", {"task_id": "example"})
    store.save_feedback("example", True, "完成")
    write_json(store.results_dir / "latest.json", {"task_id": "example"})
    memory = tmp_path / "agent_memory.json"
    memory.write_text("keep", encoding="utf-8")
    response = store.delete_task("example")
    assert response["ok"] is True and response["deleted_task_ids"] == ["example"]
    assert not folder.exists()
    assert not list(store.results_dir.iterdir())
    assert memory.read_text() == "keep"
    assert store.list_tasks()["total"] == 0
    assert store.sync_legacy()["imported"] == 0


def test_delete_protects_active_ids_across_instances_and_other_latest(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    store.start_task("active", "测试", {}, 1000)
    finish(store, "inactive")
    write_json(store.results_dir / "latest.json", {"task_id": "active"})
    other = HistoryStore(tmp_path / "runs")
    assert other.delete_task("active")["ok"] is False
    assert other.delete_task("inactive", protected_task_ids=["inactive"])["ok"] is False
    assert other.delete_task("inactive")["ok"] is True
    assert json.loads((store.results_dir / "latest.json").read_text())["task_id"] == "active"
    store.release_task("active")
    assert other.delete_task("active")["ok"] is True


def test_delete_filesystem_failure_rolls_back_all_already_moved_files(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    write_json(store.runs_dir / "example" / "summary.json", {"completed": True})
    write_json(store.results_dir / "example.json", {"task_id": "example"})
    replace = os.replace
    def failing_replace(source, destination):
        if Path(source) == store.results_dir / "example.json":
            raise PermissionError("injected file lock")
        return replace(source, destination)
    monkeypatch.setattr(history_module.os, "replace", failing_replace)
    response = store.delete_task("example")
    assert response["ok"] is False and response["deleted_task_ids"] == []
    assert "injected" in response["error"]
    assert (store.runs_dir / "example" / "summary.json").is_file()
    assert (store.results_dir / "example.json").is_file()
    assert store.get_detail("example")["task"] is not None
    assert sql(store, "SELECT * FROM deletion_journal") == []


def test_delete_database_failure_restores_files_and_keeps_task(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    write_json(store.runs_dir / "example" / "summary.json", {"completed": True})
    sql(store, "CREATE TRIGGER block_delete BEFORE DELETE ON tasks BEGIN SELECT RAISE(ABORT, 'injected database failure'); END")
    response = store.delete_task("example")
    assert response["ok"] is False and "database failure" in response["error"]
    assert (store.runs_dir / "example" / "summary.json").is_file()
    assert store.get_detail("example")["task"] is not None
    assert sql(store, "SELECT * FROM deletion_journal") == []


def test_committed_delete_cleanup_failure_is_reported_and_recovers_on_restart(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    write_json(store.runs_dir / "example" / "summary.json", {"completed": True})
    def failing_rmtree(path):
        raise PermissionError("injected cleanup lock")
    with monkeypatch.context() as patch:
        patch.setattr(history_module.shutil, "rmtree", failing_rmtree)
        response = store.delete_task("example")
    assert response["ok"] is False and response["cleanup_pending"] is True
    assert response["deleted_task_ids"] == ["example"]
    assert store.get_detail("example")["task"] is None
    assert sql(store, "SELECT stage FROM deletion_journal") == [("committed",)]
    reopened = HistoryStore(tmp_path / "runs")
    assert sql(reopened, "SELECT * FROM deletion_journal") == []
    assert reopened.sync_legacy()["imported"] == 0


def test_restart_restores_precommit_quarantine(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    folder = store.runs_dir / "example"
    write_json(folder / "summary.json", {"completed": True})
    operation = "a" * 32
    destination = store.runs_dir / ".history-trash" / operation / "0_example"
    destination.parent.mkdir(parents=True)
    plan = [{"source": str(folder), "destination": str(destination), "kind": "run"}]
    sql(store, "INSERT INTO deletion_journal VALUES(?,?,'staging',?)", (operation, "example", json.dumps(plan)))
    os.replace(folder, destination)
    reopened = HistoryStore(tmp_path / "runs")
    assert (folder / "summary.json").is_file()
    assert reopened.get_detail("example")["task"] is not None
    assert sql(reopened, "SELECT * FROM deletion_journal") == []


def test_retention_cleans_only_old_images_and_protects_active_and_controller_ids(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    old = time.time() - 30 * 86400
    for task_id in ("expired", "protected", "active"):
        store.start_task(task_id, "测试", {}, old)
        folder = store.runs_dir / task_id
        folder.mkdir()
        shot = folder / "step_001.png"
        shot.write_bytes(b"image")
        os.utime(shot, (old, old))
        store.add_screenshot(task_id, 1, 0, str(shot))
        store.save_step(task_id, {"step": 1, "action_type": "CLICK", "screenshot": str(shot)})
        if task_id != "active":
            store.finish_task(task_id, {"completed": True, "finished_at": old + 10})
    finish(store, "recent", started=time.time())
    assert store.cleanup_expired(0)["deleted_screenshots"] == 0
    response = store.cleanup_expired(7, protected_task_ids=["protected"])
    assert response["ok"] is True and response["deleted_screenshots"] == 1
    assert response["cleaned_task_ids"] == ["expired"]
    assert "deleted_task_ids" not in response
    assert set(response["skipped_task_ids"]) == {"active", "protected"}
    assert {task["task_id"] for task in store.list_tasks()["tasks"]} == {"expired", "active", "protected", "recent"}
    detail = store.get_detail("expired")
    assert len(detail["steps"]) == 1
    assert detail["screenshots"][0]["missing"] and detail["screenshots"][0]["expired"]
    assert store.get_detail("protected")["screenshots"][0]["missing"] is False
    store.release_task("active")


@pytest.mark.parametrize("identifier", ["../outside", "..", "a/b", "a\\b", "/absolute", "latest", "a" * 121])
def test_task_identifier_escape_is_rejected(tmp_path, identifier):
    store = HistoryStore(tmp_path / "runs")
    with pytest.raises(ValueError):
        store.delete_task(identifier)
    with pytest.raises(ValueError):
        store.start_task(identifier, "测试", {}, 1000)


def test_external_screenshot_references_are_rejected_and_not_exported(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    outside = tmp_path / "private.png"
    outside.write_bytes(b"private")
    with pytest.raises(ValueError, match="escapes"):
        store.add_screenshot("example", 1, 0, str(outside))
    write_json(store.runs_dir / "legacy" / "summary.json", {"completed": True, "answer_screenshot": str(outside)})
    write_jsonl(store.runs_dir / "legacy" / "trace.jsonl", [{"step": 1, "screenshot": str(outside)}])
    assert any("unsafe screenshot" in item.lower() for item in store.sync_legacy()["warnings"])
    assert store.get_detail("legacy")["task"]["source_screenshot"] is None
    result = store.export_task("legacy", tmp_path / "exports", include_screenshots=True)
    with zipfile.ZipFile(result["path"]) as archive:
        assert set(archive.namelist()) == {"manifest.json", "summary.json", "trace.jsonl", "interactions.jsonl", "replay.html"}
        assert b"private.png" not in archive.read("manifest.json")
    assert outside.read_bytes() == b"private"


def test_symlinked_artifact_is_rejected_before_delete_or_export(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    finish(store)
    folder = store.runs_dir / "example"
    folder.mkdir()
    target = tmp_path / "outside.txt"
    target.write_text("keep")
    link = folder / "step_001.png"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("This Windows account cannot create symbolic links")
    with pytest.raises(ValueError, match="Symbolic|escapes"):
        store.add_screenshot("example", 1, 0, str(link))
    result = store.delete_task("example")
    assert result["ok"] is False and target.read_text() == "keep"
    assert store.get_detail("example")["task"] is not None


def test_concurrent_writers_use_unique_event_sequences_and_persist_all_steps(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    store.start_task("example", "测试", {}, 1000)
    def append(index):
        worker = HistoryStore(tmp_path / "runs")
        worker.save_interaction("example", {"event_id": f"event-{index}", "type": "paused", "step": index})
        worker.save_step("example", {"step": index, "action_type": "TAP", "usage": {"input_tokens": 2}})
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(append, range(1, 13)))
    detail = store.get_detail("example")
    assert len(detail["steps"]) == 12 and len(detail["events"]) == 12
    assert {event["sequence"] for event in detail["events"]} == set(range(1, 13))
    assert detail["task"]["input_usage"] == 24
    store.release_task("example")
