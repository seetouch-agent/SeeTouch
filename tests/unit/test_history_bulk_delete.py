"""Batch history deletion keeps per-task safety and truthful partial outcomes."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest

from seetouch.history import HistoryStore
from seetouch.history import store as history_module


def finished(store, task_id):
    store.start_task(task_id, "测试历史", {}, 1000)
    store.finish_task(task_id, {"completed": True, "finished_at": 1001})
    folder = store.runs_dir / task_id
    folder.mkdir(exist_ok=True)
    (folder / "summary.json").write_text('{"completed":true}', encoding="utf-8")


def bridge():
    path = Path(__file__).resolve().parents[2] / "android/app/src/main/python/seetouchapp/history_entry.py"
    spec = importlib.util.spec_from_file_location("history_bulk_bridge", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call(module, root, **request):
    return json.loads(module.handle(str(root / "files"), str(root / "cache"),
                                   json.dumps({"action": "delete_many", **request})))


def test_selected_delete_is_deduplicated_and_preserves_other_history_and_user_files(tmp_path):
    store = HistoryStore(tmp_path / "files" / "runs")
    for task_id in ("one", "two", "keep"):
        finished(store, task_id)
        store.save_feedback(task_id, True, "已评价")
    memory = tmp_path / "files" / "agent_memory.json"
    external_export = tmp_path / "saved_by_user.zip"
    memory.write_text("keep memory", encoding="utf-8")
    external_export.write_bytes(b"keep external export")
    result = store.delete_tasks(["one", "two", "one"])
    assert result["ok"] and result["requested_count"] == 2
    assert result["deleted_task_ids"] == ["one", "two"]
    assert result["skipped_task_ids"] == result["failed_task_ids"] == []
    assert store.get_detail("one")["task"] is None
    assert not (store.runs_dir / "two").exists()
    assert store.get_detail("keep")["task"]["feedback"]["positive"]
    assert memory.read_text(encoding="utf-8") == "keep memory"
    assert external_export.read_bytes() == b"keep external export"


@pytest.mark.parametrize("fields", [
    {}, {"task_ids": []}, {"task_ids": "one"}, {"task_ids": True},
    {"task_ids": ["one", 3]}, {"task_ids": ["one", "../outside"]},
    {"task_ids": ["one", "latest"]}, {"task_ids": ["one"] * 1001},
    {"scope": "filtered"}, {"scope": True},
    {"scope": "all", "task_ids": ["one"]},
    {"task_ids": ["one"], "protected_task_ids": "one"},
    {"task_ids": ["one"], "protected_task_ids": ["../invalid"]},
])
def test_invalid_batch_is_rejected_before_any_target_is_deleted(tmp_path, fields):
    store = HistoryStore(tmp_path / "runs")
    finished(store, "one")
    with pytest.raises((ValueError, TypeError)):
        store.delete_tasks(**fields)
    assert store.get_detail("one")["task"] is not None
    assert (store.runs_dir / "one" / "summary.json").is_file()


def test_all_skips_all_nonterminal_states_and_pending_result_writes(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    for state in ("RUNNING", "PAUSED", "WAITING_USER", "TAKEOVER"):
        task_id = state.lower()
        store.start_task(task_id, "尚未结束", {}, 1000)
        store.set_task_state(task_id, state)
        # Persisted nonterminal state is protected even without an active
        # recorder instance, for example while the UI is reconnecting.
        store.release_task(task_id)
    for task_id in ("done", "saving"):
        finished(store, task_id)
    result = store.delete_tasks(scope="all", protected_task_ids=iter(["saving"]))
    assert result["ok"]
    assert result["requested_count"] == 6
    assert result["deleted_task_ids"] == ["done"]
    assert set(result["skipped_task_ids"]) == {"running", "paused", "waiting_user", "takeover", "saving"}
    assert store.list_tasks()["total"] == 5


def test_all_freezes_targets_before_deleting_and_never_expands_to_new_tasks(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path / "runs")
    finished(store, "old")
    delete = store.delete_task

    def create_then_delete(task_id, **kwargs):
        finished(store, "arrived_later")
        return delete(task_id, **kwargs)

    monkeypatch.setattr(store, "delete_task", create_then_delete)
    result = store.delete_tasks(scope="all")
    assert result["requested_count"] == 1 and result["deleted_task_ids"] == ["old"]
    assert store.get_detail("arrived_later")["task"] is not None


def test_one_failed_delete_does_not_rollback_other_tasks_and_missing_ids_are_explicit(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    for task_id in ("good", "blocked"):
        finished(store, task_id)
    with sqlite3.connect(store.db_path) as db:
        db.execute("""CREATE TRIGGER block_one BEFORE DELETE ON tasks
            WHEN OLD.task_id='blocked' BEGIN SELECT RAISE(ABORT, 'private database detail'); END""")
    result = store.delete_tasks(["blocked", "good", "missing"])
    assert not result["ok"]
    assert result["deleted_task_ids"] == ["good"]
    assert result["failed_task_ids"] == ["blocked", "missing"]
    assert result["failures"] == [{"task_id": "blocked", "reason": "delete_failed"},
                                  {"task_id": "missing", "reason": "not_found"}]
    assert store.get_detail("blocked")["task"] is not None
    assert (store.runs_dir / "blocked" / "summary.json").is_file()
    assert store.get_detail("good")["task"] is None
    assert "private database detail" not in json.dumps(result)


def test_committed_batch_cleanup_failure_keeps_deleted_ids_and_recovers_on_reopen(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path / "runs")
    for task_id in ("one", "two"):
        finished(store, task_id)
    remove_tree = history_module.shutil.rmtree

    def locked(path, *args, **kwargs):
        if any(Path(path).glob("*_one")):
            raise PermissionError("private quarantine lock")
        return remove_tree(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(history_module.shutil, "rmtree", locked)
        result = store.delete_tasks(["one", "two"])
    assert not result["ok"]
    assert result["deleted_task_ids"] == ["one", "two"]
    assert result["cleanup_pending_task_ids"] == ["one"]
    assert result["failed_task_ids"] == []
    assert store.list_tasks()["total"] == 0
    reopened = HistoryStore(tmp_path / "runs")
    with sqlite3.connect(reopened.db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM deletion_journal").fetchone()[0] == 0
    assert reopened.sync_legacy()["imported"] == 0


def test_database_failure_after_a_success_keeps_committed_ids_in_batch_result(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path / "runs")
    for task_id in ("first", "second"):
        finished(store, task_id)
    delete = store.delete_task

    def unavailable():
        raise sqlite3.OperationalError("private database failure")

    def disconnect_after_delete(task_id, **kwargs):
        result = delete(task_id, **kwargs)
        patch.setattr(store, "_connection", unavailable)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(store, "delete_task", disconnect_after_delete)
        result = store.delete_tasks(["first", "second"])
    assert not result["ok"]
    assert result["deleted_task_ids"] == ["first"]
    assert result["failed_task_ids"] == ["second"]
    assert "private database failure" not in json.dumps(result)
    reopened = HistoryStore(tmp_path / "runs")
    assert reopened.get_detail("first")["task"] is None
    assert reopened.get_detail("second")["task"] is not None


def test_bridge_preserves_partial_results_and_current_controller_protection(tmp_path):
    module = bridge()
    store = HistoryStore(tmp_path / "files" / "runs")
    for task_id in ("done", "saving"):
        finished(store, task_id)
    result = call(module, tmp_path, task_ids=["done", "saving", "missing"], protected_task_ids=["saving"])
    assert result["ok"]  # The request was valid; item outcomes are explicit.
    data = result["data"]
    assert not data["complete"]
    assert data["deleted_task_ids"] == ["done"]
    assert data["skipped_task_ids"] == ["saving"]
    assert data["failed_task_ids"] == ["missing"]
    assert store.get_detail("saving")["task"] is not None


@pytest.mark.parametrize("fields", [
    {"task_ids": ["one", "bad/id"]}, {"task_ids": None},
    {"scope": None}, {"scope": "all", "task_ids": None},
    {"task_ids": ["one"], "protected_task_ids": "one"},
])
def test_bridge_rejects_malformed_batch_without_deleting_valid_prefix(tmp_path, fields):
    store = HistoryStore(tmp_path / "files" / "runs")
    finished(store, "one")
    assert not call(bridge(), tmp_path, **fields)["ok"]
    assert store.get_detail("one")["task"] is not None


def test_empty_delete_all_is_successful_and_selected_id_is_required(tmp_path):
    module = bridge()
    response = call(module, tmp_path, scope="all")
    assert response["ok"] and response["data"]["complete"]
    assert response["data"]["requested_count"] == 0
    assert response["data"]["deleted_task_ids"] == []
