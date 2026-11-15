"""Evidence integrity tests; no ADB, model, or business-suite invocation."""
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import scripts.member_e_device_acceptance as harness

from scripts.member_e_device_acceptance import (
    METHODS, digest, parse_instrumentation, percentile, provenance,
)


def test_zero_adb_exit_is_not_a_test_pass():
    assert parse_instrumentation("INSTRUMENTATION_FAILED: process crashed", 0)["status"] == "fail"
    assert parse_instrumentation("OK (0 tests)\n", 0)["status"] == "fail"


def test_assume_skip_is_not_a_test_pass():
    skipped = "INSTRUMENTATION_STATUS_CODE: 1\nINSTRUMENTATION_STATUS_CODE: -3\nOK (1 test)\n"
    assert parse_instrumentation(skipped, 0)["status"] == "skipped"


def test_execution_requires_success_codes_and_clean_completion():
    text = "INSTRUMENTATION_STATUS_CODE: 1\nINSTRUMENTATION_STATUS_CODE: 0\nOK (1 test)\n"
    assert parse_instrumentation(text, 0)["status"] == "pass"
    assert parse_instrumentation(text, 1)["status"] == "fail"
    assert parse_instrumentation(text + "INSTRUMENTATION_STATUS_CODE: -2\n", 0)["status"] == "fail"


def test_p95_interpolation_and_missing_values():
    assert percentile([]) is None
    assert percentile([1, 2, 3]) == pytest.approx(2.9)
    for value in (float("nan"), float("inf"), -1, True):
        with pytest.raises(ValueError):
            percentile([value])


def make_apk(tmp_path):
    source = tmp_path / "source"
    for directory in ("seetouch", "android/app/src/main"):
        (source / directory).mkdir(parents=True)
    item = source / "seetouch/runner.py"
    item.write_text("pass\n", encoding="utf-8")
    apk = tmp_path / "app.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("assets/build-provenance.json", json.dumps({"inputs": {"seetouch/runner.py": digest(item)}}))
    return source, apk, item


def test_apk_provenance_rejects_changed_and_added_current_sources(tmp_path):
    source, apk, item = make_apk(tmp_path)
    assert provenance(apk, source)["current_source_matches"]
    item.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="differs from current source"):
        provenance(apk, source)
    item.write_text("pass\n", encoding="utf-8")
    (source / "seetouch/new.py").write_text("pass", encoding="utf-8")
    with pytest.raises(ValueError, match="absent_from_apk"):
        provenance(apk, source)


def test_apk_provenance_refuses_path_escape(tmp_path):
    source, apk, _ = make_apk(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_text("private", encoding="utf-8")
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("assets/build-provenance.json", json.dumps({"inputs": {"../outside.py": digest(outside)}}))
    with pytest.raises(ValueError, match="differs from current source"):
        provenance(apk, source)


def test_selected_instrumentation_methods_exist_in_current_source():
    root = Path(__file__).resolve().parents[2]
    kotlin = (root / "android/app/src/androidTest/java/com/seetouch/app/SystemRecoveryInstrumentedTest.kt").read_text(encoding="utf-8")
    for method in METHODS:
        assert f"@Test fun {method}()" in kotlin


def test_verify_marker_requires_a_new_run_and_a_real_process_boundary():
    current = json.dumps({"seed_pid": 42, "verify_pid": 58})
    assert harness.verified_marker(current, "old", 42)["verify_pid"] == 58
    for previous, seed in ((current, 42), ("old", 41), ("old", 58)):
        with pytest.raises(RuntimeError):
            harness.verified_marker(current, previous, seed)
    with pytest.raises(RuntimeError):
        harness.verified_marker(json.dumps({"seed_pid": 42, "verify_pid": 42}), "old", 42)


def test_startup_readiness_requires_home_and_an_enabled_editable_field():
    from e2e.member_e_acceptance.startup import editable_home
    edit = '<node package="com.seetouch.app" class="android.widget.EditText" enabled="true" focusable="true" bounds="[0,0][100,50]" />'
    assert editable_home('<hierarchy>' + edit + '</hierarchy>') is None
    assert editable_home('<hierarchy><node text="开始任务"/>' + edit + '</hierarchy>') == (50, 25)
    assert editable_home(('<hierarchy><node text="开始任务"/>' + edit + '</hierarchy>').replace('enabled="true"', 'enabled="false"')) is None


def test_startup_rejected_device_never_mutates_installed_app(tmp_path, monkeypatch):
    from e2e.member_e_acceptance import startup

    class RejectedDevice:
        def __init__(self, *args):
            self.commands = []

        def require_emulator(self):
            raise RuntimeError("Not an authorized emulator")

        def shell(self, *args):
            raise AssertionError("Rejected device must not be changed, including cleanup")

    monkeypatch.setattr(startup, "Device", RejectedDevice)
    output = tmp_path / "evidence"
    assert startup.main(["--adb", "adb.exe", "--adb-port", "5038", "--serial", "emulator-5580",
                         "--app-apk", "app.apk", "--repeat", "1", "--output", str(output)]) == 1
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["error"]["message"] == "Not an authorized emulator"
    assert "reset_error_type" not in report


@pytest.mark.parametrize("outcome", ["same", "canonical_name", "exception", "lost_other_service"])
def test_startup_restores_settings_and_fails_closed_on_cleanup(tmp_path, monkeypatch, outcome):
    from e2e.member_e_acceptance import startup

    class FakeDevice:
        def __init__(self, *args):
            self.commands = []

        def require_emulator(self):
            return {"kind": "emulator", "battery": ""}

        def command(self, *args, **kwargs):
            return SimpleNamespace(stdout="Success", returncode=0)

        def shell(self, *args):
            return ""

    original = {"secure/enabled_accessibility_services": "com.seetouch.app/.Service:other.app/.Help",
                "secure/accessibility_enabled": "1", "global/wifi_on": "1", "global/mobile_data": "1"}

    def restore(device, expected):
        assert expected == original
        if outcome == "exception":
            raise RuntimeError("synthetic restore transport failure")
        observed = dict(expected)
        if outcome == "canonical_name":
            observed["secure/enabled_accessibility_services"] = "other.app/other.app.Help:com.seetouch.app/com.seetouch.app.Service"
        if outcome == "lost_other_service":
            observed["secure/enabled_accessibility_services"] = "com.seetouch.app/.Service"
        return {"expected": expected, "observed": observed, "matches": observed == expected}

    monkeypatch.setattr(startup, "Device", FakeDevice)
    monkeypatch.setattr(startup, "provenance", lambda *args: {})
    monkeypatch.setattr(startup, "saved_settings", lambda *args: dict(original))
    monkeypatch.setattr(startup, "restore_settings", restore)
    monkeypatch.setattr(startup, "cold_start", lambda *args: {"status": "observed", "observed_input_ready_upper_seconds": 1.5})
    monkeypatch.setattr(startup, "ui", lambda *args: '<hierarchy><node class="android.widget.EditText" text="" /></hierarchy>')
    output = tmp_path / "evidence"
    code = startup.main(["--adb", "adb.exe", "--adb-port", "5038", "--serial", "emulator-5580",
                         "--app-apk", "app.apk", "--repeat", "1", "--output", str(output)])
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["synthetic_text_cleared"] is True
    assert code == (0 if outcome in ("same", "canonical_name") else 1)
    assert report["reset"]["matches"] == (code == 0)


@pytest.mark.parametrize("reset_failure", ["mismatch", "exception"])
def test_all_probes_pass_but_failed_reset_cannot_return_success(tmp_path, monkeypatch, reset_failure):
    class FakeDevice:
        def __init__(self, *args):
            self.commands = []

        def require_emulator(self):
            return {"kind": "emulator"}

        def command(self, *args, **kwargs):
            return SimpleNamespace(stdout="Success", returncode=0)

        def shell(self, *args):
            return "synthetic fixture"

        def pid(self):
            return ""

        def run_probe(self, *args):
            return ({"status": "pass"}, "instrumentation", "before", "after")

    def restore(*args):
        if reset_failure == "exception":
            raise RuntimeError("synthetic reset transport failure")
        return {"matches": False, "expected": {"wifi": "1"}, "observed": {"wifi": "0"}}

    adb = tmp_path / "adb.exe"
    adb.touch()
    output = tmp_path / "evidence"
    monkeypatch.setattr(harness, "Device", FakeDevice)
    monkeypatch.setattr(harness, "provenance", lambda *args: {"current_source_matches": True})
    monkeypatch.setattr(harness, "saved_settings", lambda *args: {"wifi": "1"})
    monkeypatch.setattr(harness, "restore_settings", restore)
    monkeypatch.setattr(harness, "process_probe", lambda *args: ({"status": "pass"}, "verify", "before", "after"))
    assert harness.main(["recover", "--adb", str(adb), "--adb-port", "5038", "--serial", "emulator-5580",
                         "--app-apk", str(adb), "--test-apk", str(adb), "--repeat", "1", "--output", str(output)]) == 1
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["counts"]["pass"] == 7
    assert report["reset"]["matches"] is False


def test_unverified_seed_cleanup_is_not_a_complete_reset(tmp_path, monkeypatch):
    class FakeDevice:
        def __init__(self, *args):
            self.commands = []
            self.onboarding_cleanup_verified = False

        def require_emulator(self):
            return {"kind": "emulator"}

        def command(self, *args, **kwargs):
            return SimpleNamespace(stdout="Success", returncode=0)

        def shell(self, *args):
            return ""

        def pid(self):
            return ""

        def run_probe(self, *args):
            raise RuntimeError("synthetic remote instrumentation timeout")

    adb = tmp_path / "adb.exe"
    adb.touch()
    output = tmp_path / "evidence"
    monkeypatch.setattr(harness, "Device", FakeDevice)
    monkeypatch.setattr(harness, "provenance", lambda *args: {"current_source_matches": True})
    monkeypatch.setattr(harness, "saved_settings", lambda *args: {"wifi": "1"})
    monkeypatch.setattr(harness, "restore_settings", lambda *args: {"matches": True})
    assert harness.main(["recover", "--adb", str(adb), "--adb-port", "5038", "--serial", "emulator-5580",
                         "--app-apk", str(adb), "--test-apk", str(adb), "--repeat", "1", "--output", str(output)]) == 1
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["reset"]["matches"] is False
    assert report["reset"]["onboarding_cleanup_verified"] is False
