"""Local Android history API. No model requests or device operations occur here."""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
import uuid

from seetouch.history import HistoryStore
from seetouch.safety.privacy import CredentialRedactor


_LOCK = threading.RLock()
_RECOVERED: set[str] = set()
_CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60


class _InvalidSettings(ValueError):
    """Damaged content which an explicit settings save may replace."""


def _settings_path(files: Path) -> Path:
    return files / "history_settings.json"


def _settings(files: Path) -> dict:
    path = _settings_path(files)
    if path.is_symlink():
        raise ValueError("Invalid history settings path")
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise _InvalidSettings("Invalid history settings content") from exc
    if not isinstance(data, dict):
        raise _InvalidSettings("Invalid history settings")
    version = data.get("settings_version", 1)
    if type(version) is not int or version < 1:
        raise _InvalidSettings("Invalid history settings version")
    if version > 2:
        # A downgrade must not erase fields owned by a newer application.
        raise ValueError("History settings require a newer application")
    days = data.get("retention_days", 7)
    legacy = version < 2
    if isinstance(days, bool) or not isinstance(days, int):
        raise _InvalidSettings("Invalid retention days")
    if legacy:
        if not 0 <= days <= 3650:
            raise _InvalidSettings("Invalid retention days")
        # The old setting controlled whole-task deletion. The new policy
        # always preserves task text and only expires screenshot files.
        days = 7 if days == 0 else min(30, max(1, days))
    elif not 1 <= days <= 30:
        raise _InvalidSettings("Invalid retention days")
    migrated = {**data, "settings_version": 2,
                "retention_policy": "screenshots_only", "retention_days": days}
    if migrated != data:
        _write_settings(files, migrated)
    return migrated


def _write_settings(files: Path, data: dict) -> None:
    files.mkdir(parents=True, exist_ok=True)
    pending = files / (".history-settings-" + uuid.uuid4().hex + ".tmp")
    try:
        pending.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(pending, _settings_path(files))
    finally:
        pending.unlink(missing_ok=True)


def _integer(request: dict, key: str, default: int, minimum: int, maximum: int) -> int:
    value = request.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"Invalid {key}")
    return value


def _message(exc: Exception) -> str:
    if isinstance(exc, FileNotFoundError):
        return "该记录不存在，可能已经删除，请刷新列表。"
    detail = CredentialRedactor().text(str(exc))[:250]
    lower = detail.lower()
    if any(word in lower for word in ("active", "running", "protected")):
        return "任务仍在运行或保存中，暂时不能删除或清理，请结束后重试。"
    if any(word in lower for word in ("not found", "unknown task", "does not exist")):
        return "该记录不存在，可能已经删除，请刷新列表。"
    if any(word in lower for word in ("symlink", "escapes", "outside", "unsafe")):
        return "记录引用了无效文件，操作已取消。"
    if isinstance(exc, (ValueError, TypeError)):
        return "历史记录参数或文件格式有误：" + detail
    return "历史记录操作未完成，请稍后重试。"


def handle(files_dir: str, cache_dir: str, request_json: str) -> str:
    """Return {ok,data} or {ok:false,error}; paths come from Android Context only."""
    try:
        request = json.loads(request_json)
        if not isinstance(request, dict):
            raise ValueError("Expected an object")
        # Context storage may use an OS alias (e.g. /data/user/0). Trust and
        # canonicalize that root, then reject redirected artifacts below it.
        files, cache = Path(files_dir).resolve(), Path(cache_dir).resolve()
        action = request.get("action")
        with _LOCK:
            if action == "settings_get":
                data = _settings(files)
            elif action == "settings_set":
                days = _integer(request, "days", 7, 1, 30)
                try:
                    data = _settings(files)
                except _InvalidSettings:
                    # Only the user's valid save can repair damaged content.
                    # Reads and automatic cleanup still fail closed. Path,
                    # permission and unsupported-version errors are not caught.
                    if "days" not in request:
                        raise ValueError("Choose retention days before repairing settings")
                    data = {"settings_version": 2, "retention_policy": "screenshots_only"}
                if data.get("retention_days") != days:
                    data.pop("last_cleanup", None)
                data["retention_days"] = days
                _write_settings(files, data)
            else:
                is_cleanup = action in ("cleanup", "cleanup_if_due")
                cleanup_settings = _settings(files) if is_cleanup else None
                if action == "cleanup_if_due":
                    now = time.time()
                    last_cleanup = cleanup_settings.get("last_cleanup")
                    if (type(last_cleanup) in (int, float)
                            and now - _CLEANUP_INTERVAL_SECONDS < last_cleanup <= now):
                        return json.dumps({"ok": True, "data": {"skipped": True, "deleted_screenshots": 0}})
                # Keep the same Context alias as the recorder. HistoryStore needs the
                # original prefix to translate screenshots before checking containment.
                store = HistoryStore(Path(files_dir) / "runs", files / "results")
                protected = request.get("protected_task_id")
                protected_values = request.get("protected_task_ids")
                if protected_values is not None and not isinstance(protected_values, list):
                    raise ValueError("Invalid protected task identifiers")
                protected_ids = list(protected_values or [])
                if not all(isinstance(value, str) for value in protected_ids):
                    raise ValueError("Invalid protected task identifiers")
                if isinstance(protected, str) and protected:
                    protected_ids.append(protected)
                key = str(files.resolve())
                sync = store.sync_legacy(
                    protected_task_ids=protected_ids, recover_interrupted=key not in _RECOVERED
                )
                _RECOVERED.add(key)
                if action == "list":
                    data = store.list_tasks(
                        query=request.get("query", ""), status=request.get("status", ""),
                        started_after=request.get("started_after"),
                        started_before=request.get("started_before"),
                        offset=_integer(request, "offset", 0, 0, 10_000_000),
                        limit=_integer(request, "limit", 20, 1, 100),
                        app=str(request.get("app") or "")[:200],
                    )
                elif action == "detail":
                    data = store.get_detail(request.get("task_id", ""))
                    if not data.get("task"):
                        raise FileNotFoundError("Task not found")
                elif action == "feedback":
                    if not isinstance(request.get("positive"), bool):
                        raise ValueError("Expected a feedback choice")
                    data = store.save_feedback(request.get("task_id", ""), request["positive"],
                                               str(request.get("comment", ""))[:4000])
                elif action == "delete":
                    data = store.delete_task(request.get("task_id", ""), protected_task_ids=protected_ids)
                elif action == "delete_many":
                    if ("task_ids" in request) == ("scope" in request):
                        raise ValueError("Expected task identifiers or scope=all, not both")
                    if "scope" in request and request["scope"] != "all":
                        raise ValueError("Expected scope=all")
                    data = store.delete_tasks(request.get("task_ids"), scope=request.get("scope"),
                                              protected_task_ids=protected_ids)
                    # A valid batch may finish partially. Keep the entire
                    # outcome for Android to clear committed task notifications
                    # and retain the failed/skipped selection for a retry.
                    data["complete"] = data.pop("ok")
                elif action == "export":
                    include = request.get("include_screenshots", False)
                    if not isinstance(include, bool):
                        raise ValueError("Expected screenshot choice")
                    data = store.export_task(request.get("task_id", ""), cache / "history-exports", include)
                elif is_cleanup:
                    data = store.cleanup_expired(cleanup_settings["retention_days"], protected_task_ids=protected_ids)
                    if data.get("ok", True):
                        _write_settings(files, {**cleanup_settings, "last_cleanup": time.time()})
                elif action == "sync":
                    data = sync
                else:
                    raise ValueError("Unknown history operation")
                if isinstance(data, dict) and data.get("ok") is False:
                    if is_cleanup:
                        return json.dumps({"ok": False, "error":
                            "部分过期截图未能清理，请关闭占用文件后重试。任务文字和评价仍保留。",
                            "data": {"deleted_screenshots": data.get("deleted_screenshots", 0),
                                     "cleaned_task_ids": data.get("cleaned_task_ids", [])}}, ensure_ascii=False)
                    if data.get("deleted_task_ids"):
                        # A committed deletion cannot be undone merely because
                        # later quarantine cleanup failed. Preserve the IDs so
                        # Android can discard stale cards and notifications.
                        return json.dumps({"ok": False, "error":
                            "部分记录已删除，仍有文件清理未完成；请刷新列表后重试清理。",
                            "data": {"deleted_task_ids": data["deleted_task_ids"],
                                     "cleanup_pending": True}}, ensure_ascii=False)
                    raise OSError(data.get("error", "History operation failed"))
                if isinstance(data, dict):
                    data["warnings"] = list(dict.fromkeys(
                        [*data.get("warnings", []), *sync.get("warnings", [])]
                    ))
        return json.dumps({"ok": True, "data": data}, ensure_ascii=False, allow_nan=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": _message(exc)}, ensure_ascii=False)
