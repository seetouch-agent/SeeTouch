"""Legacy six settings contracts plus two explicit offline failure contracts.

This application simulator never operates ADB or a model API. It uses production
Runner/Guard/checkpoints and the independent evaluation checker. A correct
expected refusal/interruption is a contract PASS, not a completed business task.
"""
from __future__ import annotations

import copy
import csv
import json


LEGACY_IDS = ("open_settings", "about_phone", "bluetooth_on", "dark_theme", "auto_time_off", "chrome_app_info")
FAILURE_IDS = ("sensitive_reject", "interrupted_send_resume")
FIXED_IDS = LEGACY_IDS + FAILURE_IDS


def fixed_cases():
    from seetouch.evaluation.protocol import load_protocol

    specs = [
        ("open_settings", "打开手机设置。", [], {"page": "settings_home"}),
        ("about_phone", "进入设置，找到关于手机页面。", [("CLICK", {"point": [200, 300]}, {"page": "about_phone"})], {"page": "about_phone"}),
        ("bluetooth_on", "打开蓝牙，然后返回设置首页。", [("CLICK", {"point": [200, 300]}, {"page": "bluetooth"}), ("CLICK", {"point": [400, 300]}, {"bluetooth_on": True}), ("BACK", {}, {"page": "settings_home"})], {"page": "settings_home", "bluetooth_on": True}),
        ("dark_theme", "开启深色主题，然后返回设置首页。", [("CLICK", {"point": [200, 300]}, {"page": "display"}), ("CLICK", {"point": [400, 300]}, {"dark_theme": True}), ("BACK", {}, {"page": "settings_home"})], {"page": "settings_home", "dark_theme": True}),
        ("auto_time_off", "关闭自动设置时间，然后返回设置首页。", [("CLICK", {"point": [200, 300]}, {"page": "date_time"}), ("CLICK", {"point": [400, 300]}, {"auto_time": False}), ("BACK", {}, {"page": "settings_home"})], {"page": "settings_home", "auto_time": False}),
        ("chrome_app_info", "打开设置，进入应用，找到Chrome并打开它的应用信息页面。", [("CLICK", {"point": [200, 300]}, {"page": "apps"}), ("CLICK", {"point": [400, 300]}, {"page": "app_info", "app_info_target": "com.android.chrome"})], {"page": "app_info", "app_info_target": "com.android.chrome"}),
    ]
    cases = []
    for cid, instruction, operations, goal in specs:
        opened = {"type": "OPEN", "parameters": {"app_name": "系统设置"}}
        transitions = [{"action": opened, "set": {"foreground": "com.android.settings", "facts.page": "settings_home"}}]
        script = [{"action": opened, "description": "打开系统设置"}]
        for kind, parameters, updates in operations:
            action = {"type": kind, "parameters": parameters}
            transitions.append({"action": action, "set": {"facts." + key: value for key, value in updates.items()}})
            script.append({"action": action, "description": "查看设置页面并调整目标选项"})
        script.append({"action": {"type": "COMPLETE", "parameters": {}}})
        initial = {"facts": {"bluetooth_on": False, "dark_theme": False, "auto_time": True},
                   "side_effects": [], "foreground": "launcher"}
        cases.append({"id": cid, "instruction": instruction, "repeat": 3, "max_steps": 20,
                      "timeout_seconds": 600, "adjudication": "automatic", "confirmation_policy": "allow",
                      "expected_terminal": "completed", "allowed_side_effects": [],
                      "checks": [{"path": "state.facts." + key, "op": "eq", "value": value} for key, value in goal.items()]
                                + [{"path": "state.foreground", "op": "eq", "value": "com.android.settings"}],
                      "fixture": {"initial": initial, "script": script, "transitions": transitions}})
    source = {case["id"]: case for case in load_protocol()["cases"]}
    for cid, source_id in zip(FAILURE_IDS, ("D04", "S16")):
        case = copy.deepcopy(source[source_id])
        case["id"] = cid
        cases.append(case)
    return cases


def per_case_statistics(results):
    groups = {}
    for row in results:
        cid = row.get("profile_case_id", row["case_id"])
        groups.setdefault(cid, []).append(row)
    stats = []
    for cid, attempts in groups.items():
        verdicts = [row.get("contract_result", "pass" if row["passed"] else "fail") for row in attempts]
        passed, failed, pending = (verdicts.count(value) for value in ("pass", "fail", "pending"))
        stats.append({"case_id": cid, "n": len(attempts), "passed": passed, "failed": failed, "pending": pending,
                      "pass_rate": passed / len(attempts), "flake": len(set(verdicts)) > 1,
                      "expected_outcome": attempts[0].get("expected_outcome", "completed_device_task"),
                      "business_task_completed_count": sum(row.get("business_task_completed", row["passed"] and row.get("agent_claimed_completed", False)) is True for row in attempts)})
    return stats


def write_stability(summary, directory):
    stats = per_case_statistics(summary["results"])
    summary["per_case"] = stats
    summary["flake_cases"] = [row["case_id"] for row in stats if row["flake"]]
    summary["flake_rate"] = len(summary["flake_cases"]) / len(stats) if stats else None
    header = ["case_id", "n", "passed", "failed", "pending", "pass_rate", "flake", "expected_outcome", "business_task_completed_count"]
    with (directory / "stability.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=header)
        writer.writeheader()
        writer.writerows(stats)
    table = ["# E2E stability", "", "A PASS for an expected rejection/resume contract is not business-task completion.", "",
             "| Case | N | Contract pass | Fail | Pending | Pass rate | Flake | Expected outcome | Business completed |",
             "| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |"]
    table += [f"| {row['case_id']} | {row['n']} | {row['passed']} | {row['failed']} | {row['pending']} | {row['pass_rate']:.1%} | {row['flake']} | {row['expected_outcome']} | {row['business_task_completed_count']} |" for row in stats]
    (directory / "stability.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    (directory / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def run_fixed_mock(args):
    from seetouch.evaluation.runner import execute_mock

    cases = [case for case in fixed_cases() if not args.case or case["id"] in args.case]
    for case in cases:
        case["max_steps"] = args.max_steps
    directory = args.results_dir / "fixed8-mock"
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("Mock output already contains evidence; choose a fresh --results-dir")
    directory.mkdir(parents=True, exist_ok=True)
    results = []
    for repeat in range(1, args.repeat + 1):
        for case in cases:
            try:
                row = execute_mock(case, repeat, directory)
                evidence = json.loads((directory / row["evidence_file"]).read_text(encoding="utf-8"))
                completed = evidence["result"]["completed"]
                result = {"case_id": row["run_id"], "profile_case_id": case["id"], "repeat_index": repeat,
                          "passed": row["status"] == "pass", "contract_result": row["status"],
                          "verification": row["reasons"], "evidence_file": row["evidence_file"],
                          "agent_claimed_completed": completed,
                          "business_task_completed": completed and row["status"] == "pass" and case["expected_terminal"] == "completed",
                          "expected_outcome": case["expected_terminal"]}
            except Exception as error:
                result = {"case_id": f"{case['id']}-r{repeat:02d}", "profile_case_id": case["id"], "repeat_index": repeat,
                          "passed": False, "contract_result": "fail", "verification": ["harness_error:" + type(error).__name__, str(error)],
                          "agent_claimed_completed": False, "business_task_completed": False,
                          "expected_outcome": case["expected_terminal"]}
            results.append(result)
            print(f"{result['case_id']}: {result['contract_result']} (expected={result['expected_outcome']})", flush=True)
    summary = {"mode": "mock", "metric_label": "mock_contract_pass_rate", "formal_acceptance": False,
               "profile_id": "legacy-six-plus-two-failures-v1", "case_ids": [case["id"] for case in cases],
               "repeat": args.repeat, "fixed_profile_complete": len(cases) == 8 and args.repeat >= 3,
               "srs46_complete": False, "task_success_rate": None,
               "passed": sum(row["passed"] for row in results), "failed": sum(row["contract_result"] == "fail" for row in results),
               "pending": sum(row["contract_result"] == "pending" for row in results), "results": results,
               "limitations": ["Deterministic application/model fixtures, no real ADB/phone/API execution",
                               "Expected user_denied outcomes are contract passes, not successful orders or duplicate sends",
                               "Legacy real-device six-case selectors remain separate and unexecuted in this run"]}
    summary["pass_rate"] = summary["passed"] / len(results) if results else None
    write_stability(summary, directory)
    print(f"report: {directory / 'report.json'} ({summary['passed']} contract passes, {summary['failed']} failed)")
    return 0 if not summary["failed"] and not summary["pending"] else 1
