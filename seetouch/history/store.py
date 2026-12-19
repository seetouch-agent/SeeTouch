"""SQLite history and safe access to existing run artifacts.

The database is an index and a replay store, not agent memory. Each operation uses
its own SQLite connection so Android callbacks and Python workers can share it.
Deletion has a durable journal: files are quarantined before the database commit,
and an interrupted operation is either restored or finished on the next open.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from ..safety.privacy import CredentialRedactor
from .replay import replay_html


SCHEMA_VERSION = 3
MAX_DELETE_TASKS = 1000
STATUSES = frozenset({
    "RUNNING", "PAUSED", "WAITING_USER", "TAKEOVER", "STOPPED", "COMPLETED",
    "ABORTED", "ERROR", "INTERRUPTED",
})
TERMINAL = frozenset({"STOPPED", "COMPLETED", "ABORTED", "ERROR", "INTERRUPTED"})
_OUTCOME_FIELDS = frozenset({
    "status", "completed", "finished_at", "answer", "source_step", "source_screenshot",
    "answer_source_step", "answer_screenshot", "terminal_reason", "aborted_reason",
    "reason_code", "_history_warnings", "_history_finalized",
})
_ID = re.compile(r"[A-Za-z0-9_-]{1,120}\Z")
_SHOT = re.compile(r"step_?(\d+)(?:_retry_(\d+))?\.(png|jpg|jpeg|webp)\Z", re.I)
_PRIVATE_KEYS = frozenset({
    "prompt", "prompt_text", "raw_output", "reasoning_content", "ui_context",
    "prompttext", "rawoutput", "reasoningcontent", "uicontext", "reasoning",
    "chain_of_thought", "runs_dir", "_history_warnings", "_history_finalized",
})
_STEP_TIMING_KEYS = frozenset({"screenshot", "observation", "reasoning", "safety", "execution", "settle"})
_PROCESS_LOCK = threading.RLock()
_ACTIVE: dict[str, set[str]] = {}


def _without_outcome(record: dict) -> dict:
    """Keep task metadata, never a previous attempt's answer, evidence or failure."""
    return {key: value for key, value in record.items() if key not in _OUTCOME_FIELDS}


def _legacy_summary(result: dict, runner: dict, old: dict) -> dict:
    """Reconcile the Android result, runner summary and previously indexed evidence."""
    finalized = old.get("_history_finalized") and old["status"] != "INTERRUPTED"
    interim = str(result.get("status")).upper() == "INTERRUPTED"
    runner_status = str(runner.get("status") or "").upper()
    if interim and finalized:
        # The interruption predates the final callback. A matching summary
        # may still supply the missing image for that callback.
        if not old.get("answer") or old["answer"] != runner.get("answer"):
            return _without_outcome({**result, **runner})
        result = _without_outcome(result)
    elif interim and (runner_status == "COMPLETED" or not runner_status and runner.get("completed") is True):
        return {**_without_outcome(result), **runner, "status": "COMPLETED"}

    summary = {**result, **runner}
    published = old if finalized and not result.get("answer") else result
    status = str(published.get("status") or "").upper()
    if status in TERMINAL:
        success = status == "COMPLETED"
        if (runner_status == "INTERRUPTED" and status != "INTERRUPTED"
                or success and (runner.get("completed") is False or runner_status not in ("", "COMPLETED"))
                or not success and (runner.get("completed") is True or runner_status == "COMPLETED")):
            # Never attach another attempt's failure, time or image to a published result.
            summary = {**_without_outcome(summary), **published, "completed": success}
        if published.get("finished_at") is not None:
            summary["finished_at"] = published["finished_at"]
    if not published.get("answer"):
        return summary

    # A step without a path can be supplemented by a matching summary. Once
    # a path is known, even an expired one, a later retry must not replace it.
    step = published.get("source_step")
    path = published.get("source_screenshot")
    if not path and finalized and old.get("answer") == published["answer"]:
        saved_step = old.get("source_step") or old.get("answer_source_step")
        if step is None or step == saved_step:
            step = saved_step
            path = old.get("source_screenshot") or old.get("answer_screenshot")
    runner_step = runner.get("answer_source_step") or runner.get("source_step")
    if (step is None and path and published["answer"] == summary.get("answer")
            and path == summary.get("answer_screenshot")):
        step = runner_step
    if path or published["answer"] != summary.get("answer") or (step is not None and step != runner_step):
        summary.update(answer=published["answer"], source_step=step, source_screenshot=path,
                       answer_source_step=step, answer_screenshot=path)
    return summary


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False)


def _loads(value: str | None, default: Any = None) -> Any:
    return json.loads(value) if value else default


def _strict_json(value: str) -> Any:
    def reject_constant(text):
        raise ValueError("Non-finite JSON number: " + text)
    def finite_float(text):
        number = float(text)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number
    try:
        result = json.loads(value, parse_constant=reject_constant, parse_float=finite_float)
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc
    def validate_unicode(item):
        if isinstance(item, str):
            try:
                item.encode("utf-8")
            except UnicodeError as exc:
                raise ValueError("Invalid Unicode string in JSON") from exc
        elif isinstance(item, dict):
            for key, child in item.items():
                validate_unicode(key)
                validate_unicode(child)
        elif isinstance(item, list):
            for child in item:
                validate_unicode(child)
    try:
        validate_unicode(result)
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc
    return result


def _task_id(value: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value) or value == "latest":
        raise ValueError("Invalid task identifier")
    return value


def _number(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _stamp(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        try:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError, OverflowError):
            return default
    if not math.isfinite(result):
        return default
    return result / 1000 if abs(result) >= 100_000_000_000 else result


def _strip_private(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _strip_private(child) for key, child in value.items()
                if str(key).lower() not in _PRIVATE_KEYS}
    if isinstance(value, list):
        return [_strip_private(child) for child in value]
    return value


class HistoryStore:
    def __init__(self, runs_dir: Path | str, results_dir: Path | str | None = None):
        self._raw_runs_dir = Path(os.path.abspath(runs_dir))
        self.runs_dir = self._trusted_root(self._raw_runs_dir)
        self.results_dir = self._trusted_root(results_dir if results_dir is not None else (
            self.runs_dir.parent / "results"))
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._assert_safe(self.runs_dir, self.runs_dir)
        self._assert_safe(self.results_dir, self.results_dir)
        self.db_path = self.runs_dir / ".history.sqlite3"
        self._assert_safe(self.db_path, self.runs_dir)
        self._key = os.path.normcase(str(self.db_path))
        self._redactors: dict[str, CredentialRedactor] = {}
        self._startup_warnings: list[str] = []
        with _PROCESS_LOCK:
            self._migrate()
            self._startup_warnings.extend(self._recover_deletions())

    @staticmethod
    def _trusted_root(value: Path | str) -> Path:
        # Android Context directories may use OS aliases such as /data/user/0.
        # Trust and canonicalize the parent once; never follow the requested
        # artifact root itself, which could be an attacker-created link.
        raw = Path(os.path.abspath(value))
        if raw.is_symlink():
            raise ValueError("Symbolic artifact roots are not allowed")
        return raw.parent.resolve() / raw.name

    @staticmethod
    def _assert_safe(path: Path, root: Path) -> Path:
        """Check lexical containment, resolved containment and every symlink component."""
        path, root = Path(os.path.abspath(path)), Path(os.path.abspath(root))
        try:
            path.relative_to(root)
            path.resolve().relative_to(root)
        except (ValueError, OSError, RuntimeError) as exc:
            raise ValueError("Artifact path escapes its allowed directory") from exc
        # The trusted parent was canonicalized on entry. Inspect the artifact
        # root and its descendants, including Windows junctions on Python 3.10.
        current = path
        while True:
            if current.is_symlink() or (current.exists() and current.resolve() != current):
                raise ValueError("Symbolic links and redirected artifact paths are not allowed")
            if current == root:
                break
            current = current.parent
        return path

    def _run_path(self, task_id: str) -> Path:
        return self._assert_safe(self.runs_dir / _task_id(task_id), self.runs_dir)

    def _result_path(self, name: str) -> Path:
        return self._assert_safe(self.results_dir / name, self.results_dir)

    @contextmanager
    def _connection(self):
        self._assert_safe(self.db_path, self.runs_dir)
        for suffix in ("-wal", "-shm", "-journal"):
            self._assert_safe(Path(str(self.db_path) + suffix), self.runs_dir)
        connection = sqlite3.connect(str(self.db_path), timeout=5.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            with connection:
                yield connection
        finally:
            connection.close()

    def _migrate(self) -> None:
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError("History database was created by a newer application")
            if version < 1:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE tasks (
                        task_id TEXT PRIMARY KEY, instruction TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'RUNNING', started_at REAL NOT NULL,
                        finished_at REAL, search_text TEXT NOT NULL DEFAULT '', data TEXT NOT NULL
                    );
                    CREATE INDEX tasks_started ON tasks(started_at DESC, task_id);
                    CREATE INDEX tasks_status_started ON tasks(status, started_at DESC);
                    CREATE TABLE steps (
                        task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                        step INTEGER NOT NULL, data TEXT NOT NULL,
                        PRIMARY KEY(task_id, step)
                    );
                    CREATE TABLE events (
                        task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                        event_key TEXT NOT NULL, sequence INTEGER NOT NULL, data TEXT NOT NULL,
                        PRIMARY KEY(task_id, event_key), UNIQUE(task_id, sequence)
                    );
                    CREATE TABLE screenshots (
                        task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                        step INTEGER NOT NULL, attempt INTEGER NOT NULL, path TEXT NOT NULL,
                        PRIMARY KEY(task_id, step, attempt)
                    );
                    CREATE TABLE feedback (
                        task_id TEXT PRIMARY KEY REFERENCES tasks(task_id) ON DELETE CASCADE,
                        positive INTEGER NOT NULL, comment TEXT NOT NULL, updated_at REAL NOT NULL
                    );
                    PRAGMA user_version=1;
                    COMMIT;
                """)
            if version < 2:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE legacy_sources (
                        path TEXT PRIMARY KEY, task_id TEXT NOT NULL
                            REFERENCES tasks(task_id) ON DELETE CASCADE, signature TEXT NOT NULL
                    );
                    CREATE INDEX legacy_sources_task ON legacy_sources(task_id);
                    CREATE TABLE import_warnings (
                        task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                        source TEXT NOT NULL, message TEXT NOT NULL,
                        PRIMARY KEY(task_id, source, message)
                    );
                    CREATE TABLE deletion_journal (
                        operation_id TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                        stage TEXT NOT NULL, plan TEXT NOT NULL
                    );
                    PRAGMA user_version=2;
                    COMMIT;
                """)
            if version < 3:
                if "expired_at" not in {row[1] for row in db.execute("PRAGMA table_info(screenshots)")}:
                    db.execute("ALTER TABLE screenshots ADD COLUMN expired_at REAL")
                db.execute("PRAGMA user_version=3")
            # Correct old refusal outcomes without changing unrelated failures
            # or replacing outcomes from later, stale callbacks.
            for row in db.execute("SELECT task_id,data FROM tasks WHERE status IN ('ABORTED','ERROR')").fetchall():
                data = _loads(row[1], {})
                if self._is_user_stop(data):
                    data["status"] = "STOPPED"
                    self._write_task(db, data)

    def _privacy(self, task_id: str, initial: str = "") -> CredentialRedactor:
        redactor = self._redactors.setdefault(task_id, CredentialRedactor(initial))
        redactor.text(initial)
        return redactor

    def _active(self, extra: Iterable[str] = ()) -> set[str]:
        return set(_ACTIVE.get(self._key, set())) | set(extra)

    def _ensure_task(self, db, task_id: str) -> dict:
        row = db.execute("SELECT data FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if row:
            return _loads(row[0], {})
        data = self._normalize_task(task_id, {"started_at": time.time()})
        self._write_task(db, data)
        return data

    @staticmethod
    def _is_user_stop(data: dict) -> bool:
        reason = " ".join(str(data.get(key) or "").lower() for key in (
            "terminal_reason", "aborted_reason", "reason_code"))
        return any(code in reason for code in ("user_stopped", "user_denied", "confirmation_timeout"))

    def _normalize_task(self, task_id: str, source: dict, previous: dict | None = None) -> dict:
        source = {key: value for key, value in source.items()
                  if key not in ("_history_warnings", "_history_finalized")}
        old = dict(previous or {})
        explicit_status = str(source.get("status") or "").upper()
        if explicit_status not in STATUSES:
            reason = str(source.get("terminal_reason") or source.get("aborted_reason") or "")
            if source.get("completed") is True:
                explicit_status = "COMPLETED"
            elif reason:
                explicit_status = "STOPPED" if self._is_user_stop(source) else "ABORTED"
            else:
                explicit_status = str(old.get("status") or "RUNNING")
        if old.get("status") == "INTERRUPTED" and explicit_status == "COMPLETED":
            old = _without_outcome(old)
        data = {**old, **source, "task_id": task_id}
        if explicit_status in {"ABORTED", "ERROR"} and self._is_user_stop(data):
            explicit_status = "STOPPED"
        if old.get("status") in TERMINAL and not (
                (old["status"] == "INTERRUPTED" and explicit_status in TERMINAL - {"INTERRUPTED"}) or
                (old["status"] in {"ABORTED", "ERROR"} and self._is_user_stop(old))):
            explicit_status = old["status"]
        data["status"] = explicit_status
        data["instruction"] = str(data.get("instruction") or "")
        data["started_at"] = _stamp(source.get("started_at"), old.get("started_at", time.time()))
        data["finished_at"] = _stamp(source.get("finished_at"), old.get("finished_at"))
        if explicit_status in TERMINAL and data["finished_at"] is None:
            data["finished_at"] = time.time()
        data["total_steps"] = max(0, int(_number(data.get("total_steps"))))
        data["elapsed_seconds"] = max(0.0, _number(data.get("elapsed_seconds")))
        tokens = source.get("tokens") if isinstance(source.get("tokens"), dict) else {}
        data["input_usage"] = max(0, int(_number(source.get("input_usage", source.get(
            "total_input_tokens", tokens.get("input", old.get("input_usage", 0)))))))
        data["output_usage"] = max(0, int(_number(source.get("output_usage", source.get(
            "total_output_tokens", tokens.get("output", old.get("output_usage", 0)))))))
        for key in ("reason_code", "terminal_reason", "reasoner", "model_id"):
            data.setdefault(key, None)
        data["terminal_reason"] = data.get("terminal_reason") or data.get("aborted_reason")
        data["answer"] = str(data.get("answer") or "")
        # A legacy result may have empty source_* fields alongside a complete
        # runner summary. Keep the path and the step from the same source.
        if not source.get("source_screenshot") and source.get("answer_screenshot"):
            data["source_step"] = source.get("answer_source_step")
            data["source_screenshot"] = source["answer_screenshot"]
        else:
            data["source_step"] = source.get("source_step", source.get("answer_source_step", old.get("source_step")))
            data["source_screenshot"] = source.get("source_screenshot", source.get(
                "answer_screenshot", old.get("source_screenshot")))
        if data.get("source_screenshot"):
            # Recompute any rejection from the old alias during the repair import.
            data.pop("_history_warnings", None)
        for key in ("source_screenshot", "answer_screenshot"):
            if data.get(key):
                try:
                    data[key] = str(self._screenshot_path(task_id, str(data[key])))
                except (ValueError, OSError):
                    data[key] = None
                    data.setdefault("_history_warnings", []).append("Unsafe answer screenshot reference was rejected")
        data.pop("active", None)
        data.pop("feedback", None)
        clean = self._privacy(task_id, data["instruction"]).artifact(data)
        clean["task_id"] = task_id
        return clean

    @staticmethod
    def _write_task(db, data: dict) -> None:
        search = " ".join(str(data.get(key) or "") for key in (
            "task_id", "instruction", "answer", "terminal_reason", "reason_code", "reasoner", "model_id"))
        db.execute("""INSERT INTO tasks(task_id,instruction,status,started_at,finished_at,search_text,data)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(task_id) DO UPDATE SET
            instruction=excluded.instruction,status=excluded.status,started_at=excluded.started_at,
            finished_at=excluded.finished_at,search_text=excluded.search_text,data=excluded.data""",
                   (data["task_id"], data["instruction"], data["status"], data["started_at"],
                    data.get("finished_at"), search, _json(data)))

    def start_task(self, task_id: str, instruction: str, metadata: dict, started_at: float) -> None:
        task_id = _task_id(task_id)
        self._run_path(task_id)
        with _PROCESS_LOCK:
            with self._connection() as db:
                old = self._ensure_task(db, task_id)
                data = self._normalize_task(task_id, {**metadata, "instruction": instruction,
                                                    "started_at": started_at, "status": "RUNNING"}, old)
                self._write_task(db, data)
            if data["status"] not in TERMINAL:
                _ACTIVE.setdefault(self._key, set()).add(task_id)

    def release_task(self, task_id: str) -> None:
        with _PROCESS_LOCK:
            _ACTIVE.get(self._key, set()).discard(_task_id(task_id))

    def set_task_state(self, task_id: str, state: str, reason: str = "") -> None:
        task_id, state = _task_id(task_id), str(state).upper()
        if state not in STATUSES:
            raise ValueError("Unknown history task state")
        with _PROCESS_LOCK, self._connection() as db:
            old = self._ensure_task(db, task_id)
            if old.get("status") in TERMINAL:
                return
            source = {"status": state}
            if reason:
                source["terminal_reason"] = reason
            if state in TERMINAL:
                source["finished_at"] = time.time()
            self._write_task(db, self._normalize_task(task_id, source, old))

    def _screenshot_path(self, task_id: str, value: str) -> Path:
        root = self._run_path(task_id)
        candidate = Path(value)
        if not candidate.parts:
            raise ValueError("Invalid screenshot path")
        if candidate.is_absolute():
            try:
                candidate = self.runs_dir / candidate.relative_to(self._raw_runs_dir)
            except ValueError:
                pass
        if not candidate.is_absolute():
            if len(candidate.parts) == 1:
                candidate = root / candidate
            elif candidate.parts[0] == "screenshots":
                # Portable exports place images below the task's own directory.
                candidate = root / candidate
            elif candidate.parts[0] == task_id:
                candidate = self.runs_dir / candidate
            elif candidate.parts[0] == self.runs_dir.name:
                candidate = self.runs_dir.parent / candidate
            else:
                candidate = Path(os.path.abspath(candidate))
        return self._assert_safe(candidate, root)

    def _save_screenshot(self, db, task_id: str, step: int, attempt: int, path: str) -> None:
        if not 0 <= step <= 2**63 - 1 or not 0 <= attempt <= 2**63 - 1:
            raise ValueError("Screenshot step and attempt are outside the SQLite integer range")
        safe = self._screenshot_path(task_id, path)
        db.execute("""INSERT INTO screenshots(task_id,step,attempt,path,expired_at) VALUES(?,?,?,?,NULL)
            ON CONFLICT(task_id,step,attempt) DO UPDATE SET path=excluded.path,
            expired_at=CASE WHEN ? THEN NULL ELSE screenshots.expired_at END""",
                   (task_id, step, attempt, str(safe), safe.is_file()))

    def add_screenshot(self, task_id: str, step: int, attempt: int, path: str) -> None:
        task_id = _task_id(task_id)
        with _PROCESS_LOCK, self._connection() as db:
            self._ensure_task(db, task_id)
            self._save_screenshot(db, task_id, int(step), int(attempt), path)

    def _save_event(self, db, task_id: str, event: dict) -> None:
        event = self._privacy(task_id).artifact(dict(event))
        canonical = {key: value for key, value in event.items() if key not in ("event_id", "sequence")}
        key = "id:" + str(event["event_id"]) if event.get("event_id") else (
            "hash:" + hashlib.sha256(_json(canonical).encode("utf-8")).hexdigest())
        existing = db.execute("SELECT sequence FROM events WHERE task_id=? AND event_key=?",
                              (task_id, key)).fetchone()
        sequence = existing[0] if existing else db.execute(
            "SELECT COALESCE(MAX(sequence),0)+1 FROM events WHERE task_id=?", (task_id,)).fetchone()[0]
        event["event_id"], event["sequence"] = event.get("event_id") or key[5:], sequence
        if "timestamp" in event:
            event["timestamp"] = _stamp(event["timestamp"])
        db.execute("""INSERT INTO events(task_id,event_key,sequence,data) VALUES(?,?,?,?)
            ON CONFLICT(task_id,event_key) DO UPDATE SET data=excluded.data""",
                   (task_id, key, sequence, _json(event)))

    def save_interaction(self, task_id: str, event: dict) -> None:
        task_id = _task_id(task_id)
        with _PROCESS_LOCK, self._connection() as db:
            old = self._ensure_task(db, task_id)
            self._save_event(db, task_id, event)
            # The event and its state belong to one transaction. Separate
            # connections doubled disk synchronization for every callback.
            state = {
                "paused": "PAUSED", "running": "RUNNING", "waiting_user": "WAITING_USER",
                "takeover_start": "TAKEOVER", "stopped": "STOPPED", "user_stopped": "STOPPED",
            }.get(event.get("type"))
            if state and state != old.get("status") and old.get("status") not in TERMINAL:
                update = {"status": state}
                if state in TERMINAL:
                    update.update(terminal_reason=event.get("reason") or "user_stopped",
                                  finished_at=_stamp(event.get("timestamp"), time.time()))
                elif event.get("reason"):
                    update["state_reason"] = event["reason"]
                self._write_task(db, self._normalize_task(task_id, update, old))

    def _save_step(self, db, task_id: str, record: dict, warnings: list[str] | None = None) -> None:
        record = self._privacy(task_id).artifact(dict(record))
        step = record.get("step")
        if isinstance(step, bool) or not isinstance(step, int) or not 0 <= step <= 2**63 - 1:
            raise ValueError("Step record requires a nonnegative integer step")
        for event in record.pop("interactions", []) or []:
            if isinstance(event, dict):
                self._save_event(db, task_id, event)
        if record.get("screenshot"):
            try:
                shot = self._screenshot_path(task_id, str(record["screenshot"]))
                match = _SHOT.fullmatch(shot.name)
                attempt = int(match.group(2) or 0) if match else 0
                self._save_screenshot(db, task_id, step, attempt, str(shot))
                record["screenshot"] = str(shot)
            except ValueError as exc:
                if warnings is None:
                    raise
                warnings.append(f"step {step}: unsafe screenshot reference: {exc}")
                record["screenshot"] = None
        if "timestamp" in record:
            record["timestamp"] = _stamp(record["timestamp"])
        db.execute("""INSERT INTO steps(task_id,step,data) VALUES(?,?,?)
            ON CONFLICT(task_id,step) DO UPDATE SET data=excluded.data""",
                   (task_id, step, _json(record)))

    def _refresh_statistics(self, db, task_id: str) -> None:
        data = self._ensure_task(db, task_id)
        rows = db.execute("SELECT data FROM steps WHERE task_id=?", (task_id,)).fetchall()
        inputs = outputs = 0
        for row in rows:
            usage = _loads(row[0], {}).get("usage") or {}
            if isinstance(usage, dict):
                inputs += max(0, int(_number(usage.get("input_tokens"))))
                outputs += max(0, int(_number(usage.get("output_tokens"))))
        data["total_steps"] = max(data.get("total_steps", 0), len(rows))
        data["input_usage"] = max(data.get("input_usage", 0), inputs)
        data["output_usage"] = max(data.get("output_usage", 0), outputs)
        self._write_task(db, data)

    def save_step(self, task_id: str, record: dict) -> None:
        task_id = _task_id(task_id)
        with _PROCESS_LOCK, self._connection() as db:
            self._ensure_task(db, task_id)
            self._save_step(db, task_id, record)
            self._refresh_statistics(db, task_id)

    def finish_task(self, task_id: str, summary: dict) -> None:
        task_id = _task_id(task_id)
        with _PROCESS_LOCK, self._connection() as db:
            old = self._ensure_task(db, task_id)
            data = self._normalize_task(task_id, summary, old)
            if data["status"] not in TERMINAL:
                data["status"] = "COMPLETED" if summary.get("completed") else "ABORTED"
            resumed = old.get("status") == "INTERRUPTED" and data["status"] == "COMPLETED"
            if old.get("_history_finalized") and not resumed:
                # A duplicate finalization may fill missing metadata, but cannot
                # replace an already published outcome with a later stale result.
                # The runner's evidence aliases belong to its own answer, too.
                data = self._normalize_task(task_id, {**_without_outcome(summary), **old}, old)
            data["_history_finalized"] = True
            data["finished_at"] = data.get("finished_at") or time.time()
            self._write_task(db, data)
            self._refresh_statistics(db, task_id)
        self.release_task(task_id)

    def _task_view(self, db, row) -> dict:
        data = _loads(row["data"], {})
        data.pop("_history_finalized", None)
        vote = db.execute("SELECT positive,comment,updated_at FROM feedback WHERE task_id=?",
                          (data["task_id"],)).fetchone()
        data["feedback"] = {"positive": bool(vote[0]), "comment": vote[1], "updated_at": vote[2]} if vote else None
        data["active"] = data["task_id"] in self._active()
        data["apps"] = self._task_apps(db, data["task_id"])
        clean = self._privacy(data["task_id"], data.get("instruction", "")).artifact(data)
        clean["task_id"] = data["task_id"]
        return clean

    @staticmethod
    def _task_apps(db, task_id: str) -> list[str]:
        """Only use observed labels/packages and explicit OPEN targets, never guess from prose."""
        names: set[str] = set()
        def add(value):
            if isinstance(value, str) and value.strip():
                names.add(value.strip()[:200])
        for row in db.execute("SELECT data FROM steps WHERE task_id=?", (task_id,)):
            step = _loads(row[0], {})
            add(step.get("app"))
            if str(step.get("action_type") or "").upper() in {"OPEN", "OPEN_APP"}:
                parameters = step.get("parameters") or {}
                if isinstance(parameters, dict):
                    for key in ("app", "app_name", "package"):
                        add(parameters.get(key))
        for row in db.execute("SELECT data FROM events WHERE task_id=?", (task_id,)):
            event = _loads(row[0], {})
            if event.get("type") == "app_switch":
                for key in ("from", "to", "from_label", "to_label"):
                    add(event.get(key))
        return sorted(names, key=str.casefold)

    def _warnings(self, db, task_id: str | None = None) -> list[str]:
        query, args = "SELECT task_id,message FROM import_warnings", ()
        if task_id is not None:
            query, args = query + " WHERE task_id=?", (task_id,)
        return list(self._startup_warnings) + [f"{row[0]}: {row[1]}" for row in db.execute(query, args)]

    def list_tasks(self, query: str = "", status: str = "", started_after=None,
                   started_before=None, offset: int = 0, limit: int = 30, app: str = "") -> dict:
        if not isinstance(app, str):
            raise ValueError("Invalid application filter")
        offset, limit = max(0, int(offset)), min(500, max(1, int(limit)))
        conditions, values = [], []
        if query:
            conditions.append("search_text LIKE ? ESCAPE '\\'")
            values.append("%" + str(query).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if status:
            status = str(status).upper()
            if status not in STATUSES:
                raise ValueError("Unknown history task state")
            conditions.append("status=?")
            values.append(status)
        for value, operator in ((started_after, ">="), (started_before, "<=")):
            if value is not None:
                timestamp = _stamp(value)
                if timestamp is None:
                    raise ValueError("Invalid history date filter")
                conditions.append("started_at" + operator + "?")
                values.append(timestamp)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with _PROCESS_LOCK, self._connection() as db:
            if app.strip():
                rows = db.execute("SELECT * FROM tasks" + where +
                                  " ORDER BY started_at DESC,task_id DESC", values).fetchall()
                matching = [self._task_view(db, row) for row in rows]
                needle = app.strip().casefold()
                matching = [task for task in matching if any(needle in name.casefold() for name in task["apps"])]
                total, tasks = len(matching), matching[offset:offset+limit]
            else:
                total = db.execute("SELECT COUNT(*) FROM tasks" + where, values).fetchone()[0]
                rows = db.execute("SELECT * FROM tasks" + where +
                                  " ORDER BY started_at DESC,task_id DESC LIMIT ? OFFSET ?",
                                  [*values, limit, offset]).fetchall()
                tasks = [self._task_view(db, row) for row in rows]
            return {"tasks": tasks, "total": total,
                    "offset": offset, "limit": limit, "warnings": self._warnings(db)}

    def get_detail(self, task_id: str) -> dict:
        task_id = _task_id(task_id)
        with _PROCESS_LOCK, self._connection() as db:
            row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            if not row:
                return {"task": None, "steps": [], "events": [], "screenshots": [],
                        "warnings": ["Task not found"]}
            warnings = self._warnings(db, task_id)
            task = self._task_view(db, row)
            rejected_source = task.pop("_history_warnings", [])
            warnings.extend(rejected_source)
            steps = [_loads(row[0], {}) for row in db.execute(
                "SELECT data FROM steps WHERE task_id=? ORDER BY step", (task_id,))]
            events = [_loads(row[0], {}) for row in db.execute(
                "SELECT data FROM events WHERE task_id=? ORDER BY sequence", (task_id,))]
            screenshots = []
            for shot in db.execute("SELECT step,attempt,path,expired_at FROM screenshots WHERE task_id=? ORDER BY step,attempt", (task_id,)):
                item = {"step": shot[0], "attempt": shot[1], "path": shot[2], "missing": False,
                        "expired": shot[3] is not None, "expired_at": shot[3]}
                try:
                    safe = self._screenshot_path(task_id, shot[2])
                    item["missing"] = not safe.is_file()
                    if item["missing"]:
                        warnings.append(("截图已过保留期：" if item["expired"] else "Missing screenshot: ") + safe.name)
                except ValueError:
                    item["path"], item["missing"] = None, True
                    warnings.append("Unsafe screenshot path was rejected")
                screenshots.append(item)
            for step in steps:
                if step.get("screenshot"):
                    try:
                        safe = self._screenshot_path(task_id, str(step["screenshot"]))
                        step["screenshot"] = str(safe)
                        if not safe.is_file():
                            warnings.append(f"Missing screenshot: {safe.name}")
                    except ValueError:
                        step["screenshot"] = None
                        warnings.append("Unsafe screenshot reference was rejected")
            # Repair legacy rows on read, including those already indexed
            # before the result writer began omitting null placeholders.
            if task.get("source_step") is None:
                task["source_step"] = task.get("answer_source_step")
            source_step = task.get("source_step")
            reference = task.get("source_screenshot")
            # An older index can still have an explicit runner reference even
            # when the Android source fields are null. Never infer another
            # retry from the trace in that case, even if the original is gone.
            if not reference and not rejected_source:
                reference = task.get("answer_screenshot")
            if (task.get("answer") and not reference and not rejected_source
                    and type(source_step) is int and source_step > 0):
                recorded = next((s.get("screenshot") for s in steps if s.get("step") == source_step), None)
                if recorded and any(shot["step"] == source_step and shot["path"] == recorded
                                    and not shot["missing"] and not shot["expired"] for shot in screenshots):
                    reference = recorded
            # An explicit source must not fall back to a different retry when
            # the original has expired or been removed. Keep step paths for
            # replay diagnostics, but only expose a working answer image link.
            task["source_screenshot"] = None
            if reference:
                try:
                    image = self._screenshot_path(task_id, str(reference))
                    match = _SHOT.fullmatch(image.name)
                    if image.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                        warnings.append("Unsupported answer screenshot format")
                    elif match and source_step is not None and int(match[1]) != source_step:
                        warnings.append("Answer screenshot does not match the source step")
                    elif any(shot["path"] == str(image) and shot["expired"] for shot in screenshots):
                        warnings.append("截图已过保留期：" + image.name)
                    elif not image.is_file():
                        warnings.append(f"Missing screenshot: {image.name}")
                    else:
                        task["source_screenshot"] = str(image)
                except (ValueError, OSError):
                    warnings.append("Unsafe screenshot reference was rejected")
            if "answer_screenshot" in task:
                task["answer_screenshot"] = task["source_screenshot"]
            if "answer_source_step" in task:
                task["answer_source_step"] = source_step
            payload = {"task": task, "steps": steps, "events": events,
                       "screenshots": screenshots, "warnings": list(dict.fromkeys(warnings))}
            clean = self._privacy(task_id, task.get("instruction", "")).artifact(payload)
            clean["task"]["task_id"] = task_id
            return clean

    @staticmethod
    def _atomic_bytes(target: Path, content: bytes) -> None:
        temporary = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(str(temporary), str(target))
        finally:
            if temporary.exists():
                temporary.unlink()

    def save_feedback(self, task_id: str, positive: bool, comment: str) -> dict:
        task_id = _task_id(task_id)
        if not isinstance(positive, bool):
            raise ValueError("Feedback vote must be a boolean")
        with _PROCESS_LOCK, self._connection() as db:
            if not db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone():
                return {"ok": False, "error": "Task not found", "warnings": []}
            db.execute("BEGIN IMMEDIATE")
            feedback = self._privacy(task_id).artifact({"task_id": task_id, "positive": positive,
                "comment": str(comment)[:4000], "updated_at": time.time()})
            self.results_dir.mkdir(parents=True, exist_ok=True)
            target = self._result_path(task_id + "_feedback.json")
            if target.exists() and self._legacy_identity(target) != (task_id, "feedback"):
                return {"ok": False, "error": "Legacy feedback path belongs to another task result", "warnings": []}
            previous = target.read_bytes() if target.exists() else None
            # The legacy Kotlin store expects milliseconds; the SQLite API uses seconds.
            legacy = {**feedback, "updated_at": round(feedback["updated_at"] * 1000)}
            self._atomic_bytes(target, _json(legacy).encode("utf-8"))
            try:
                db.execute("""INSERT INTO feedback(task_id,positive,comment,updated_at) VALUES(?,?,?,?)
                    ON CONFLICT(task_id) DO UPDATE SET positive=excluded.positive,
                    comment=excluded.comment,updated_at=excluded.updated_at""",
                           (task_id, positive, feedback["comment"], feedback["updated_at"]))
                db.commit()
            except Exception:
                db.rollback()
                if previous is None:
                    target.unlink()
                else:
                    self._atomic_bytes(target, previous)
                raise
            return {"ok": True, "feedback": {key: value for key, value in feedback.items()
                                             if key != "task_id"}, "warnings": []}

    def _read_source(self, path: Path, jsonl: bool, warnings: list[str]) -> Any:
        try:
            self._assert_safe(path, self.runs_dir if path.is_relative_to(self.runs_dir) else self.results_dir)
            if jsonl:
                records = []
                for index, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                    if not line.strip():
                        continue
                    try:
                        value = _strict_json(line)
                        if not isinstance(value, dict):
                            raise ValueError("record is not an object")
                        records.append(value)
                    except (ValueError, TypeError) as exc:
                        warnings.append(f"{path.name}:{index}: damaged JSON record ({exc})")
                return records
            value = _strict_json(path.read_text(encoding="utf-8-sig"))
            if not isinstance(value, dict):
                raise ValueError("record is not an object")
            return value
        except (OSError, ValueError, UnicodeError) as exc:
            warnings.append(f"{path.name}: could not read artifact ({exc})")
            return [] if jsonl else {}

    def _signature(self, path: Path) -> str:
        root = self.runs_dir if path.is_relative_to(self.runs_dir) else self.results_dir
        self._assert_safe(path, root)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Artifact is not a regular file")
        if _SHOT.fullmatch(path.name):
            return f"image:{info.st_mtime_ns}:{info.st_size}"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        # Invalidate the old import once on devices where the Android Context
        # supplied an alias. Its cached rows can contain rejected image paths.
        prefix = "context-alias-v2:" if self._raw_runs_dir != self.runs_dir else ""
        if path.name == "summary.json":
            # Repair legacy merges that paired different answers and images.
            prefix += "answer-v3:"
        return f"{prefix}{info.st_mtime_ns}:{info.st_size}:{digest}"

    def _legacy_identity(self, path: Path) -> tuple[str, str]:
        name = path.stem
        task_id, kind = (name[:-9], "feedback") if name.endswith("_feedback") else (name, "result")
        self._assert_safe(path, self.results_dir)
        if kind == "feedback":
            try:
                content = _strict_json(path.read_text(encoding="utf-8-sig"))
                if isinstance(content, dict) and (content.get("task_id") == name or
                        ("positive" not in content and any(
                            key in content for key in ("status", "completed", "total_steps")))):
                    task_id, kind = name, "result"
            except (OSError, ValueError, UnicodeError):
                pass
        return task_id, kind

    def sync_legacy(self, protected_task_ids: Iterable[str] = (), recover_interrupted: bool = False) -> dict:
        """Incrementally import all legacy sources; malformed lines never hide valid later lines."""
        protected_task_ids = frozenset(protected_task_ids)
        warnings, imported, unchanged = [], [], []
        with _PROCESS_LOCK:
            warnings.extend(self._recover_deletions())
            candidates: dict[str, set[Path]] = {}
            result_kinds: dict[Path, str] = {}
            for folder in self.runs_dir.iterdir():
                if folder.name.startswith(".") or not folder.is_dir():
                    continue
                try:
                    task_id = _task_id(folder.name)
                    self._run_path(task_id)
                    paths = {folder / name for name in ("trace.jsonl", "interactions.jsonl", "summary.json")
                             if (folder / name).exists() or (folder / name).is_symlink()}
                    paths.update(path for path in folder.iterdir() if _SHOT.fullmatch(path.name))
                    candidates.setdefault(task_id, set()).update(paths)
                except (ValueError, OSError) as exc:
                    warnings.append(f"{folder.name}: unsafe/unreadable task directory ({exc})")
            if self.results_dir.exists():
                self._assert_safe(self.results_dir, self.results_dir)
                for path in self.results_dir.glob("*.json"):
                    if path.name == "latest.json":
                        continue
                    try:
                        # Task IDs may legitimately end in "_feedback". Infer
                        # the collision from matching content, never redirect a
                        # file to a different ID supplied by untrusted JSON.
                        task_id, kind = self._legacy_identity(path)
                        candidates.setdefault(_task_id(task_id), set()).add(path)
                        result_kinds[path] = kind
                    except (ValueError, OSError) as exc:
                        warnings.append(f"{path.name}: invalid task artifact ({exc})")
            for task_id, paths in sorted(candidates.items()):
                if task_id in self._active(protected_task_ids):
                    continue
                try:
                    signatures = {str(path): self._signature(path) for path in sorted(paths)}
                except (ValueError, OSError) as exc:
                    warnings.append(f"{task_id}: unsafe/unreadable artifact ({exc})")
                    continue
                with self._connection() as db:
                    saved = {row[0]: row[1] for row in db.execute(
                        "SELECT path,signature FROM legacy_sources WHERE task_id=?", (task_id,))}
                    exists = db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                if exists and signatures == saved:
                    unchanged.append(task_id)
                    continue
                local_warnings: list[str] = []
                payload: dict[str, Any] = {"trace": [], "interactions": [], "summary": {}, "result": {}, "feedback": {}}
                for path in sorted(paths):
                    if _SHOT.fullmatch(path.name):
                        continue
                    key = {"trace.jsonl": "trace", "interactions.jsonl": "interactions", "summary.json": "summary"}.get(path.name)
                    if key is None:
                        key = result_kinds[path]
                    payload[key] = self._read_source(path, key in ("trace", "interactions"), local_warnings)
                if not payload["summary"] and not payload["result"]:
                    local_warnings.append("Task summary is missing or damaged; outcome is unavailable")
                # Discover credentials across the complete run before persisting any field.
                payload = self._privacy(task_id).artifact(payload)
                with self._connection() as db:
                    old = self._ensure_task(db, task_id)
                    result, runner = payload["result"], payload["summary"]
                    summary = _legacy_summary(result, runner, old)
                    summary.pop("task_id", None)
                    timestamps = [_stamp(item.get("timestamp")) for item in payload["trace"] + payload["interactions"]]
                    timestamps = [value for value in timestamps if value is not None]
                    if not summary.get("started_at") and old.get("_history_finalized"):
                        summary["started_at"] = old.get("started_at")
                    if not summary.get("started_at"):
                        end = _stamp(summary.get("finished_at"))
                        summary["started_at"] = min(timestamps) if timestamps else (
                            end - max(0, _number(summary.get("elapsed_seconds"))) if end is not None else
                            self._run_path(task_id).stat().st_mtime if self._run_path(task_id).exists() else
                            min((path.stat().st_mtime for path in paths), default=time.time()))
                    if not summary.get("instruction"):
                        summary["instruction"] = old.get("instruction", "")
                    for record in payload["trace"]:
                        for key in ("reasoner", "model_id"):
                            if record.get(key) and not summary.get(key):
                                summary[key] = record[key]
                    normalized = self._normalize_task(task_id, summary, old)
                    if (payload["summary"] or payload["result"]) and normalized["status"] in TERMINAL:
                        normalized["_history_finalized"] = True
                    self._write_task(db, normalized)
                    # Standalone events are chronological even when the process died
                    # before appending the next trace record.
                    combined_events = list(payload["interactions"])
                    for record in payload["trace"]:
                        interactions = record.get("interactions")
                        if isinstance(interactions, list):
                            combined_events.extend(event for event in interactions if isinstance(event, dict))
                    combined_events.sort(key=lambda event: _stamp(event.get("timestamp"), float("inf")))
                    for event in combined_events:
                        self._save_event(db, task_id, event)
                    for record in payload["trace"]:
                        try:
                            self._save_step(db, task_id, record, local_warnings)
                        except (ValueError, TypeError) as exc:
                            local_warnings.append(f"trace.jsonl: invalid step ({exc})")
                    for path in sorted(paths):
                        match = _SHOT.fullmatch(path.name)
                        if match:
                            try:
                                self._save_screenshot(db, task_id, int(match[1]), int(match[2] or 0), str(path))
                            except ValueError as exc:
                                local_warnings.append(f"{path.name}: invalid screenshot ({exc})")
                    vote = payload["feedback"]
                    if isinstance(vote.get("positive"), bool):
                        updated = _stamp(vote.get("updated_at"), 0.0)
                        db.execute("""INSERT INTO feedback(task_id,positive,comment,updated_at) VALUES(?,?,?,?)
                            ON CONFLICT(task_id) DO UPDATE SET positive=excluded.positive,
                            comment=excluded.comment,updated_at=excluded.updated_at
                            WHERE excluded.updated_at>=feedback.updated_at""",
                                   (task_id, vote["positive"], str(vote.get("comment") or "")[:4000], updated))
                    self._refresh_statistics(db, task_id)
                    db.execute("DELETE FROM legacy_sources WHERE task_id=?", (task_id,))
                    db.executemany("INSERT INTO legacy_sources(path,task_id,signature) VALUES(?,?,?)",
                                   [(path, task_id, signature) for path, signature in signatures.items()])
                    db.execute("DELETE FROM import_warnings WHERE task_id=?", (task_id,))
                    db.executemany("INSERT OR IGNORE INTO import_warnings(task_id,source,message) VALUES(?,?,?)",
                                   [(task_id, "legacy", message) for message in local_warnings])
                imported.append(task_id)
            if recover_interrupted:
                with self._connection() as db:
                    for row in db.execute("SELECT task_id,data FROM tasks WHERE status NOT IN ('STOPPED','COMPLETED','ABORTED','ERROR','INTERRUPTED')").fetchall():
                        if row[0] in self._active(protected_task_ids):
                            continue
                        old = _loads(row[1], {})
                        self._write_task(db, self._normalize_task(row[0], {
                            "status": "INTERRUPTED", "terminal_reason": "process_interrupted",
                            "reason_code": "process_interrupted", "finished_at": time.time()}, old))
            with self._connection() as db:
                warnings.extend(self._warnings(db))
        return {"ok": True, "imported": len(imported), "imported_task_ids": imported,
                "unchanged": len(unchanged), "warnings": list(dict.fromkeys(warnings))}

    def _validate_tree(self, path: Path, root: Path) -> None:
        self._assert_safe(path, root)
        if not path.exists():
            return
        if not path.is_dir():
            if not path.is_file():
                raise ValueError("Artifact is not a regular file")
            return
        for directory, folders, files in os.walk(path, followlinks=False):
            for name in folders + files:
                self._assert_safe(Path(directory) / name, root)

    def _journal_plan(self, operation_id: str, plan: list[dict]) -> list[dict]:
        if not re.fullmatch(r"[0-9a-f]{32}", operation_id):
            raise ValueError("Invalid deletion journal identifier")
        trash = self.runs_dir / ".history-trash" / operation_id
        self._assert_safe(trash, self.runs_dir)
        for item in plan:
            source, destination = Path(item["source"]), Path(item["destination"])
            root = self.runs_dir if item["kind"] == "run" else self.results_dir
            self._assert_safe(source, root)
            self._assert_safe(destination, trash)
            self._validate_tree(destination, trash)
        return plan

    def _restore_plan(self, operation_id: str, plan: list[dict]) -> list[str]:
        errors = []
        for item in reversed(self._journal_plan(operation_id, plan)):
            source, destination = Path(item["source"]), Path(item["destination"])
            if destination.exists():
                try:
                    if source.exists():
                        raise OSError("Both original and quarantined artifacts exist")
                    source.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(str(destination), str(source))
                except OSError as exc:
                    errors.append(f"Could not restore {source.name}: {exc}")
        return errors

    def _purge_operation(self, operation_id: str) -> None:
        trash = self.runs_dir / ".history-trash" / operation_id
        self._validate_tree(trash, self.runs_dir)
        if trash.exists():
            shutil.rmtree(trash)

    def _recover_deletions(self) -> list[str]:
        warnings = []
        with self._connection() as db:
            pending = db.execute("SELECT * FROM deletion_journal").fetchall()
        for row in pending:
            try:
                plan = self._journal_plan(row["operation_id"], _loads(row["plan"], []))
                if row["stage"] == "staging":
                    errors = self._restore_plan(row["operation_id"], plan)
                    if errors:
                        warnings.extend(errors)
                        continue
                elif row["stage"] != "committed":
                    raise ValueError("Unknown deletion journal stage")
                self._purge_operation(row["operation_id"])
                with self._connection() as db:
                    db.execute("DELETE FROM deletion_journal WHERE operation_id=?", (row["operation_id"],))
            except (ValueError, OSError, sqlite3.Error) as exc:
                warnings.append(f"Pending deletion for {row['task_id']} needs recovery: {exc}")
        return warnings

    def delete_task(self, task_id: str, protected_task_ids: Iterable[str] = ()) -> dict:
        task_id = _task_id(task_id)
        protected_task_ids = frozenset(protected_task_ids)
        warnings: list[str] = []
        with _PROCESS_LOCK:
            if task_id in self._active(protected_task_ids):
                return {"ok": False, "deleted_task_ids": [], "error": "Task is active", "warnings": []}
            warnings.extend(self._recover_deletions())
            with self._connection() as db:
                if db.execute("SELECT 1 FROM deletion_journal WHERE task_id=?", (task_id,)).fetchone():
                    return {"ok": False, "deleted_task_ids": [], "error": "Task has a pending deletion recovery", "warnings": warnings}
                exists = db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            if not exists:
                return {"ok": False, "deleted_task_ids": [], "error": "Task not found", "warnings": warnings}
            operation_id = uuid.uuid4().hex
            trash = self.runs_dir / ".history-trash" / operation_id
            plan: list[dict] = []
            try:
                sources = [(self._run_path(task_id), "run")]
                for name, kind in ((task_id + ".json", "result"), (task_id + "_feedback.json", "feedback")):
                    legacy = self._result_path(name)
                    if not legacy.exists() or self._legacy_identity(legacy) == (task_id, kind):
                        sources.append((legacy, kind))
                    else:
                        warnings.append(f"{name} belongs to another task and was preserved")
                latest = self._result_path("latest.json")
                if latest.exists():
                    try:
                        if json.loads(latest.read_text(encoding="utf-8")).get("task_id") == task_id:
                            sources.append((latest, "latest"))
                    except (ValueError, OSError, AttributeError) as exc:
                        warnings.append(f"latest.json was preserved because it could not be read: {exc}")
                for index, (source, kind) in enumerate(sources):
                    self._validate_tree(source, self.runs_dir if kind == "run" else self.results_dir)
                    if source.exists():
                        plan.append({"source": str(source), "destination": str(trash / f"{index}_{source.name}"), "kind": kind})
                self._journal_plan(operation_id, plan)
                with self._connection() as db:
                    db.execute("INSERT INTO deletion_journal(operation_id,task_id,stage,plan) VALUES(?,?,'staging',?)",
                               (operation_id, task_id, _json(plan)))
                trash.mkdir(parents=True, exist_ok=False)
                for item in plan:
                    source = Path(item["source"])
                    if item["kind"] == "latest" and json.loads(source.read_text(encoding="utf-8")).get("task_id") != task_id:
                        raise OSError("Latest task changed during deletion; retry safely")
                    os.replace(str(source), item["destination"])
                with self._connection() as db:
                    db.execute("DELETE FROM tasks WHERE task_id=?", (task_id,))
                    db.execute("UPDATE deletion_journal SET stage='committed' WHERE operation_id=?", (operation_id,))
            except (ValueError, OSError, sqlite3.Error) as exc:
                try:
                    errors = self._restore_plan(operation_id, plan)
                    warnings.extend(errors)
                    if not errors:
                        self._purge_operation(operation_id)
                        with self._connection() as db:
                            db.execute("DELETE FROM deletion_journal WHERE operation_id=?", (operation_id,))
                except (ValueError, OSError, sqlite3.Error) as restore_error:
                    warnings.append(f"Deletion recovery remains pending: {restore_error}")
                return {"ok": False, "deleted_task_ids": [], "error": str(exc), "warnings": warnings}
            try:
                self._purge_operation(operation_id)
                with self._connection() as db:
                    db.execute("DELETE FROM deletion_journal WHERE operation_id=?", (operation_id,))
            except (ValueError, OSError, sqlite3.Error) as exc:
                warnings.append(f"Task was removed; quarantined files await recovery: {exc}")
                return {"ok": False, "deleted": True, "cleanup_pending": True,
                        "deleted_task_ids": [task_id], "error": str(exc), "warnings": warnings}
            self._redactors.pop(task_id, None)
            return {"ok": True, "deleted_task_ids": [task_id], "warnings": warnings}

    def delete_tasks(self, task_ids: list[str] | None = None, *, scope: str | None = None,
                     protected_task_ids: Iterable[str] = ()) -> dict:
        """Delete explicit tasks, or a frozen snapshot of all current history.

        All request identifiers are checked before the first deletion. Each
        eligible task then uses the existing journalled single-task operation,
        so one locked or invalid artifact does not undo other completed tasks.
        Active, nonterminal and pending-save tasks are reported as skipped.
        """
        if scope is not None:
            if scope != "all" or task_ids is not None:
                raise ValueError("Expected task identifiers or scope=all, not both")
        elif not isinstance(task_ids, list) or not 1 <= len(task_ids) <= MAX_DELETE_TASKS:
            raise ValueError(f"Expected 1 to {MAX_DELETE_TASKS} task identifiers")
        if isinstance(protected_task_ids, (str, bytes)):
            raise ValueError("Invalid protected task identifiers")
        protected = frozenset(_task_id(value) for value in protected_task_ids)
        selected = list(dict.fromkeys(_task_id(value) for value in task_ids)) if task_ids is not None else None
        deleted, skipped, failures, warnings, pending = [], [], [], [], []
        with _PROCESS_LOCK:
            with self._connection() as db:
                if scope == "all":
                    selected = [_task_id(row[0]) for row in db.execute(
                        "SELECT task_id FROM tasks ORDER BY started_at DESC,task_id DESC"
                    ).fetchall()]
            # A new task created later cannot enter this request's target set.
            frozen = tuple(selected or ())
            for task_id in frozen:
                try:
                    with self._connection() as db:
                        row = db.execute("SELECT status FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                except (ValueError, OSError, sqlite3.Error):
                    failures.append({"task_id": task_id, "reason": "delete_failed"})
                    continue
                if task_id in self._active(protected) or (row and row[0] not in TERMINAL):
                    skipped.append(task_id)
                    continue
                if not row:
                    failures.append({"task_id": task_id, "reason": "not_found"})
                    continue
                try:
                    result = self.delete_task(task_id, protected_task_ids=protected)
                except (ValueError, OSError, sqlite3.Error):
                    failures.append({"task_id": task_id, "reason": "delete_failed"})
                    continue
                warnings.extend(result.get("warnings", []))
                if task_id in result.get("deleted_task_ids", []):
                    deleted.append(task_id)
                    if result.get("cleanup_pending"):
                        pending.append(task_id)
                elif not result.get("ok", False):
                    failures.append({"task_id": task_id, "reason": "delete_failed"})
            # A subsequent single-item operation can finish an earlier item's
            # quarantine cleanup. Report only journals still pending now.
            try:
                with self._connection() as db:
                    pending_ids = {row[0] for row in db.execute(
                        "SELECT task_id FROM deletion_journal WHERE stage='committed'"
                    ).fetchall()}
                pending = [task_id for task_id in deleted if task_id in pending_ids]
            except (ValueError, OSError, sqlite3.Error):
                # Preserve known committed outcomes even if the database becomes
                # unavailable after one task has already been removed.
                warnings.append("Deletion recovery status could not be refreshed")
        return {
            "ok": not failures and not pending,
            "requested_count": len(frozen),
            "deleted_task_ids": deleted,
            "skipped_task_ids": skipped,
            "failed_task_ids": [failure["task_id"] for failure in failures],
            "failures": failures,
            "cleanup_pending_task_ids": pending,
            "warnings": list(dict.fromkeys(warnings)),
        }

    def cleanup_expired(self, days: int, protected_task_ids: Iterable[str] = ()) -> dict:
        """Expire image files by their capture mtime; task text is never removed.

        The index keeps each image path and expired_at so replay can distinguish
        expected expiry from a damaged or unexpectedly missing file.
        """
        protected_task_ids = frozenset(protected_task_ids)
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 30:
            raise ValueError("Screenshot retention must be 1 to 30 days (or 0 to skip cleanup)")
        if days == 0:
            return {"ok": True, "deleted_screenshots": 0, "cleaned_task_ids": [],
                    "skipped_task_ids": [], "warnings": []}
        cutoff = time.time() - days * 86400
        deleted, cleaned, skipped, warnings, failures = 0, set(), set(), [], []
        with _PROCESS_LOCK, self._connection() as db:
            active = self._active(protected_task_ids)
            existing_tasks = {row[0] for row in db.execute("SELECT task_id FROM tasks")}
            skipped.update(active & existing_tasks)
            candidates = db.execute("SELECT DISTINCT task_id,path FROM screenshots").fetchall()
            for task_id, stored_path in candidates:
                if task_id in active:
                    continue
                try:
                    path = self._screenshot_path(task_id, stored_path)
                    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                        raise ValueError("Unsupported screenshot file type")
                    if not path.exists():
                        continue
                    before = path.stat(follow_symlinks=False)
                    if not stat.S_ISREG(before.st_mode):
                        raise ValueError("Screenshot is not a regular file")
                    if before.st_mtime >= cutoff:
                        continue
                    self._assert_safe(path, self._run_path(task_id))
                    latest = path.stat(follow_symlinks=False)
                    if ((latest.st_dev, latest.st_ino, latest.st_mtime_ns, latest.st_size) !=
                            (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_size)):
                        raise ValueError("Screenshot changed during cleanup")
                    path.unlink()
                    db.execute("UPDATE screenshots SET expired_at=? WHERE task_id=? AND path=?",
                               (time.time(), task_id, stored_path))
                    deleted += 1
                    cleaned.add(task_id)
                except (ValueError, OSError) as exc:
                    warnings.append(f"{task_id}: screenshot cleanup was skipped ({exc})")
                    failures.append({"task_id": task_id, "error": str(exc)})
        result = {"ok": not failures, "deleted_screenshots": deleted,
                  "cleaned_task_ids": sorted(cleaned), "skipped_task_ids": sorted(skipped),
                  "failures": failures, "warnings": warnings}
        if failures:
            result["error"] = "Some screenshots could not be cleaned"
        return result

    def _stream_screenshot(self, archive, image_path: Path, name: str, task_id: str) -> None:
        """Read a validated regular file through a stable handle, never ZipFile's path follower."""
        self._assert_safe(image_path, self._run_path(task_id))
        before = image_path.stat(follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Screenshot is not a regular file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(str(image_path), flags)
        try:
            self._assert_safe(image_path, self._run_path(task_id))
            opened = os.fstat(descriptor)
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise ValueError("Screenshot changed while export was opening it")
            with os.fdopen(descriptor, "rb") as source:
                descriptor = -1
                with archive.open(name, "w") as destination:
                    shutil.copyfileobj(source, destination)
        finally:
            if descriptor >= 0:
                os.close(descriptor)

    def export_task(self, task_id: str, output_dir: Path | str, include_screenshots: bool = False) -> dict:
        task_id = _task_id(task_id)
        with _PROCESS_LOCK:
            detail = self.get_detail(task_id)
            if not detail["task"]:
                return {"ok": False, "error": "Task not found", "warnings": detail["warnings"]}
            output = self._trusted_root(output_dir)
            self._assert_safe(output, output)
            output.mkdir(parents=True, exist_ok=True)
            path = self._assert_safe(output / f"{task_id}_{uuid.uuid4().hex[:12]}.zip", output)
            temporary = path.with_suffix(".zip.tmp")
            warnings = list(detail["warnings"])
            redacted = self._privacy(task_id).artifact(detail)
            manifest = _strip_private(redacted)
            manifest["format_version"] = 1
            manifest["exported_at"] = time.time()
            manifest["includes_screenshots"] = bool(include_screenshots)
            mapping: dict[str, str] = {}
            screenshot_attempts: dict[tuple[int, str], int] = {}
            images: list[tuple[Path, str]] = []
            for shot in detail["screenshots"]:
                source_path = shot.get("path")
                if not source_path:
                    continue
                screenshot_attempts.setdefault((shot["step"], source_path), shot["attempt"])
                if not include_screenshots:
                    continue
                try:
                    image_path = self._screenshot_path(task_id, source_path)
                    if not image_path.is_file():
                        continue
                    if image_path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                        raise ValueError("Unsupported screenshot file type")
                    suffix = f"_retry_{shot['attempt']}" if shot["attempt"] else ""
                    name = f"screenshots/step_{shot['step']:03d}{suffix}{image_path.suffix.lower()}"
                    mapping[str(image_path)] = name
                    images.append((image_path, name))
                except (ValueError, OSError) as exc:
                    warnings.append(f"Screenshot was omitted: {exc}")
            manifest["task"]["source_screenshot"] = mapping.get(detail["task"].get("source_screenshot"))
            # Remove legacy aliases as well as normalized screenshot references.
            manifest["task"].pop("answer_screenshot", None)
            for step, original_step in zip(manifest["steps"], redacted["steps"], strict=True):
                source_path = step.get("screenshot")
                step["screenshot"] = mapping.get(source_path)
                # The attempt still identifies the executed image after its
                # local path has been removed from the portable manifest.
                attempt = screenshot_attempts.get((step["step"], source_path)) if source_path else None
                if attempt is not None:
                    step["screenshot_attempt"] = attempt
                else:
                    step.pop("screenshot_attempt", None)
                # The phase named "reasoning" is a duration, unlike private model reasoning.
                timings = original_step.get("phase_timings")
                if isinstance(timings, dict):
                    step["phase_timings"] = {
                        phase: seconds for phase, seconds in timings.items()
                        if phase in _STEP_TIMING_KEYS and type(seconds) in (int, float)
                        and 0 <= seconds < math.inf
                    }
                else:
                    step.pop("phase_timings", None)
            for shot in manifest["screenshots"]:
                shot["path"] = mapping.get(shot.get("path"))
            manifest["warnings"] = warnings
            # Portable core artifacts retain the PC runs/ field names, while
            # paths stay relative to the extracted archive rather than this PC.
            summary = dict(manifest["task"])
            summary.update(format_version=1, completed=summary.get("status") == "COMPLETED",
                aborted_reason=summary.get("terminal_reason") if summary.get("status") != "COMPLETED" else None,
                total_input_tokens=summary.get("input_usage", 0),
                total_output_tokens=summary.get("output_usage", 0),
                answer_source_step=summary.get("source_step"),
                answer_screenshot=summary.get("source_screenshot"))
            trace = []
            for step in manifest["steps"]:
                trace.append({**step, "task_id": task_id,
                              "interactions": [event for event in manifest["events"]
                                               if event.get("step") == step.get("step")]})
            try:
                with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("manifest.json", _json(self._privacy(task_id).artifact(manifest)))
                    archive.writestr("summary.json", _json(summary))
                    archive.writestr("trace.jsonl", "".join(_json(step) + "\n" for step in trace))
                    archive.writestr("interactions.jsonl", "".join(_json(event) + "\n" for event in manifest["events"]))
                    archive.writestr("replay.html", replay_html(manifest))
                    for image_path, name in images:
                        self._stream_screenshot(archive, image_path, name, task_id)
                os.replace(str(temporary), str(path))
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                if temporary.exists():
                    temporary.unlink()
                return {"ok": False, "error": str(exc), "warnings": warnings}
            return {"ok": True, "path": str(path), "warnings": warnings}
