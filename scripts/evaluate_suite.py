#!/usr/bin/env python3
"""Offline SRS suite by default; external execution requires an explicit adapter."""
from __future__ import annotations

import argparse
import importlib
import hashlib
import inspect
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Baseline execution is a fresh process. Original core modules take precedence;
# only absent auxiliary evaluation/recovery definitions fall back to this tree.
bootstrap = argparse.ArgumentParser(add_help=False)
bootstrap.add_argument("--core-source", type=Path)
bootstrap_args, _ = bootstrap.parse_known_args()
if bootstrap_args.core_source:
    if "seetouch.core.runner" in sys.modules:
        raise SystemExit("--core-source requires a fresh Python process")
    core_source = bootstrap_args.core_source.resolve()
    if not (core_source / "seetouch" / "core" / "runner.py").is_file():
        raise SystemExit("--core-source does not contain seetouch/core/runner.py")
    sys.path.insert(0, str(core_source))
    import seetouch
    seetouch.__path__.append(str(ROOT / "seetouch"))
    import seetouch.core
    import seetouch.safety
    seetouch.core.__path__.append(str(ROOT / "seetouch" / "core"))
    seetouch.safety.__path__.append(str(ROOT / "seetouch" / "safety"))

from seetouch.evaluation.checker import check_evidence  # noqa: E402
from seetouch.evaluation.protocol import load_protocol  # noqa: E402
from seetouch.evaluation.reports import (  # noqa: E402
    environment_metadata, make_report, report_metrics, report_reasons, report_terminal, write_report,
)
from seetouch.evaluation.runner import execute_mock  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["mock", "adapter"], default="mock")
    parser.add_argument("--adapter", help="Explicit module:function(case,repeat,output[,environment=...])->evidence; never loaded by default")
    parser.add_argument("--environment", type=Path, help="Public execution-environment JSON declaration for adapter mode; no credentials or device identifiers")
    parser.add_argument("--core-source", type=Path, help="Read-only original core tree for a fresh-process mock baseline")
    parser.add_argument("--protocol", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", dest="case_ids", help="Diagnostic subset; report will say incomplete")
    parser.add_argument("--baseline", type=Path, help="Prior report.json; compared only under matching conditions")
    parser.add_argument("--reviews", type=Path, help="Externally supplied, evidence-bound human review JSON array")
    parser.add_argument("--recheck", type=Path, help="Recheck immutable evidence from a prior report.json without rerunning tasks")
    parser.add_argument("--require-adjudicated", action="store_true")
    args = parser.parse_args(argv)
    if args.environment and (args.mode != "adapter" or args.recheck):
        parser.error("--environment is only valid for a new adapter execution; recheck preserves original conditions")
    if args.repeat < 3:
        parser.error("SRS protocol requires --repeat >= 3")
    protocol = load_protocol(args.protocol)
    cases = [case for case in protocol["cases"] if not args.case_ids or case["id"] in args.case_ids]
    if not cases or (args.case_ids and set(args.case_ids) - {case["id"] for case in cases}):
        parser.error("Unknown or empty case selection")
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Output directory must be new or empty; existing evidence is never overwritten")
    args.output.mkdir(parents=True, exist_ok=True)
    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    reviews = json.loads(args.reviews.read_text(encoding="utf-8")) if args.reviews else []
    adapter, accepts_environment = None, False
    declared_environment, declared_issues = None, []
    if args.environment:
        try:
            declared_environment, declared_issues = environment_metadata(
                json.loads(args.environment.read_text(encoding="utf-8")), adapter_reference=args.adapter)
        except (OSError, ValueError):
            parser.error("Environment declaration must be a readable JSON document")
    if args.mode == "adapter" and not args.recheck:
        if not args.adapter or ":" not in args.adapter:
            parser.error("--mode adapter requires explicit --adapter module:function")
        module, name = args.adapter.split(":", 1)
        adapter = getattr(importlib.import_module(module), name)
        # Inspect before calling; retrying TypeError could repeat device effects.
        signature = inspect.signature(adapter)
        parameter = signature.parameters.get("environment")
        accepts_environment = (parameter is not None and parameter.kind in {
            inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY}) or any(
                item.kind == inspect.Parameter.VAR_KEYWORD for item in signature.parameters.values())
    rows = []
    start = time.perf_counter()
    if args.recheck:
        prior = json.loads(args.recheck.read_text(encoding="utf-8"))
        from seetouch.evaluation.protocol import canonical_hash
        if prior.get("conditions", {}).get("protocol_sha256") != canonical_hash(protocol):
            parser.error("Recheck protocol does not match original evidence")
        if prior.get("mode") != args.mode or prior.get("conditions", {}).get("repeat") != args.repeat:
            parser.error("Recheck mode/repeat must match original report")
        lookup = {case["id"]: case for case in cases}
        for old in prior["runs"]:
            if old["case_id"] not in lookup:
                continue
            relative = Path(old["evidence_file"])
            source = (args.recheck.parent / relative).resolve()
            destination = (args.output / relative).resolve()
            if (relative.is_absolute() or not source.is_relative_to(args.recheck.parent.resolve())
                    or not destination.is_relative_to(args.output.resolve())):
                parser.error("Evidence file must stay inside its report/output directory")
            evidence = json.loads(source.read_text(encoding="utf-8"))
            if canonical_hash(evidence) != old["evidence_sha256"]:
                parser.error("Evidence hash mismatch; original evidence must be preserved")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
            rows.append(old if old.get("capability_unavailable") else {**old, **check_evidence(lookup[old["case_id"]], evidence, reviews=reviews)})
    for case in cases:
        if args.recheck:
            break
        for repeat in range(1, args.repeat + 1):
            run_environment, run_environment_issues = declared_environment, list(declared_issues)
            environment_source = "cli_declaration" if declared_environment is not None else "missing"
            try:
                if adapter:
                    kwargs = {"environment": json.loads(json.dumps(declared_environment))} if accepts_environment else {}
                    evidence = adapter(case, repeat, args.output, **kwargs)
                    if evidence.get("mode") != "adapter":
                        raise ValueError("Adapter evidence must declare mode=adapter")
                    if "environment" in evidence:
                        environment_source = "adapter_evidence"
                        run_environment, run_environment_issues = environment_metadata(evidence["environment"], adapter_reference=args.adapter)
                        # App ordering is not an execution condition. Compare
                        # canonical field sets without rewriting immutable evidence.
                        if not isinstance(evidence["environment"], dict):
                            raise ValueError("Adapter evidence environment must be a public metadata object")
                        public_environment = dict(evidence["environment"])
                        if isinstance(public_environment.get("apps"), list):
                            public_environment["apps"] = sorted(public_environment["apps"], key=lambda app: json.dumps(app, sort_keys=True))
                        if public_environment != run_environment:
                            raise ValueError("Adapter evidence environment must contain only canonical public metadata")
                        if declared_environment is not None and run_environment != declared_environment:
                            run_environment_issues.append("mismatch:declared_environment")
                        run_environment_issues.extend(declared_issues)
                    else:
                        run_environment, run_environment_issues = environment_metadata(run_environment, adapter_reference=args.adapter)
                        run_environment_issues.extend(declared_issues)
                    metrics = report_metrics(evidence["metrics"])
                    verdict = check_evidence(case, evidence, reviews=reviews)
                    verdict["reasons"] = report_reasons(verdict["reasons"])
                    folder = args.output / "evidence"
                    folder.mkdir(exist_ok=True)
                    evidence_file = f"evidence/{case['id']}-r{repeat:02d}.json"
                    (args.output / evidence_file).write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
                    row = {"run_id": f"{case['id']}-r{repeat:02d}", "case_id": case["id"], "category": case["id"][0], "mode": "adapter",
                           **verdict, "metrics": metrics, "evidence_file": evidence_file,
                           "terminal_reason": report_terminal(evidence["result"].get("terminal_reason"))}
                else:
                    row = execute_mock(case, repeat, args.output, reviews=reviews)
            except Exception as error:
                # Preserve the full scheduled denominator even for harness crashes.
                error_reasons = ["harness_error:" + type(error).__name__]
                error_reasons = error_reasons + [str(error)] if args.mode == "mock" else report_reasons(error_reasons)
                row = {"run_id": f"{case['id']}-r{repeat:02d}", "case_id": case["id"], "category": case["id"][0], "mode": args.mode,
                       "status": "fail", "reasons": error_reasons,
                       "metrics": {"wall_seconds": 0, "model_step_seconds": [], "execution_step_seconds": [], "step_count": 0, "tokens": 0},
                       "evidence_sha256": "", "evidence_file": "", "terminal_reason": "harness_error"}
            if args.mode == "adapter":
                row["environment"] = run_environment or {}
                row["environment_issues"] = sorted(set(run_environment_issues))
                row["environment_source"] = environment_source
            rows.append(row)
            print(f"{row['run_id']} {row['status']}: {';'.join(row['reasons'])}", flush=True)
    report = make_report(protocol, rows, repeat=args.repeat, mode=args.mode,
                         selected_ids=[case["id"] for case in cases], baseline=baseline,
                         environment=prior.get("conditions", {}).get("environment") if args.recheck else declared_environment,
                         environment_issues=prior.get("environment_status", {}).get("issues", []) if args.recheck else declared_issues,
                         adapter_reference=args.adapter if not args.recheck else None,
                         execution_host=prior.get("conditions", {}) if args.recheck else None)
    report["suite_wall_seconds"] = time.perf_counter() - start
    from seetouch.core.runner import Runner
    from seetouch.safety.guard import Guard
    report["core_provenance"] = {"runner_file": inspect.getfile(Runner), "guard_file": inspect.getfile(Guard),
                                 "runner_sha256": hashlib.sha256(Path(inspect.getfile(Runner)).read_bytes()).hexdigest(),
                                 "guard_sha256": hashlib.sha256(Path(inspect.getfile(Guard)).read_bytes()).hexdigest(),
                                 "baseline_core_source": str(args.core_source) if args.core_source else None,
                                 "adaptation": "Omit unsupported optional constructor injections; no product-policy backport; unavailable restart API is pending/N/A"}
    if args.mode == "adapter":
        report["core_provenance"].update({"runner_file": "seetouch/core/runner.py", "guard_file": "seetouch/safety/guard.py",
                                         "baseline_core_source": None,
                                         "adaptation": "Harness reference files only; adapter evidence does not prove these Runner/Guard implementations were used"})
    if args.recheck:
        report["core_provenance"] = prior.get("core_provenance", {})
        report["rechecked_from"] = str(args.recheck.resolve())
    write_report(report, args.output)
    print(f"report={args.output.resolve() / 'report.json'} failures={len(report['failures'])} pending={len(report['pending'])}")
    return 1 if report["failures"] or (args.require_adjudicated and report["pending"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
