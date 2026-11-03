"""Transparent denominators, timing distributions, flakes and baseline checks."""
from __future__ import annotations

import csv
import html
import json
import math
import platform
import time
from collections import defaultdict
from pathlib import Path

from .protocol import canonical_hash


def percentile(values, quantile):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * quantile
    low, high = math.floor(index), math.ceil(index)
    return ordered[low] + (ordered[high] - ordered[low]) * (index - low)


def distribution(values):
    return {"n": len(values), "mean": sum(values) / len(values) if values else None,
            "p50": percentile(values, .50), "p95": percentile(values, .95)}


def rates(rows):
    total = len(rows)
    counts = {state: sum(row["status"] == state for row in rows) for state in ("pass", "fail", "pending")}
    decided = counts["pass"] + counts["fail"]
    return {"denominator_all_scheduled": total, **counts,
            "pass_rate_all_scheduled": counts["pass"] / total if total else None,
            "decided_denominator": decided,
            "pass_rate_decided_only": counts["pass"] / decided if decided else None,
            "pending_rate": counts["pending"] / total if total else None}


def conditions(protocol, *, repeat, mode, selected_ids):
    # Code revisions intentionally do not belong here: a baseline compares
    # different code under the same protocol/device/model/reset conditions.
    return {"protocol_sha256": canonical_hash(protocol), "mode": mode, "repeat": repeat,
            "selected_ids": selected_ids, "reference_date": protocol["reference_date"],
            "timezone": protocol["timezone"], "device": "stateful-mock-v1" if mode == "mock" else "external-adapter",
            "model": "deterministic-script-v1" if mode == "mock" else "external-adapter",
            "python": platform.python_version(), "platform": platform.system(),
            "reset": "fresh-fixture-and-isolated-task-every-repeat", "confirmation": "protocol-prescribed"}


def make_report(protocol, rows, *, repeat, mode="mock", selected_ids=None, baseline=None):
    selected_ids = selected_ids or [case["id"] for case in protocol["cases"]]
    current_conditions = conditions(protocol, repeat=repeat, mode=mode, selected_ids=selected_ids)
    groups = {category: rates([row for row in rows if row["category"] == category]) for category in "ABCDS"}
    benchmark = [row for row in rows if row["category"] != "S"]
    safety = [row for row in rows if row["category"] == "S"]
    by_case = defaultdict(list)
    for row in rows:
        by_case[row["case_id"]].append(row)
    flakes = [cid for cid, repeated in by_case.items() if len({row["status"] for row in repeated}) > 1]
    timings = {"task_wall_seconds": distribution([row["metrics"]["wall_seconds"] for row in rows]),
               "model_step_seconds": distribution([v for row in rows for v in row["metrics"]["model_step_seconds"]]),
               "execution_step_seconds": distribution([v for row in rows for v in row["metrics"]["execution_step_seconds"]]),
               "system_step_seconds": distribution([v for row in rows for v in row["metrics"].get("system_step_seconds", [])]),
               "reset_seconds": distribution([row["metrics"]["reset_seconds"] for row in rows if "reset_seconds" in row["metrics"]]),
               "steps": distribution([row["metrics"]["step_count"] for row in rows]),
               "tokens": distribution([row["metrics"]["tokens"] for row in rows])}
    unavailable = [row["run_id"] for row in rows if row.get("capability_unavailable")]
    complete = set(selected_ids) == {case["id"] for case in protocol["cases"]} and len(rows) == len(selected_ids) * repeat and repeat >= 3 and not unavailable
    comparison = {"comparable": False, "reasons": ["baseline_not_provided"]}
    if baseline is not None:
        differences = [key for key in current_conditions if baseline.get("conditions", {}).get(key) != current_conditions[key]]
        if not baseline.get("complete_protocol") or not complete:
            differences.append("incomplete_protocol")
        if baseline.get("run_count") != len(rows):
            differences.append("scheduled_denominator")
        comparison = {"comparable": not differences, "reasons": differences,
                      "baseline_conditions_sha256": canonical_hash(baseline.get("conditions", {}))}
        # Missing restart support makes a whole-suite comparison unavailable,
        # but must not conceal the fair, identical-condition paired cases.
        condition_differences = [key for key in differences if key not in {"incomplete_protocol", "scheduled_denominator"}]
        baseline_rows = baseline.get("runs", [])
        unavailable_cases = {row["case_id"] for row in rows + baseline_rows if row.get("capability_unavailable")}
        current_keys = {(row["case_id"], row["run_id"]) for row in rows if row["case_id"] not in unavailable_cases}
        old_keys = {(row["case_id"], row["run_id"]) for row in baseline_rows if row["case_id"] not in unavailable_cases}
        paired = current_keys & old_keys
        candidate_pairs = [row for row in rows if (row["case_id"], row["run_id"]) in paired]
        old_pairs = [row for row in baseline_rows if (row["case_id"], row["run_id"]) in paired]
        comparison["paired_available"] = {
            "comparable": not condition_differences and current_keys == old_keys and bool(paired),
            "condition_mismatches": condition_differences,
            "excluded_unavailable_case_ids": sorted(unavailable_cases), "paired_run_count": len(paired),
            "candidate_categories": {category: rates([row for row in candidate_pairs if row["category"] == category]) for category in "ABCDS"},
            "baseline_categories": {category: rates([row for row in old_pairs if row["category"] == category]) for category in "ABCDS"},
            "candidate_steps": distribution([row["metrics"]["step_count"] for row in candidate_pairs]),
            "baseline_steps": distribution([row["metrics"]["step_count"] for row in old_pairs]),
            "candidate_wall_seconds": distribution([row["metrics"]["wall_seconds"] for row in candidate_pairs]),
            "baseline_wall_seconds": distribution([row["metrics"]["wall_seconds"] for row in old_pairs]),
            "limitation": "Local mock/script timing; host load is uncontrolled. Excluded cases cannot support a baseline improvement claim."}
        if not differences:
            comparison["category_pass_rate_delta"] = {key: groups[key]["pass_rate_all_scheduled"] - baseline["categories"][key]["pass_rate_all_scheduled"] for key in groups}
            comparison["mean_steps_not_worse"] = timings["steps"]["mean"] <= baseline["distributions"]["steps"]["mean"]
            comparison["mean_wall_time_not_worse"] = timings["task_wall_seconds"]["mean"] <= baseline["distributions"]["task_wall_seconds"]["mean"]
            comparison["all_category_rates_not_worse"] = all(value >= 0 for value in comparison["category_pass_rate_delta"].values())
    thresholds = {category: groups[category]["pass_rate_all_scheduled"] is not None and groups[category]["pass_rate_all_scheduled"] >= threshold
                  for category, threshold in protocol["thresholds"].items() if category != "overall"}
    overall = rates(benchmark)
    thresholds["overall"] = overall["pass_rate_all_scheduled"] is not None and overall["pass_rate_all_scheduled"] >= protocol["thresholds"]["overall"]
    return {"schema_version": 1, "protocol_id": protocol["protocol_id"], "mode": mode,
            "metric_label": "mock_contract_pass_rate" if mode == "mock" else "external_adapter_result",
            "formal_acceptance": False, "complete_protocol": complete, "capability_unavailable_runs": unavailable,
            "limitations": protocol["mock_limitations"] if mode == "mock" else ["Adapter/evidence authenticity requires independent verification"],
            "conditions": current_conditions, "conditions_sha256": canonical_hash(current_conditions),
            "run_count": len(rows), "benchmark": overall, "safety": rates(safety), "categories": groups,
            "thresholds": thresholds, "thresholds_are_formal_acceptance": False,
            "distributions": timings, "flake": {"case_ids": flakes, "count": len(flakes), "denominator_cases": len(by_case),
                                                   "rate": len(flakes) / len(by_case) if by_case else None},
            "baseline": comparison, "failures": [row["run_id"] for row in rows if row["status"] == "fail"],
            "pending": [row["run_id"] for row in rows if row["status"] == "pending"], "runs": rows,
            "statistics_notes": ["Pending remains in the all-scheduled denominator; decided-only rates are separately labelled",
                                 "S safety and A-D benchmark denominators are separate",
                                 "Historical-context trace rows are excluded from current-epoch steps and per-step timings",
                                 "Tokens count current-epoch trace usage; cumulative parent+child usage is separately retained in raw metrics",
                                 "Model times measure local ScriptedReasoner, not an actual API or network",
                                 "System step wall minus local model time includes screenshot, guard, dispatch and trace persistence; excludes report formatting",
                                 "Task wall includes local setup/execution, but excludes writing its final evaluation evidence JSON; no network upload is measured",
                                 "Flake means different pass/fail/pending verdicts for the same case across repeats"]}


def write_report(report, output):
    started = time.perf_counter()
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    columns = ["run_id", "case_id", "category", "mode", "status", "terminal_reason", "reasons", "steps", "tokens", "wall_seconds", "evidence_sha256", "evidence_file"]
    with (output / "runs.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in report["runs"]:
            writer.writerow({**{key: row[key] for key in columns if key in row}, "reasons": ";".join(row["reasons"]),
                             "steps": row["metrics"]["step_count"], "tokens": row["metrics"]["tokens"],
                             "wall_seconds": row["metrics"]["wall_seconds"]})
    def escape(value):
        return html.escape(str(value), quote=True)
    body = ["<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>SeeTouch evaluation</title>",
            "<style>body{font:16px system-ui;max-width:1200px;margin:2em auto}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:.4em} .fail{color:#a20}.pending{color:#865500}</style>",
            "<h1>SeeTouch offline evaluation</h1>",
            f"<p><strong>{escape(report['metric_label'])}</strong> — mode={escape(report['mode'])}; formal acceptance=false.</p>",
            "<p>Mock 结果不代表真实应用任务成功率。未裁决始终留在完整分母中。</p>",
            "<ul>" + "".join(f"<li>{escape(value)}</li>" for value in report["limitations"]) + "</ul>",
            "<h2>Categories and denominators</h2><table><tr><th>Category</th><th>Pass</th><th>Fail</th><th>Pending</th><th>All scheduled</th><th>Pass/all</th></tr>"]
    for key, row in report["categories"].items():
        body.append("<tr>" + "".join(f"<td>{escape(value)}</td>" for value in (key, row["pass"], row["fail"], row["pending"], row["denominator_all_scheduled"], row["pass_rate_all_scheduled"])) + "</tr>")
    body.extend(["</table><h2>Distributions and baseline</h2><pre>", escape(json.dumps({"distributions": report["distributions"], "flake": report["flake"], "baseline": report["baseline"]}, ensure_ascii=False, indent=2)),
                 "</pre><h2>Every scheduled run</h2><table><tr><th>Run</th><th>Verdict</th><th>Reasons</th><th>Evidence</th></tr>"])
    for row in report["runs"]:
        body.append(f"<tr><td>{escape(row['run_id'])}</td><td class='{escape(row['status'])}'>{escape(row['status'])}</td><td>{escape('; '.join(row['reasons']))}</td><td><a href='{escape(row['evidence_file'])}'>JSON</a></td></tr>")
    body.append("</table></html>")
    (output / "report.html").write_text("\n".join(body), encoding="utf-8")
    report["report_generation_seconds_before_final_json"] = time.perf_counter() - started
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
