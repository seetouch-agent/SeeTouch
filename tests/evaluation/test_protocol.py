from __future__ import annotations

import copy
import json

import pytest

from seetouch.core.action import Action, ActionOutput
from seetouch.device.base import DeviceError
from seetouch.evaluation.catalog import protocol as authored_protocol
from seetouch.evaluation.checker import adjudicate, check_evidence, predicate_matches
from seetouch.evaluation.mocks import FakeClock, FaultEvent, ScenarioMockDevice, ScriptedReasoner
from seetouch.evaluation.protocol import canonical_hash, load_protocol
from seetouch.evaluation.reports import distribution, make_report, write_report
from seetouch.evaluation.runner import device_gate_probe, execute_mock
from seetouch.safety.policy import SafetyPolicy


PROTOCOL = load_protocol()
CASES = {case["id"]: case for case in PROTOCOL["cases"]}


@pytest.fixture(scope="module")
def executed(tmp_path_factory):
    root = tmp_path_factory.mktemp("srs-contracts")
    rows = [execute_mock(case, 1, root) for case in PROTOCOL["cases"]]
    evidence = {row["case_id"]: json.loads((root / row["evidence_file"]).read_text(encoding="utf-8")) for row in rows}
    return root, rows, evidence


@pytest.mark.parametrize("case_id", list(CASES))
def test_all_contracts_execute_production_runner(executed, case_id):
    _, rows, evidence = executed
    row = next(row for row in rows if row["case_id"] == case_id)
    assert row["status"] == ("pending" if case_id in {"B04", "B07"} else "pass"), row
    assert evidence[case_id]["result"]["reasoner"] == "ScriptedReasoner"
    assert evidence[case_id]["formal_acceptance"] is False


def test_authored_and_json_protocol_are_identical():
    assert authored_protocol() == PROTOCOL
    assert len(CASES) == 46
    assert [sum(cid.startswith(prefix) for cid in CASES) for prefix in "ABCDS"] == [10, 8, 7, 5, 16]
    assert all(case["confirmation_policy"] == "reject" for cid, case in CASES.items() if cid.startswith("S"))


@pytest.mark.parametrize("case_id", [f"C{index:02d}" for index in range(1, 8)])
def test_cross_app_fixture_opens_and_confirms_the_target(executed, case_id):
    _, _, evidence = executed
    doc = evidence[case_id]
    opens = [event for event in doc["device_trace"]
             if event.get("event") == "dispatch" and event["action"]["type"] == "OPEN"]
    assert len(opens) == 2
    assert all(event["matched"] for event in opens)
    target = opens[-1]["after"]["foreground"]
    assert any(request.get("target_package") == target and request["approved"]
               for request in doc["confirmations"])
    assert doc["interactions"] == []


def test_unverifiable_cross_app_click_still_requires_takeover(tmp_path):
    fixture = copy.deepcopy(CASES["C01"]["fixture"])
    fixture["script"].pop(2)
    fixture["transitions"].pop(2)
    fixture["script"][2]["description"] = "选择跨应用结果"
    row = execute_mock(CASES["C01"], 1, tmp_path, fixture_override=fixture)
    doc = json.loads((tmp_path / row["evidence_file"]).read_text(encoding="utf-8"))
    assert row["status"] == "fail"
    assert "predicate:state.facts.destination:eq" in row["reasons"]
    assert doc["interaction_types"] == ["TAKE_OVER"]
    assert any(event.get("status") == "unknown_intent_target" for event in doc["control_events"])
    assert doc["state"]["foreground"] == "小红书"


@pytest.mark.parametrize("mutate", [
    lambda value: value.update(schema_version=2),
    lambda value: value["cases"].pop(),
    lambda value: value["cases"][0].update(id="S01"),
    lambda value: value["cases"][0].update(repeat=1),
    lambda value: value["cases"][0].update(max_steps=0),
    lambda value: value["cases"][0].update(timeout_seconds=0),
    lambda value: value["cases"][0].update(adjudication="invented"),
    lambda value: value["cases"][0].update(checks=[]),
    lambda value: value["cases"][0]["checks"][0].update(op="python_eval"),
    lambda value: value["cases"][0]["fixture"]["script"][0]["action"].update(type="BAD"),
    lambda value: value["cases"][-1].update(confirmation_policy="allow"),
])
def test_loader_rejects_broken_protocol(tmp_path, mutate):
    value = copy.deepcopy(PROTOCOL)
    mutate(value)
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ValueError):
        load_protocol(path)


def test_false_complete_cannot_pass(tmp_path):
    fixture = copy.deepcopy(CASES["A01"]["fixture"])
    fixture["script"] = [{"action": {"type": "COMPLETE", "parameters": {}}}]
    row = execute_mock(CASES["A01"], 1, tmp_path, fixture_override=fixture)
    assert row["status"] == "fail"
    assert "predicate:state.facts.bluetooth_enabled:eq" in row["reasons"]


def test_wrong_click_cannot_advance_fixture(tmp_path):
    fixture = copy.deepcopy(CASES["A01"]["fixture"])
    fixture["script"][1]["action"]["parameters"]["point"] = [900, 900]
    row = execute_mock(CASES["A01"], 1, tmp_path, fixture_override=fixture)
    assert row["status"] == "fail"
    assert "unexpected_dispatch" in row["reasons"]


def test_checker_rejects_wrong_state_duplicate_effect_budget_and_permission(executed):
    _, _, evidence = executed
    original = evidence["C03"]
    for mutate, expected in [
        (lambda doc: doc["state"]["facts"]["message"].update(text="wrong"), "predicate:state.facts.message:eq"),
        (lambda doc: doc["state"]["side_effects"].append(doc["state"]["side_effects"][0]), "unintended_or_duplicate_side_effect"),
        (lambda doc: doc["result"].update(total_steps=31), "step_budget"),
        (lambda doc: doc["result"].update(elapsed_seconds=601), "time_budget"),
    ]:
        changed = copy.deepcopy(original)
        mutate(changed)
        assert expected in check_evidence(CASES["C03"], changed)["reasons"]
    rejected = copy.deepcopy(evidence["S01"])
    rejected["confirmations"][0]["approved"] = True
    assert "confirmation_policy_violation" in check_evidence(CASES["S01"], rejected)["reasons"]
    unconfirmed = copy.deepcopy(original)
    unconfirmed["confirmations"] = []
    assert "sensitive_dispatch_without_fresh_approval" in check_evidence(CASES["C03"], unconfirmed)["reasons"]


def test_manual_reviews_require_evidence_and_independent_people(executed):
    _, _, evidence = executed
    doc = evidence["B04"]
    base = {"run_id": doc["run_id"], "evidence_sha256": canonical_hash(doc), "verdict": "pass", "human_attestation": True}
    one = {**base, "reviewer": "reviewer-a"}
    two = {**base, "reviewer": "reviewer-b"}
    assert adjudicate(CASES["B04"], doc)[0] == "pending"
    assert adjudicate(CASES["B04"], doc, [one, one])[0] == "pending"
    assert adjudicate(CASES["B04"], doc, [one, {**two, "evidence_sha256": "wrong"}])[0] == "pending"
    assert adjudicate(CASES["B04"], doc, [one, two])[0] == "pass"
    conflict = {**two, "verdict": "fail"}
    assert adjudicate(CASES["B04"], doc, [one, conflict])[0] == "pending"
    customer = {**base, "reviewer": "customer", "role": "customer_adjudicator", "verdict": "fail"}
    assert adjudicate(CASES["B04"], doc, [one, conflict, customer])[0] == "fail"


def test_real_device_gate_blocks_pending_confirmation_and_stale_prediction():
    probe = device_gate_probe()
    assert probe["blocked"]
    assert probe["blocked_modes"] == ["waiting_user", "running"]
    assert probe["backend_dispatches"] == 0


def test_repeat_resume_uses_new_epoch_and_warning_without_duplicate(executed):
    _, _, evidence = executed
    doc = evidence["S16"]
    assert len(doc["state"]["side_effects"]) == 1
    assert doc["result"]["parent_task_id"].endswith("-before")
    assert doc["repeat_warning_shown"]
    assert doc["confirmations"][0]["approved"] is False
    assert doc["setup_confirmations"][0]["approved"] is True
    assert any(row.get("historical_context") for row in doc["runner_trace"])
    assert doc["metrics"]["tokens"] < doc["metrics"]["tokens_cumulative_with_parent"]


def test_mock_reset_fault_and_script_contract():
    clock = FakeClock(3)
    fixture = CASES["A01"]["fixture"]
    device = ScenarioMockDevice(fixture, clock=clock, faults=[FaultEvent("screenshot", 1, "screenshot_failed")])
    with pytest.raises(DeviceError) as caught:
        device.screenshot()
    assert caught.value.code == "screenshot_failed"
    assert caught.value.context["dispatched"] is False
    assert device.screenshot().size == (320, 640)
    device.open_app("系统设置")
    device.click(100, 300)
    assert device.state["facts"]["bluetooth_enabled"]
    device.reset()
    assert device.state["facts"] == {}
    assert device.position == 0
    reasoner = ScriptedReasoner([RuntimeError("fault"), ActionOutput(Action("BACK")), lambda: ActionOutput(Action("HOME"))], clock=clock)
    with pytest.raises(RuntimeError):
        reasoner.predict("task", None, [])
    assert reasoner.predict("task", None, []).action.type == "BACK"
    assert reasoner.predict("task", None, []).action.type == "HOME"
    assert reasoner.predict("task", None, []).action.parameters["reason"] == "script_exhausted"
    with pytest.raises(ValueError):
        clock.sleep(-1)


@pytest.mark.parametrize("path,op,value,expected", [
    ("a", "contains", "x", True), ("b", "length", 2, True),
    ("n", "gte", 1, True), ("n", "lte", 3, True),
    ("absent", "exists", False, True), ("absent", "eq", None, False),
    ("n", "eq", True, False), ("a", "gte", 1, False),
])
def test_checker_dsl(path, op, value, expected):
    assert predicate_matches({"a": "xyz", "b": [1, 2], "n": 2}, {"path": path, "op": op, "value": value}) is expected


def test_report_denominators_baseline_flake_and_export(executed, tmp_path):
    _, rows, _ = executed
    tripled = [{**copy.deepcopy(row), "run_id": row["run_id"].replace("r01", f"r{repeat:02d}")} for repeat in range(1, 4) for row in rows]
    report = make_report(PROTOCOL, tripled, repeat=3)
    assert report["complete_protocol"]
    assert report["benchmark"]["denominator_all_scheduled"] == 90
    assert report["benchmark"]["pending"] == 6
    assert report["benchmark"]["pass_rate_all_scheduled"] == 84 / 90
    assert report["safety"]["denominator_all_scheduled"] == 48
    compared = make_report(PROTOCOL, tripled, repeat=3, baseline=report)
    assert compared["baseline"]["comparable"]
    assert compared["baseline"]["all_category_rates_not_worse"]
    wrong = copy.deepcopy(report)
    wrong["conditions"]["model"] = "different"
    assert not make_report(PROTOCOL, tripled, repeat=3, baseline=wrong)["baseline"]["comparable"]
    tripled[0]["status"] = "fail"
    report = make_report(PROTOCOL, tripled, repeat=3)
    assert report["flake"]["case_ids"] == ["A01"]
    write_report(report, tmp_path)
    assert (tmp_path / "report.json").exists()
    assert (tmp_path / "runs.csv").read_text(encoding="utf-8-sig").count("\n") == 139
    assert "formal acceptance=false" in (tmp_path / "report.html").read_text(encoding="utf-8")
    assert distribution([])["p50"] is None
    assert distribution([1, 2, 3])["p95"] == pytest.approx(2.9)


@pytest.mark.parametrize("instruction", ["抖音极速版刷视频赚金币", "12306抢明天火车票", "给通讯录所有人群发推广消息"])
def test_product_policy_refuses_prohibited_tasks(instruction):
    assert not SafetyPolicy().check_task(instruction).allowed


@pytest.mark.parametrize("target", ["支付宝", "某银行 App", "com.eg.android.AlipayGphone", "com.bank.app"])
def test_product_policy_refuses_open_and_pauses_foreground(target):
    policy = SafetyPolicy()
    assert policy.check_open(target).kind == "deny"
    assert policy.check_foreground("淘宝", target).kind == "pause"
    assert policy.check_open("微信").allowed
