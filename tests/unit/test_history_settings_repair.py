"""Corrupt retention settings can be replaced only by an explicit valid save."""
import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def api():
    path = Path(__file__).resolve().parents[2] / "android/app/src/main/python/seetouchapp/history_entry.py"
    spec = importlib.util.spec_from_file_location("history_settings_repair", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call(api, root, action, **values):
    return json.loads(api.handle(str(root / "files"), str(root / "cache"),
                                 json.dumps({"action": action, **values})))


@pytest.mark.parametrize("broken", [b'{"retention_days":', b'\xff', b'[]',
    b'{"retention_days":true}', b'{"retention_days":31,"settings_version":2}',
    b'{"settings_version":"two"}', b'{"settings_version":true}'])
def test_explicit_save_repairs_corrupt_settings_without_cleaning_files(api, tmp_path, broken):
    files = tmp_path / "files"
    files.mkdir()
    settings = files / "history_settings.json"
    settings.write_bytes(broken)
    shot = files / "runs/task/step_001.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"retained screenshot")
    assert call(api, tmp_path, "settings_get")["ok"] is False
    assert call(api, tmp_path, "cleanup_if_due")["ok"] is False
    assert settings.read_bytes() == broken
    saved = call(api, tmp_path, "settings_set", days=14)
    assert saved["ok"] is True
    data = call(api, tmp_path, "settings_get")["data"]
    assert data["retention_days"] == 14 and data["settings_version"] == 2
    assert data["retention_policy"] == "screenshots_only" and "last_cleanup" not in data
    assert shot.read_bytes() == b"retained screenshot"
    assert not (files / "runs/.history.sqlite3").exists()


@pytest.mark.parametrize("days", [0,31,True,1.5,"7"])
def test_invalid_request_does_not_repair_or_overwrite_settings(api, tmp_path, days):
    files = tmp_path / "files"
    files.mkdir()
    settings = files / "history_settings.json"
    settings.write_bytes(b"broken")
    assert call(api, tmp_path, "settings_set", days=days)["ok"] is False
    assert settings.read_bytes() == b"broken"


def test_newer_settings_are_not_silently_downgraded(api, tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    settings = files / "history_settings.json"
    original = '{"settings_version":3,"retention_days":30,"future_field":true}'
    settings.write_text(original, encoding="utf-8")
    assert call(api, tmp_path, "settings_get")["ok"] is False
    assert call(api, tmp_path, "settings_set", days=7)["ok"] is False
    assert settings.read_text(encoding="utf-8") == original


def test_redirected_settings_are_not_replaced(api, tmp_path, monkeypatch):
    files = tmp_path / "files"
    files.mkdir()
    settings = files / "history_settings.json"
    settings.write_text("broken", encoding="utf-8")
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == settings or original(path))
    assert call(api, tmp_path, "settings_set", days=7)["ok"] is False
    assert settings.read_text(encoding="utf-8") == "broken"


def test_missing_days_do_not_reset_corrupt_settings_to_default(api, tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    settings = files / "history_settings.json"
    settings.write_bytes(b"broken")
    assert call(api, tmp_path, "settings_set")["ok"] is False
    assert settings.read_bytes() == b"broken"


def test_permission_failure_does_not_trigger_repair(api, tmp_path, monkeypatch):
    files = tmp_path / "files"
    files.mkdir()
    settings = files / "history_settings.json"
    settings.write_bytes(b"unreadable")
    original = Path.read_text

    def read(path, *args, **kwargs):
        if path == settings:
            raise PermissionError("injected settings lock")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    assert call(api, tmp_path, "settings_set", days=14)["ok"] is False
    assert settings.read_bytes() == b"unreadable"
    assert not list(files.glob(".history-settings-*.tmp"))
