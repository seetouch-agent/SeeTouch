from __future__ import annotations

import copy
import json

import pytest

from e2e import run_e2e
from e2e.offline_fixed import FIXED_IDS, fixed_cases, per_case_statistics
from seetouch.evaluation.runner import execute_mock


def test_fixed_eight_preserves_original_six_and_adds_two_failure_paths():
    assert tuple(case.case_id for case in run_e2e.CASES) == FIXED_IDS[:6]
    assert tuple(case["id"] for case in fixed_cases()) == FIXED_IDS
    assert len(fixed_cases()) == 8


def test_actual_fixed_eight_cli_does_not_touch_adb_or_model_api(tmp_path, monkeypatch):
    monkeypatch.setattr(run_e2e, "_adb", lambda *args, **kwargs: pytest.fail("Mock may not touch ADB"))
    monkeypatch.setattr(run_e2e, "load_dotenv_file", lambda *args: pytest.fail("Mock may not load model credentials"))
    assert run_e2e.main(["--mode", "mock", "--repeat", "1", "--results-dir", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "fixed8-mock/report.json").read_text(encoding="utf-8"))
    assert report["passed"] == 8 and report["failed"] == 0
    assert len(report["per_case"]) == 8
    assert report["fixed_profile_complete"] is False  # Diagnostic single round is not the required three.
    assert report["flake_rate"] == 0
    rows = {row["case_id"]: row for row in report["per_case"]}
    for case in FIXED_IDS[:6]:
        assert rows[case]["business_task_completed_count"] == 1
    for case in FIXED_IDS[6:]:
        assert rows[case]["expected_outcome"] == "user_denied"
        assert rows[case]["passed"] == 1
        assert rows[case]["business_task_completed_count"] == 0
    assert (tmp_path / "fixed8-mock/stability.csv").exists()
    assert "interrupted_send_resume" in (tmp_path / "fixed8-mock/stability.md").read_text(encoding="utf-8")


def test_legacy_mock_false_complete_is_rejected(tmp_path):
    case = next(case for case in fixed_cases() if case["id"] == "bluetooth_on")
    fixture = copy.deepcopy(case["fixture"])
    fixture["script"] = [{"action": {"type": "COMPLETE", "parameters": {}}}]
    row = execute_mock(case, 1, tmp_path, fixture_override=fixture)
    assert row["status"] == "fail"
    assert "predicate:state.facts.bluetooth_on:eq" in row["reasons"]


def test_statistics_distinguish_flake_failure_and_false_model_completion():
    rows = [
        {"case_id": "a-r1", "profile_case_id": "a", "passed": True, "agent_claimed_completed": True},
        {"case_id": "a-r2", "profile_case_id": "a", "passed": False, "agent_claimed_completed": True},
        {"case_id": "a-r3", "profile_case_id": "a", "passed": True, "agent_claimed_completed": True},
        {"case_id": "b-r1", "profile_case_id": "b", "passed": False, "contract_result": "fail"},
    ]
    first, second = per_case_statistics(rows)
    assert first["n"] == 3 and first["passed"] == 2 and first["pass_rate"] == 2 / 3
    assert first["flake"] and first["business_task_completed_count"] == 2
    assert not second["flake"] and second["pass_rate"] == 0


@pytest.mark.parametrize("arguments", [
    ["--mode", "mock", "--check-only"], ["--case", "sensitive_reject"], ["--repeat", "0"],
])
def test_unsafe_or_invalid_modes_are_rejected_before_device_access(tmp_path, monkeypatch, arguments):
    monkeypatch.setattr(run_e2e, "load_dotenv_file", lambda *args: pytest.fail("Must reject before real setup"))
    with pytest.raises(SystemExit) as error:
        run_e2e.main([*arguments, "--results-dir", str(tmp_path)])
    assert error.value.code == 2
