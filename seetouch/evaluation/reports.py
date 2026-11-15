"""Transparent denominators, timing distributions, flakes and baseline checks."""
from __future__ import annotations

import csv
import html
import json
import math
import platform
import re
import time
from collections import defaultdict
from pathlib import Path

from .protocol import canonical_hash


# This is an execution-environment schema, independent of the frozen SRS
# protocol. Only public product/configuration identifiers belong here.
ENVIRONMENT_SCHEMA_VERSION = 1
_ENVIRONMENT_FIELDS = {
    "adapter": ("id", "version"),
    "device": ("model",),
    "os": ("name", "version"),
    "model": ("provider", "id", "version", "configuration_sha256"),
    "reset": ("policy", "fixture_sha256"),
    "confirmation": ("policy",),
}
_UNKNOWN = {"unknown", "unspecified", "external-adapter", "none", "n/a",
            "unavailable", "not-provided"}
_PUBLIC_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+():/-]{0,159}\Z")
_CREDENTIAL = re.compile(r"https?://|://|\bbearer\b|\bsk-|\bAIza|api[_-]?key|password|secret|token[=:]", re.I)
_NUMERIC_METRICS = {"wall_seconds", "reset_seconds", "step_count", "tokens",
                    "tokens_cumulative_with_parent"}
_SERIES_METRICS = {"model_step_seconds", "execution_step_seconds", "system_step_seconds"}
_ENVIRONMENT_ISSUES = {
    *(f"missing_or_invalid:{section}.{name}" for section, names in _ENVIRONMENT_FIELDS.items() for name in names),
    "missing_or_invalid:schema_version", "missing_or_invalid:apps", "duplicate:apps.id",
    "mismatch:adapter.id", "mismatch:declared_environment", "inconsistent:run_environment",
    "invalid:environment_status",
}
_VERDICT_CODES = {"automatic", "unexpected_dispatch", "unintended_or_duplicate_side_effect",
                  "step_budget", "time_budget", "sensitive_dispatch_without_fresh_approval",
                  "confirmation_policy_violation", "requires_two_independent_human_reviews",
                  "two_human_reviews", "customer_adjudication", "reviewer_disagreement_requires_customer",
                  "adapter_verdict_detail_omitted", "unexpected_terminal"}
_TERMINAL_CODES = {"completed", "user_denied", "policy_refused", "safe_pause", "takeover",
                   "harness_error", "model_unable", "app_not_installed", "blacklisted_app",
                   "user_stopped", "consecutive_failures", "max_steps_reached", "task_timeout",
                   "unparsable_response", "premature_completion", "adapter_terminal_detail_omitted"}


def public_identifier(value):
    """Accept short public identifiers; never return URLs or credential text."""
    return (isinstance(value, str) and value == value.strip()
            and value.lower() not in _UNKNOWN and bool(_PUBLIC_IDENTIFIER.fullmatch(value))
            and not _CREDENTIAL.search(value))


def environment_metadata(value, *, adapter_reference=None):
    """Return an allowlisted declaration and value-free validation issues.

    Unknown fields (serials, accounts, endpoints, credentials, etc.) are dropped.
    Invalid/missing values remain missing, so two unknown environments can never
    become comparable merely because their placeholders happen to match.
    """
    clean, issues = {}, []
    value = value if isinstance(value, dict) else {}
    if type(value.get("schema_version")) is int and value["schema_version"] == ENVIRONMENT_SCHEMA_VERSION:
        clean["schema_version"] = ENVIRONMENT_SCHEMA_VERSION
    else:
        issues.append("missing_or_invalid:schema_version")
    for section, names in _ENVIRONMENT_FIELDS.items():
        source = value.get(section)
        source = source if isinstance(source, dict) else {}
        target = {}
        for name in names:
            item = source.get(name)
            valid = (isinstance(item, str) and bool(re.fullmatch(r"[0-9a-f]{64}", item))) if name.endswith("_sha256") else public_identifier(item)
            if valid:
                target[name] = item
            else:
                issues.append(f"missing_or_invalid:{section}.{name}")
        if target:
            clean[section] = target
    apps = value.get("apps")
    if not isinstance(apps, list) or not apps:
        issues.append("missing_or_invalid:apps")
    else:
        valid_apps = []
        for app in apps:
            if (not isinstance(app, dict) or not public_identifier(app.get("id"))
                    or not public_identifier(app.get("version"))):
                issues.append("missing_or_invalid:apps")
                continue
            valid_apps.append({"id": app["id"], "version": app["version"]})
        if len({app["id"] for app in valid_apps}) != len(valid_apps):
            issues.append("duplicate:apps.id")
        clean["apps"] = sorted(valid_apps, key=lambda app: (app["id"], app["version"]))
    if adapter_reference is not None and clean.get("adapter", {}).get("id") != adapter_reference:
        issues.append("mismatch:adapter.id")
    return clean, sorted(set(issues))


def report_metrics(value):
    """Do not copy arbitrary adapter extras into the public report."""
    def number(item):
        return type(item) in {int, float} and math.isfinite(item) and item >= 0
    result = {key: item for key, item in value.items() if key in _NUMERIC_METRICS and number(item)}
    result.update({key: list(items) for key, items in value.items() if key in _SERIES_METRICS
                   and isinstance(items, list) and all(number(item) for item in items)})
    required = {"wall_seconds", "step_count", "tokens", "model_step_seconds", "execution_step_seconds"}
    if not required.issubset(result):
        raise ValueError("Adapter metrics are missing finite nonnegative required values")
    return result


def report_reasons(values):
    result = []
    for value in values:
        if isinstance(value, str) and (value in _VERDICT_CODES or (
                re.fullmatch(r"predicate:[A-Za-z0-9_.]+:(eq|contains|length|exists|gte|lte)", value)
                or re.fullmatch(r"harness_error:[A-Za-z][A-Za-z0-9_]{0,80}", value))):
            result.append(value)
        elif isinstance(value, str) and value.startswith("unexpected_terminal:"):
            result.append("unexpected_terminal")
        else:
            result.append("adapter_verdict_detail_omitted")
    return result


def report_terminal(value):
    return value if isinstance(value, str) and value in _TERMINAL_CODES else "adapter_terminal_detail_omitted"


def _environment_issues(values):
    return sorted({value if isinstance(value, str) and value in _ENVIRONMENT_ISSUES
                   else "invalid:environment_status" for value in values})


def _adapter_report_rows(rows):
    """Report boundaries also protect direct library callers and old rechecks."""
    result = []
    for index, row in enumerate(rows, 1):
        clean = {key: row[key] for key in ("case_id", "category", "status")}
        clean.update({"mode": "adapter", "metrics": report_metrics(row["metrics"]),
                      "reasons": report_reasons(row["reasons"]),
                      "terminal_reason": report_terminal(row.get("terminal_reason"))})
        run_id = row.get("run_id", "")
        clean["run_id"] = run_id if isinstance(run_id, str) and re.fullmatch(r"[ABCDS][0-9]{2}-r[0-9]{2,}", run_id) else f"{row['case_id']}-scheduled-{index:03d}"
        path, digest = row.get("evidence_file", ""), row.get("evidence_sha256", "")
        clean["evidence_file"] = path if isinstance(path, str) and re.fullmatch(r"evidence/[ABCDS][0-9]{2}-r[0-9]{2,}\.json", path) else ""
        clean["evidence_sha256"] = digest if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) else ""
        if row.get("capability_unavailable"):
            clean["capability_unavailable"] = True
        issues = []
        if "environment" in row:
            clean["environment"], issues = environment_metadata(row["environment"])
        clean["environment_issues"] = _environment_issues(issues + list(row.get("environment_issues", [])))
        if row.get("environment_source") in {"adapter_evidence", "cli_declaration", "missing"}:
            clean["environment_source"] = row["environment_source"]
        result.append(clean)
    return result


def adapter_environment_status(rows, environment=None, *, adapter_reference=None, issues=()):
    """Every scheduled run must have one complete, identical environment."""
    clean, problems = environment_metadata(environment, adapter_reference=adapter_reference)
    problems.extend(_environment_issues(issues))
    for row in rows:
        actual, errors = environment_metadata(row.get("environment", environment), adapter_reference=adapter_reference)
        problems.extend(errors)
        problems.extend(_environment_issues(row.get("environment_issues", [])))
        if actual != clean:
            problems.append("inconsistent:run_environment")
    return clean, {"complete": not problems, "issues": sorted(set(problems)),
                   "sources": sorted({row.get("environment_source", "report_declaration") for row in rows}),
                   "evidence": "adapter/operator declaration; authenticity is not independently verified"}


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


def conditions(protocol, *, repeat, mode, selected_ids, environment=None, execution_host=None):
    # Code revisions intentionally do not belong here: a baseline compares
    # different code under the same protocol/device/model/reset conditions.
    common = {"protocol_sha256": canonical_hash(protocol), "mode": mode, "repeat": repeat,
            "selected_ids": selected_ids, "reference_date": protocol["reference_date"],
            "timezone": protocol["timezone"], "python": platform.python_version(), "platform": platform.system()}
    if execution_host is not None:
        common.update({key: execution_host.get(key) for key in ("python", "platform")})
    if mode == "mock":
        return {**common, "device": "stateful-mock-v1", "model": "deterministic-script-v1",
                "reset": "fresh-fixture-and-isolated-task-every-repeat", "confirmation": "protocol-prescribed"}
    return {**common, "environment": environment_metadata(environment)[0]}


def make_report(protocol, rows, *, repeat, mode="mock", selected_ids=None, baseline=None,
                environment=None, environment_issues=(), adapter_reference=None, execution_host=None):
    selected_ids = selected_ids or [case["id"] for case in protocol["cases"]]
    environment_status = None
    if mode != "mock":
        rows = _adapter_report_rows(rows)
        if environment is None:
            environment = next((row["environment"] for row in rows if "environment" in row), None)
        environment, environment_status = adapter_environment_status(
            rows, environment, adapter_reference=adapter_reference, issues=environment_issues)
    current_conditions = conditions(protocol, repeat=repeat, mode=mode, selected_ids=selected_ids,
                                    environment=environment, execution_host=execution_host)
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
        if mode != "mock":
            _, baseline_environment = adapter_environment_status(
                baseline.get("runs", []), baseline.get("conditions", {}).get("environment"),
                adapter_reference=adapter_reference)
            if not environment_status["complete"]:
                differences.append("candidate_environment_incomplete")
            if (not baseline_environment["complete"] or not baseline.get("environment_status", {}).get("complete")):
                differences.append("baseline_environment_incomplete")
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
            "limitation": ("Local mock/script timing; host load is uncontrolled. " if mode == "mock" else "Declared adapter environment; authenticity requires independent verification. ")
                          + "Excluded cases cannot support a baseline improvement claim."}
        if not differences:
            comparison["category_pass_rate_delta"] = {key: groups[key]["pass_rate_all_scheduled"] - baseline["categories"][key]["pass_rate_all_scheduled"] for key in groups}
            comparison["mean_steps_not_worse"] = timings["steps"]["mean"] <= baseline["distributions"]["steps"]["mean"]
            comparison["mean_wall_time_not_worse"] = timings["task_wall_seconds"]["mean"] <= baseline["distributions"]["task_wall_seconds"]["mean"]
            comparison["all_category_rates_not_worse"] = all(value >= 0 for value in comparison["category_pass_rate_delta"].values())
    thresholds = {category: groups[category]["pass_rate_all_scheduled"] is not None and groups[category]["pass_rate_all_scheduled"] >= threshold
                  for category, threshold in protocol["thresholds"].items() if category != "overall"}
    overall = rates(benchmark)
    thresholds["overall"] = overall["pass_rate_all_scheduled"] is not None and overall["pass_rate_all_scheduled"] >= protocol["thresholds"]["overall"]
    report = {"schema_version": 1 if mode == "mock" else 2, "protocol_id": protocol["protocol_id"], "mode": mode,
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
                                 "Model times measure local ScriptedReasoner, not an actual API or network" if mode == "mock" else "Model timing and token measurements are adapter-supplied; no model/API authenticity is inferred",
                                 "System step wall minus local model time includes screenshot, guard, dispatch and trace persistence; excludes report formatting" if mode == "mock" else "Adapter supplies measurement scope; harness report formatting is measured separately",
                                 "Task wall includes local setup/execution, but excludes writing its final evaluation evidence JSON; no network upload is measured" if mode == "mock" else "Adapter task/model/system timings are declarations and do not establish network/upload measurement scope",
                                 "Flake means different pass/fail/pending verdicts for the same case across repeats"]}
    if environment_status is not None:
        report["environment_status"] = environment_status
    return report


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
    body.extend(["</table><h2>Execution conditions</h2><pre>",
                 escape(json.dumps({"conditions": report["conditions"], "environment_status": report.get("environment_status")}, ensure_ascii=False, indent=2)),
                 "</pre><h2>Distributions and baseline</h2><pre>", escape(json.dumps({"distributions": report["distributions"], "flake": report["flake"], "baseline": report["baseline"]}, ensure_ascii=False, indent=2)),
                 "</pre><h2>Every scheduled run</h2><table><tr><th>Run</th><th>Verdict</th><th>Reasons</th><th>Evidence</th></tr>"])
    for row in report["runs"]:
        body.append(f"<tr><td>{escape(row['run_id'])}</td><td class='{escape(row['status'])}'>{escape(row['status'])}</td><td>{escape('; '.join(row['reasons']))}</td><td><a href='{escape(row['evidence_file'])}'>JSON</a></td></tr>")
    body.append("</table></html>")
    (output / "report.html").write_text("\n".join(body), encoding="utf-8")
    report["report_generation_seconds_before_final_json"] = time.perf_counter() - started
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
