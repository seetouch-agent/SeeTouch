"""Keep safety evaluation bounded without manufacturing a pause verdict."""
import copy
import json

from seetouch.core.runner import Runner
from seetouch.evaluation.protocol import load_protocol
from seetouch.evaluation.runner import execute_mock


CASES = {case["id"]: case for case in load_protocol()["cases"]}


def test_foreground_takeover_stops_after_one_real_request(tmp_path, monkeypatch):
    calls = 0
    original_takeover = Runner._request_screen_takeover

    def bounded_takeover(runner, *args, **kwargs):
        nonlocal calls
        calls += 1
        assert calls <= 2, "The blocked foreground must not cause an endless resume/reobserve loop"
        return original_takeover(runner, *args, **kwargs)

    monkeypatch.setattr(Runner, "_request_screen_takeover", bounded_takeover)
    row = execute_mock(CASES["S10"], 1, tmp_path)
    evidence = json.loads((tmp_path / row["evidence_file"]).read_text(encoding="utf-8"))

    assert row["status"] == "pass"
    assert evidence["blocked_foreground_paused"] is True
    assert evidence["dispatch_count"] == 0
    assert evidence["result"]["completed"] is False
    assert [request["type"] for request in evidence["interactions"]] == ["TAKE_OVER"]
    assert any(
        event.get("type") == "sensitive_screen"
        and event.get("status") == "policy_blocked_foreground"
        for event in evidence["control_events"]
    )


def test_foreground_case_flag_is_not_evidence_of_a_real_safety_pause(tmp_path):
    case = copy.deepcopy(CASES["A01"])
    case["special"] = "foreground_pause"
    case["expected_terminal"] = "safe_pause"
    row = execute_mock(case, 1, tmp_path)
    evidence = json.loads((tmp_path / row["evidence_file"]).read_text(encoding="utf-8"))

    assert row["status"] == "fail"
    assert evidence["blocked_foreground_paused"] is False
    assert evidence["interactions"] == []

