"""#45: credential backup boundaries and non-disclosing diagnostics (no device/API)."""

import importlib.util
import re
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "android/app/src/main"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
KEY_ENV = ("VLM_API_KEY", "DOUBAO_API_KEY", "DOUBAO_API_URL", "DOUBAO_MODEL_ID")


@pytest.fixture
def doctor(monkeypatch):
    for name in KEY_ENV:
        monkeypatch.delenv(name, raising=False)
    spec = importlib.util.spec_from_file_location("doctor_under_test", ROOT / "scripts/doctor.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("filename,channel", [
    ("backup_rules.xml", "."),
    ("data_extraction_rules.xml", "cloud-backup"),
    ("data_extraction_rules.xml", "device-transfer"),
])
def test_backup_channels_exclude_actual_credentials_and_keep_history_rules(filename, channel):
    # Derive the filename from production storage, so a renamed store cannot escape silently.
    source = (ANDROID / "java/com/seetouch/app/settings/AppSettings.kt").read_text("utf-8")
    stores = re.findall(r'getSharedPreferences\("([^"]+)"', source)
    assert stores, "Credential storage changed: review its backup domain and exclusion"
    root = ET.parse(ANDROID / "res/xml" / filename).getroot()
    rules = root if channel == "." else root.find(channel)
    assert rules is not None
    excluded = {(item.get("domain"), item.get("path")) for item in rules.findall("exclude")}
    for store in stores:
        assert ("sharedpref", store + ".xml") in excluded
    for path in ("runs/", "results/", "history_settings.json"):
        assert ("file", path) in excluded


def test_manifest_uses_both_backup_formats():
    app = ET.parse(ANDROID / "AndroidManifest.xml").getroot().find("application")
    assert app.get(ANDROID_NS + "fullBackupContent") == "@xml/backup_rules"
    assert app.get(ANDROID_NS + "dataExtractionRules") == "@xml/data_extraction_rules"


@pytest.mark.parametrize("primary,fallback", [
    ("CanaryPrimary-45-NOT-A-REAL-KEY", None),
    (None, "CanaryFallback-45-NOT-A-REAL-KEY"),
    ("CanaryPrimary-45-NOT-A-REAL-KEY", "CanaryFallback-45-NOT-A-REAL-KEY"),
    ("", "CanaryFallback-45-NOT-A-REAL-KEY"),
    ("qZ9", None),
])
def test_key_check_discloses_neither_key_nor_prefix(doctor, monkeypatch, capsys, primary, fallback):
    for name, value in (("VLM_API_KEY", primary), ("DOUBAO_API_KEY", fallback)):
        if value is not None:
            monkeypatch.setenv(name, value)
    # Even malformed service metadata must not become an alternate credential leak.
    canary = primary or fallback
    monkeypatch.setenv("DOUBAO_API_URL", "https://example.invalid/v1?key=" + canary)
    monkeypatch.setenv("DOUBAO_MODEL_ID", canary)
    assert doctor.check_api_key() is True
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "API key 已设置" in output
    for value in (primary, fallback):
        if value:
            assert value not in output
            assert value[:6] not in output


def test_missing_key_reports_failure_without_disclosing_metadata(doctor, monkeypatch, capsys):
    canary = "CanaryMetadata-45-NOT-A-REAL-KEY"
    monkeypatch.setenv("DOUBAO_API_URL", canary)
    assert doctor.check_api_key() is False
    output = capsys.readouterr()
    assert "未设置" in output.out
    assert canary[:6] not in output.out + output.err


@pytest.mark.parametrize("other_checks_ok", [True, False])
def test_full_diagnostic_exit_paths_do_not_print_credentials(
    doctor, monkeypatch, capsys, other_checks_ok,
):
    canary = "CanaryFullRun-45-NOT-A-REAL-KEY"
    monkeypatch.setenv("VLM_API_KEY", canary)
    monkeypatch.setenv("DOUBAO_API_URL", "https://example.invalid/" + canary)
    monkeypatch.setenv("DOUBAO_MODEL_ID", canary)
    # No real dotenv, device connection or filesystem writes in this test.
    monkeypatch.setitem(sys.modules, "dotenv", types.SimpleNamespace(load_dotenv=lambda **kw: None))
    for check in ("check_adb", "check_uiautomator2", "check_runs_dir"):
        monkeypatch.setattr(doctor, check, lambda: other_checks_ok)
    assert doctor.main() == (0 if other_checks_ok else 1)
    captured = capsys.readouterr()
    assert canary[:6] not in captured.out + captured.err
