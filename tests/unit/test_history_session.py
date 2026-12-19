"""The real recorder writes replay data, not just a UI-only history mock."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import time

from PIL import Image
import pytest

from seetouch.core.action import Action, ActionOutput
from seetouch.core.session import Session
from seetouch.core.task import Task
from seetouch.history import HistoryStore


def _bridge():
    path = Path(__file__).resolve().parents[2] / "android/app/src/main/python/seetouchapp/history_entry.py"
    spec = importlib.util.spec_from_file_location("history_entry_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _call(module, root, action, **fields):
    return json.loads(module.handle(str(root / "files"), str(root / "cache"),
                                   json.dumps({"action": action, **fields})))


@pytest.mark.parametrize("already_imported", [False, True])
def test_history_bridge_reopens_answer_from_android_files_alias(tmp_path, monkeypatch, already_imported):
    """The instant result uses Context.filesDir, which can alias the canonical files directory."""
    files = tmp_path / "files"
    alias = tmp_path / "android_context" / "files"
    real_resolve = Path.resolve

    def resolve(path, *args, **kwargs):
        if path.is_relative_to(alias):
            path = files / path.relative_to(alias)
        return real_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    folder = files / "runs" / "weather"
    folder.mkdir(parents=True)
    (files / "results").mkdir()
    original = folder / "step_003.png"
    source = folder / "step_003_retry_1.png"
    for image in (original, source):
        Image.new("RGB", (8, 8), "blue").save(image)
    raw = str(alias / "runs" / "weather" / source.name)
    result = {"task_id": "weather", "answer": "上海阴", "status": "COMPLETED",
              "source_step": 3, "source_screenshot": raw}
    (files / "results/weather.json").write_text(json.dumps(result), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps({
        "completed": True, "answer": "上海阴", "answer_source_step": 3, "answer_screenshot": raw,
    }), encoding="utf-8")
    (folder / "trace.jsonl").write_text(json.dumps({"step": 3, "screenshot": raw}), encoding="utf-8")
    if already_imported:
        # Older bridges canonicalized the Context before importing the original path.
        HistoryStore(files / "runs").sync_legacy()
    module = _bridge()
    for _ in range(2):
        response = _call(module, alias.parent, "detail", task_id="weather")
        assert response["ok"], response
        detail = response["data"]
        assert detail["task"]["source_step"] == 3
        assert detail["task"]["source_screenshot"] == str(source)
        assert detail["steps"][0]["screenshot"] == str(source)
        assert not detail["warnings"]
    assert HistoryStore(alias / "runs").sync_legacy()["unchanged"] == 1


def test_weather_source_uses_only_the_recorded_attempt_and_never_another_image(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    shot = folder / "step_003_retry_1.png"
    shot.write_bytes(b"weather")
    other = folder / "step_003.png"
    other.write_bytes(b"other")
    store.add_screenshot("weather", 3, 0, str(other))
    store.save_step("weather", {"step": 3, "screenshot": str(shot)})
    store.finish_task("weather", {"completed": True, "answer": "上海阴", "source_step": 3})
    assert store.get_detail("weather")["task"]["source_screenshot"] == str(shot)
    shot.unlink()
    assert store.get_detail("weather")["task"]["source_screenshot"] is None


def test_empty_result_reference_does_not_mask_runner_evidence(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    shot = folder / "step_003.png"
    shot.write_bytes(b"weather")
    store.finish_task("weather", {"completed": True, "answer": "上海阴", "source_step": None,
                                  "source_screenshot": None, "answer_source_step": 3,
                                  "answer_screenshot": str(shot)})
    task = store.get_detail("weather")["task"]
    assert (task["source_step"], task["source_screenshot"]) == (3, str(shot))


@pytest.mark.parametrize("removal", ["missing", "expired"])
def test_lost_answer_image_never_links_to_another_attempt(tmp_path, removal):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    source, retry = folder / "step_003.png", folder / "step_003_retry_1.png"
    for image in (source, retry):
        image.write_bytes(b"weather")
    store.add_screenshot("weather", 3, 0, str(source))
    store.save_step("weather", {"step": 3, "screenshot": str(retry)})
    store.finish_task("weather", {"completed": True, "answer": "上海阴", "answer_source_step": 3,
                                  "answer_screenshot": str(source)})
    assert store.get_detail("weather")["task"]["source_screenshot"] == str(source)
    if removal == "expired":
        old = time.time() - 8 * 86400
        os.utime(source, (old, old))
        assert store.cleanup_expired(7)["deleted_screenshots"] == 1
    else:
        source.unlink()
    detail = HistoryStore(store.runs_dir).get_detail("weather")
    assert detail["task"]["source_screenshot"] is None
    assert detail["task"].get("answer_screenshot") is None
    assert detail["task"]["answer"] == "上海阴"
    assert detail["steps"][0]["screenshot"] == str(retry)
    assert detail["screenshots"][0]["expired"] == (removal == "expired")
    assert detail["warnings"]


def test_null_result_step_does_not_mask_runner_step_on_legacy_import(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    store.results_dir.mkdir()
    source = folder / "step_003.png"
    source.write_bytes(b"weather")
    (store.results_dir / "weather.json").write_text(json.dumps({
        "answer": "上海阴", "source_step": None, "source_screenshot": None,
    }), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps({
        "completed": True, "answer_source_step": 3,
    }), encoding="utf-8")
    (folder / "trace.jsonl").write_text(json.dumps({"step": 3, "screenshot": str(source)}), encoding="utf-8")
    store.sync_legacy()
    task = store.get_detail("weather")["task"]
    assert (task["source_step"], task["source_screenshot"]) == (3, str(source))


def test_late_summary_cannot_illustrate_an_earlier_answer_with_an_unrelated_image(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    shot = folder / "step_005.png"
    shot.write_bytes(b"later answer")
    store.finish_task("weather", {"completed": True, "answer": "上海阴"})
    store.finish_task("weather", {"completed": True, "answer": "北京晴",
                                  "answer_source_step": 5, "answer_screenshot": str(shot)})
    task = store.get_detail("weather")["task"]
    assert task["answer"] == "上海阴"
    assert task["source_screenshot"] is None and task["source_step"] is None


@pytest.mark.parametrize("removed", [False, True])
def test_pre_upgrade_index_keeps_explicit_runner_image_ahead_of_trace_retry(tmp_path, removed):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    source, retry = folder / "step_003.png", folder / "step_003_retry_1.png"
    if not removed:
        source.write_bytes(b"answer")
    retry.write_bytes(b"retry")
    store.save_step("weather", {"step": 3, "screenshot": str(retry)})
    store.finish_task("weather", {"completed": True, "answer": "上海阴", "answer_source_step": 3,
                                  "answer_screenshot": str(source)})
    # Simulate the pre-fix database, which persisted null Android fields alongside
    # the original runner reference. No summary file remains to repair the index.
    with store._connection() as db:
        old = store._ensure_task(db, "weather")
        old.update(source_step=None, source_screenshot=None)
        store._write_task(db, old)
    task = HistoryStore(store.runs_dir).get_detail("weather")["task"]
    assert task["source_step"] == 3
    assert task["source_screenshot"] == (None if removed else str(source))
    assert task["answer_screenshot"] == task["source_screenshot"]


@pytest.mark.parametrize("initial", ["android", "finalized"])
@pytest.mark.parametrize("late_answer", ["北京晴", "上海阴"])
def test_resync_does_not_pair_an_earlier_result_with_a_late_summary(tmp_path, initial, late_answer):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    source, late = folder / "step_003.png", folder / "step_004.png"
    source.write_bytes(b"answer")
    late.write_bytes(b"unrelated")
    result = {"answer": "上海阴", "status": "COMPLETED", "source_step": 3, "source_screenshot": str(source)}
    if initial == "android":
        store.results_dir.mkdir()
        (store.results_dir / "weather.json").write_text(json.dumps(result), encoding="utf-8")
    else:
        store.finish_task("weather", result)
    (folder / "summary.json").write_text(json.dumps({
        "completed": True, "answer": late_answer, "answer_source_step": 4, "answer_screenshot": str(late),
    }), encoding="utf-8")
    for _ in range(2):
        reopened = HistoryStore(store.runs_dir)
        reopened.sync_legacy()
        task = reopened.get_detail("weather")["task"]
        assert task["answer"] == "上海阴"
        assert (task["source_step"], task["source_screenshot"]) == (3, str(source))
        assert task.get("answer_source_step") != 4


@pytest.mark.parametrize("origin", ["android_step", "android_path", "database_step"])
def test_partial_source_cannot_be_replaced_by_another_step_with_identical_text(tmp_path, origin):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    source, late = folder / "step_003.png", folder / "step_004.png"
    source.write_bytes(b"source")
    late.write_bytes(b"late")
    result = {"status": "COMPLETED", "answer": "上海阴"}
    if origin == "android_path":
        result["source_screenshot"] = str(source)
    else:
        result["source_step"] = 3
    if origin == "database_step":
        store.finish_task("weather", result)
    else:
        store.results_dir.mkdir()
        (store.results_dir / "weather.json").write_text(json.dumps(result), encoding="utf-8")
    (folder / "trace.jsonl").write_text(json.dumps({"step": 3, "screenshot": str(source)}), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps({
        "completed": True, "answer": "上海阴", "answer_source_step": 4, "answer_screenshot": str(late),
    }), encoding="utf-8")
    store.sync_legacy()
    task = store.get_detail("weather")["task"]
    assert task["source_screenshot"] == str(source)
    assert task["source_step"] in ((None, 3) if origin == "android_path" else (3,))


@pytest.mark.parametrize("partial", ["path", "step_after_recovery"])
def test_matching_summary_can_complete_a_partial_source(tmp_path, partial):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    store.results_dir.mkdir()
    source = folder / "step_003.png"
    source.write_bytes(b"source")
    if partial == "path":
        result = {"status": "COMPLETED", "answer": "上海阴", "source_screenshot": str(source)}
    else:
        result = {"status": "INTERRUPTED", "answer": "旧回答", "source_step": 1, "reason_code": "interrupted"}
        store.finish_task("weather", result)
        store.finish_task("weather", {"completed": True, "answer": "上海阴", "source_step": 3})
    (store.results_dir / "weather.json").write_text(json.dumps(result), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps({
        "completed": True, "answer": "上海阴", "answer_source_step": 3, "answer_screenshot": str(source),
    }), encoding="utf-8")
    store.sync_legacy()
    task = store.get_detail("weather")["task"]
    assert (task["answer"], task["source_step"], task["source_screenshot"]) == ("上海阴", 3, str(source))
    assert task["status"] == "COMPLETED" and not task.get("reason_code")


@pytest.mark.parametrize("removed", [False, True])
def test_reimport_keeps_first_indexed_source_when_android_has_no_path(tmp_path, removed):
    store = HistoryStore(tmp_path / "files/runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    store.results_dir.mkdir()
    result = {"status": "COMPLETED", "answer": "上海阴", "source_step": None, "source_screenshot": None}
    (store.results_dir / "weather.json").write_text(json.dumps(result), encoding="utf-8")
    source, retry = folder / "step_003.png", folder / "step_003_retry_1.png"
    summary = folder / "summary.json"
    for path in (source, retry):
        path.write_bytes(b"evidence")
        summary.write_text(json.dumps({
            "completed": True, "answer": "上海阴", "answer_source_step": 3, "answer_screenshot": str(path),
        }), encoding="utf-8")
        task = _call(_bridge(), tmp_path, "detail", task_id="weather")["data"]["task"]
        expected = str(source) if source.exists() else None
        assert task["source_screenshot"] == expected
        assert task.get("answer_screenshot") == expected
        if removed and path == source:
            source.unlink()


@pytest.mark.parametrize("origin", ["android", "database"])
def test_completed_result_rejects_stale_interrupted_summary_on_first_import(tmp_path, origin):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    result = {"status": "COMPLETED", "answer": "上海阴", "started_at": 180, "finished_at": 200}
    if origin == "android":
        store.results_dir.mkdir()
        (store.results_dir / "weather.json").write_text(json.dumps(result), encoding="utf-8")
    else:
        store.finish_task("weather", result)
    (folder / "summary.json").write_text(json.dumps({
        "status": "INTERRUPTED", "completed": False, "answer": "待处理", "finished_at": 100,
        "aborted_reason": "interrupted", "terminal_reason": "interrupted", "reason_code": "interrupted",
    }), encoding="utf-8")
    store.sync_legacy()
    task = store.get_detail("weather")["task"]
    assert (task["status"], task["answer"], task.get("completed")) == ("COMPLETED", "上海阴", True)
    assert not any(task.get(k) for k in ("reason_code", "terminal_reason", "aborted_reason"))
    assert (task["started_at"], task["finished_at"]) == (180, 200)


def test_resync_does_not_replace_start_time_with_newer_folder_mtime(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    (folder / "summary.json").write_text('{"completed":true,"answer":"ready"}', encoding="utf-8")
    store.sync_legacy()
    first = store.get_detail("weather")["task"]
    (folder / "step_001.png").write_bytes(b"image")
    later = first["finished_at"] + 60
    os.utime(folder, (later, later))
    store.sync_legacy()
    task = store.get_detail("weather")["task"]
    assert task["started_at"] == first["started_at"] <= task["finished_at"]


@pytest.mark.parametrize("interim_file", [False, True])
def test_resync_accepts_new_answer_and_source_when_interrupted_run_finishes(tmp_path, interim_file):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    source = folder / "step_004.png"
    source.write_bytes(b"resumed")
    interim = {"status": "INTERRUPTED", "answer": "待处理", "source_step": 3,
               "source_screenshot": str(folder / "step_003.png")}
    store.finish_task("weather", interim)
    if interim_file:
        store.results_dir.mkdir()
        (store.results_dir / "weather.json").write_text(json.dumps(interim), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps({
        "completed": True, "status": "COMPLETED", "answer": "上海阴",
        "answer_source_step": 4, "answer_screenshot": str(source),
    }), encoding="utf-8")
    store.sync_legacy()
    task = store.get_detail("weather")["task"]
    assert task["status"] == "COMPLETED"
    assert (task["answer"], task["source_screenshot"]) == ("上海阴", str(source))


@pytest.mark.parametrize("mode", ["callback", "summary", "summary_with_interim"])
@pytest.mark.parametrize("has_image", [False, True])
def test_interrupted_result_is_replaced_as_a_unit(tmp_path, mode, has_image):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    old, new = folder / "step_003.png", folder / "step_004.png"
    old.write_bytes(b"interrupted")
    new.write_bytes(b"complete")
    interrupted = {"status": "INTERRUPTED", "completed": False, "answer": "待处理",
                   "terminal_reason": "process_interrupted", "reason_code": "interrupted",
                   "aborted_reason": "interrupted", "finished_at": 100,
                   "answer_source_step": 3, "answer_screenshot": str(old)}
    store.finish_task("weather", interrupted)
    final = {"completed": True, "answer": "上海阴"}
    if has_image:
        final.update(answer_source_step=4, answer_screenshot=str(new))
    if mode == "callback":
        store.finish_task("weather", final)
    else:
        if mode == "summary_with_interim":
            store.results_dir.mkdir()
            (store.results_dir / "weather.json").write_text(json.dumps(interrupted), encoding="utf-8")
        (folder / "summary.json").write_text(json.dumps(final), encoding="utf-8")
        store.sync_legacy()
    task = HistoryStore(store.runs_dir).get_detail("weather")["task"]
    assert (task["status"], task["answer"]) == ("COMPLETED", "上海阴")
    assert task["source_step"] == (4 if has_image else None)
    assert task["source_screenshot"] == (str(new) if has_image else None)
    assert not any(task.get(key) for key in ("terminal_reason", "reason_code", "aborted_reason"))
    assert task["finished_at"] > 100


@pytest.mark.parametrize("late_summary", [False, True])
def test_interim_android_file_cannot_reopen_a_final_result(tmp_path, late_summary):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    store.results_dir.mkdir()
    interim = {"status": "INTERRUPTED", "answer": "待处理", "reason_code": "interrupted"}
    (store.results_dir / "weather.json").write_text(json.dumps(interim), encoding="utf-8")
    store.finish_task("weather", interim)
    store.finish_task("weather", {"status": "COMPLETED", "answer": "上海阴", "finished_at": 200})
    if late_summary:
        (folder / "summary.json").write_text(json.dumps({
            "completed": True, "answer": "其他任务", "finished_at": 300,
        }), encoding="utf-8")
    store.sync_legacy()
    task = store.get_detail("weather")["task"]
    assert (task["status"], task["answer"], task["finished_at"]) == ("COMPLETED", "上海阴", 200)
    assert not task["reason_code"]


@pytest.mark.parametrize("bad_path", [".", "./"])
def test_invalid_answer_directory_keeps_text_and_never_substitutes_a_retry(tmp_path, bad_path):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    retry = folder / "step_003_retry_1.png"
    retry.write_bytes(b"not the answer")
    store.save_step("weather", {"step": 3, "screenshot": str(retry)})
    store.finish_task("weather", {"completed": True, "answer": "上海阴",
                                  "answer_source_step": 3, "answer_screenshot": bad_path})
    task = store.get_detail("weather")["task"]
    assert task["answer"] == "上海阴" and task["source_screenshot"] is None


def test_wrong_step_in_trace_cannot_supply_the_answer_screenshot(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    folder = store.runs_dir / "weather"
    folder.mkdir()
    shot = folder / "step_002.png"
    shot.write_bytes(b"wrong step")
    store.save_step("weather", {"step": 3, "screenshot": str(shot)})
    store.finish_task("weather", {"completed": True, "answer": "上海阴", "source_step": 3})
    assert store.get_detail("weather")["task"]["source_screenshot"] is None


def test_rejected_cross_task_source_never_falls_back_to_a_local_step(tmp_path):
    store = HistoryStore(tmp_path / "runs")
    own = store.runs_dir / "weather" / "step_003.png"
    other = store.runs_dir / "other" / "step_003.png"
    for image in (own, other):
        image.parent.mkdir()
        image.write_bytes(b"fixture")
    store.save_step("weather", {"step": 3, "screenshot": str(own)})
    store.finish_task("weather", {"completed": True, "answer": "上海阴", "source_step": 3,
                                  "source_screenshot": str(other)})
    detail = HistoryStore(store.runs_dir).get_detail("weather")
    assert detail["task"]["source_screenshot"] is None
    assert detail["steps"][0]["screenshot"] == str(own)
    assert any("unsafe" in warning.lower() for warning in detail["warnings"])
    assert str(other) not in detail["task"].values()


def test_real_session_survives_reopen_with_steps_events_attempts_and_feedback(tmp_path):
    runs = tmp_path / "files" / "runs"
    session = Session(Task("检查设置", task_id="history_session"), runs,
                      metadata={"model_id": "mock-model", "reasoner": "mock"})
    session.save_screenshot(1, Image.new("RGB", (8, 8), "blue"))
    screenshot = session.save_screenshot(1, Image.new("RGB", (8, 8), "green"), attempt=1)
    session.record_interaction({"type": "paused", "step": 1, "reason": "用户暂停"})
    session.record_interaction({"type": "running", "step": 1})
    session.record_step(1, ActionOutput(Action("CLICK", {"point": [500, 500]}),
                        screen_summary="设置页面", action_summary="打开选项"), True,
                        screenshot_path=screenshot, execution_result={
                            "status": "ok", "dispatched": True, "effect": "changed"})
    session.mark_completed()
    result = session.summarize()
    assert result.completed and result.history_status == "saved"
    store = HistoryStore(runs)
    detail = store.get_detail("history_session")
    assert detail["task"]["status"] == "COMPLETED"
    assert detail["steps"][0]["execution"]["effect"] == "changed"
    assert len(detail["screenshots"]) == 2
    assert len(detail["events"]) == 2
    store.sync_legacy()
    assert len(store.get_detail("history_session")["events"]) == 2
    store.save_feedback("history_session", True, "符合预期")
    assert HistoryStore(runs).get_detail("history_session")["task"]["feedback"]["positive"] is True


def test_storage_failure_does_not_turn_execution_success_into_failure(tmp_path, monkeypatch):
    session = Session(Task("测试", task_id="history_failure"), tmp_path / "runs")
    def fail(*args, **kwargs):
        raise OSError("database unavailable")
    monkeypatch.setattr(session._history, "save_step", fail)
    session.record_step(1, ActionOutput(Action("COMPLETE", {})), None)
    session.mark_completed()
    result = session.summarize()
    assert result.completed
    assert result.history_status == "partial"
    assert "history_database_write_failed" in result.history_error
    summary = json.loads(session.summary_path.read_text(encoding="utf-8"))
    assert summary["history_status"] == "partial"


def test_nonterminal_summary_keeps_task_protected(tmp_path):
    runs = tmp_path / "runs"
    session = Session(Task("正在执行", task_id="history_active"), runs)
    session.summarize()
    store = HistoryStore(runs)
    outcome = store.delete_task("history_active")
    assert outcome.get("ok") is False
    session.mark_aborted("user_stopped")
    session.summarize()
    assert store.delete_task("history_active").get("ok") is True


def test_android_bridge_recovery_and_safe_local_settings(tmp_path):
    module = _bridge()
    files = tmp_path / "files"
    store = HistoryStore(files / "runs", files / "results")
    store.start_task("history_crashed", "旧进程任务", {}, 100)
    store.release_task("history_crashed")
    settings = _call(module, tmp_path, "settings_get")["data"]
    assert settings["retention_days"] == 7
    assert settings["retention_policy"] == "screenshots_only"
    assert _call(module, tmp_path, "settings_set", days=30)["ok"]
    assert not _call(module, tmp_path, "settings_set", days=-1)["ok"]
    assert not _call(module, tmp_path, "settings_set", days=0)["ok"]
    assert not _call(module, tmp_path, "settings_set", days=31)["ok"]
    page = _call(module, tmp_path, "list")
    assert page["ok"]
    assert page["data"]["tasks"][0]["status"] == "INTERRUPTED"
    assert not _call(module, tmp_path, "detail", task_id="../outside")["ok"]


def test_automatic_cleanup_expires_old_images_and_skips_repeated_app_opens(tmp_path, monkeypatch):
    module = _bridge()
    runs = tmp_path / "files" / "runs"
    first = Session(Task("检查设置", task_id="cleanup_done"), runs)
    active = Session(Task("继续检查", task_id="cleanup_running"), runs)
    image = Image.new("RGB", (8, 8), "blue")
    old_shot = first.save_screenshot(1, image)
    recent_shot = first.save_screenshot(2, image)
    active_shot = active.save_screenshot(1, image)
    old = time.time() - 8 * 86400
    for path in (old_shot, active_shot):
        os.utime(path, (old, old))
    first.record_step(1, ActionOutput(Action("CLICK", {"point": [500, 500]}),
                                     action_summary="检查设置"), True, screenshot_path=old_shot)
    first.mark_completed()
    first.summarize()
    try:
        outcome = _call(module, tmp_path, "cleanup_if_due")
        assert outcome["ok"]
        assert outcome["data"]["deleted_screenshots"] == 1
        assert not old_shot.exists()
        assert recent_shot.is_file()
        assert active_shot.is_file()
        detail = HistoryStore(runs).get_detail("cleanup_done")
        assert detail["task"]["status"] == "COMPLETED"
        assert detail["steps"][0]["action_summary"] == "检查设置"
        assert detail["screenshots"][0]["expired"]

        # Returning to the foreground again should not scan history.
        with monkeypatch.context() as patch:
            def unexpected_sync(*args, **kwargs):
                pytest.fail("A recent successful cleanup should skip the history scan")

            patch.setattr(module.HistoryStore, "sync_legacy", unexpected_sync)
            assert _call(module, tmp_path, "cleanup_if_due")["data"]["skipped"] is True

        # A changed retention setting is applied on the next automatic check.
        assert _call(module, tmp_path, "settings_set", days=1)["ok"]
        two_days_ago = time.time() - 2 * 86400
        os.utime(recent_shot, (two_days_ago, two_days_ago))
        assert _call(module, tmp_path, "cleanup_if_due")["data"]["deleted_screenshots"] == 1
        assert not recent_shot.exists()
        assert active_shot.is_file()
    finally:
        active.close_history()


def test_failed_automatic_cleanup_is_retried(tmp_path, monkeypatch):
    module = _bridge()
    with monkeypatch.context() as patch:
        patch.setattr(module.HistoryStore, "cleanup_expired", lambda *args, **kwargs: {"ok": False})
        assert _call(module, tmp_path, "cleanup_if_due")["ok"] is False
    assert _call(module, tmp_path, "cleanup_if_due")["data"]["deleted_screenshots"] == 0
    assert _call(module, tmp_path, "cleanup_if_due")["data"]["skipped"] is True


def test_android_bridge_feedback_export_delete_and_active_protection(tmp_path):
    module = _bridge()
    store = HistoryStore(tmp_path / "files" / "runs")
    store.start_task("history_done", "完成的任务", {}, 100)
    store.finish_task("history_done", {"completed": True, "finished_at": 101})
    assert _call(module, tmp_path, "feedback", task_id="history_done", positive=False, comment="需改进")["ok"]
    assert not _call(module, tmp_path, "delete", task_id="history_done", protected_task_id="history_done")["ok"]
    assert not _call(module, tmp_path, "delete", task_id="history_done", protected_task_ids=["history_done"])["ok"]
    exported = _call(module, tmp_path, "export", task_id="history_done", include_screenshots=False)
    assert exported["ok"]
    assert Path(exported["data"]["path"]).is_file()
    assert _call(module, tmp_path, "delete", task_id="history_done")["ok"]
    assert not _call(module, tmp_path, "detail", task_id="history_done")["ok"]


@pytest.mark.parametrize("fields", [{"limit": 0}, {"offset": -1}, {"limit": True}])
def test_bridge_rejects_invalid_pagination(tmp_path, fields):
    assert not _call(_bridge(), tmp_path, "list", **fields)["ok"]


def test_bridge_preserves_committed_deletion_ids(tmp_path, monkeypatch):
    module = _bridge()
    store = HistoryStore(tmp_path / "files" / "runs")
    store.start_task("partial_delete", "清理测试", {}, 100)
    store.finish_task("partial_delete", {"completed": True})
    monkeypatch.setattr(module.HistoryStore, "delete_task", lambda *args, **kwargs: {
        "ok": False, "deleted": True, "deleted_task_ids": ["partial_delete"],
        "cleanup_pending": True, "error": "quarantine removal failed", "warnings": []})
    response = _call(module, tmp_path, "delete", task_id="partial_delete")
    assert response["ok"] is False
    assert response["data"]["deleted_task_ids"] == ["partial_delete"]


@pytest.mark.parametrize("old_days,new_days", [(0, 7), (15, 15), (3650, 30)])
def test_bridge_migrates_legacy_task_retention_to_screenshot_only(tmp_path, old_days, new_days):
    files = tmp_path / "files"
    files.mkdir()
    (files / "history_settings.json").write_text(json.dumps({"retention_days": old_days}), encoding="utf-8")
    result = _call(_bridge(), tmp_path, "settings_get")
    assert result["ok"]
    assert result["data"]["retention_days"] == new_days
    assert result["data"]["retention_policy"] == "screenshots_only"
    saved = json.loads((files / "history_settings.json").read_text(encoding="utf-8"))
    assert saved["settings_version"] == 2
    assert saved["retention_days"] == new_days


def test_bridge_cleanup_keeps_text_feedback_and_protected_screenshot(tmp_path):
    module = _bridge()
    files = tmp_path / "files"
    store = HistoryStore(files / "runs")
    images = {}
    for identifier in ("old_done", "still_saving"):
        folder = files / "runs" / identifier
        folder.mkdir()
        image = folder / "step_001.png"
        Image.new("RGB", (8, 8), "blue").save(image)
        old_time = time.time() - 10 * 86400
        os.utime(image, (old_time, old_time))
        store.start_task(identifier, "检查设置", {}, old_time)
        store.save_step(identifier, {"step": 1, "action_type": "CLICK", "action_summary": "打开设置",
                                     "screenshot": str(image)})
        store.finish_task(identifier, {"completed": True, "answer": "已完成"})
        store.save_feedback(identifier, True, "保留评价")
        images[identifier] = image
    config = files / "history_settings.json"
    config.write_text('{"retention_days":0}', encoding="utf-8")
    result = _call(module, tmp_path, "cleanup", protected_task_ids=["still_saving"])
    assert result["ok"]
    assert result["data"]["deleted_screenshots"] == 1
    assert "deleted_task_ids" not in result["data"]
    assert not images["old_done"].exists()
    assert images["still_saving"].exists()
    task = store.get_detail("old_done")
    assert task["task"]["answer"] == "已完成"
    assert task["task"]["feedback"]["comment"] == "保留评价"
    assert task["steps"][0]["action_summary"] == "打开设置"


def test_bridge_partial_image_cleanup_has_readable_error_and_no_task_deletion(tmp_path, monkeypatch):
    module = _bridge()
    monkeypatch.setattr(module.HistoryStore, "cleanup_expired", lambda *args, **kwargs: {
        "ok": False, "deleted_screenshots": 1, "cleaned_task_ids": ["example"],
        "error": "PermissionError private-path", "warnings": []})
    response = _call(module, tmp_path, "cleanup")
    assert not response["ok"]
    assert "文字和评价仍保留" in response["error"]
    assert "private-path" not in response["error"]
    assert response["data"]["deleted_screenshots"] == 1
    assert "deleted_task_ids" not in response["data"]
