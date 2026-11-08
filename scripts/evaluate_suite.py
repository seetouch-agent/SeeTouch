#!/usr/bin/env python3
"""One-command offline SRS suite; never connects a device or model API."""
from __future__ import annotations

import argparse
import importlib
import hashlib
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
from seetouch.evaluation.reports import make_report, write_report  # noqa: E402
from seetouch.evaluation.runner import execute_mock  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["mock", "adapter"], default="mock")
    parser.add_argument("--adapter", help="Explicit offline/local module:function(case,repeat,output)->evidence; never loaded by default")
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
    adapter = None
    if args.mode == "adapter":
        if not args.adapter or ":" not in args.adapter:
            parser.error("--mode adapter requires explicit --adapter module:function")
        module, name = args.adapter.split(":", 1)
        adapter = getattr(importlib.import_module(module), name)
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
            try:
                if adapter:
                    evidence = adapter(case, repeat, args.output)
                    if evidence.get("mode") != "adapter":
                        raise ValueError("Adapter evidence must declare mode=adapter")
                    verdict = check_evidence(case, evidence, reviews=reviews)
                    folder = args.output / "evidence"
                    folder.mkdir(exist_ok=True)
                    evidence_file = f"evidence/{case['id']}-r{repeat:02d}.json"
                    (args.output / evidence_file).write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
                    row = {"run_id": evidence["run_id"], "case_id": case["id"], "category": case["id"][0], "mode": "adapter",
                           **verdict, "metrics": evidence["metrics"], "evidence_file": evidence_file,
                           "terminal_reason": evidence["result"].get("terminal_reason")}
                else:
                    row = execute_mock(case, repeat, args.output, reviews=reviews)
            except Exception as error:
                # Preserve the full scheduled denominator even for harness crashes.
                row = {"run_id": f"{case['id']}-r{repeat:02d}", "case_id": case["id"], "category": case["id"][0], "mode": args.mode,
                       "status": "fail", "reasons": ["harness_error:" + type(error).__name__, str(error)],
                       "metrics": {"wall_seconds": 0, "model_step_seconds": [], "execution_step_seconds": [], "step_count": 0, "tokens": 0},
                       "evidence_sha256": "", "evidence_file": "", "terminal_reason": "harness_error"}
            rows.append(row)
            print(f"{row['run_id']} {row['status']}: {';'.join(row['reasons'])}", flush=True)
    report = make_report(protocol, rows, repeat=args.repeat, mode=args.mode,
                         selected_ids=[case["id"] for case in cases], baseline=baseline)
    report["suite_wall_seconds"] = time.perf_counter() - start
    import inspect
    from seetouch.core.runner import Runner
    from seetouch.safety.guard import Guard
    report["core_provenance"] = {"runner_file": inspect.getfile(Runner), "guard_file": inspect.getfile(Guard),
                                 "runner_sha256": hashlib.sha256(Path(inspect.getfile(Runner)).read_bytes()).hexdigest(),
                                 "guard_sha256": hashlib.sha256(Path(inspect.getfile(Guard)).read_bytes()).hexdigest(),
                                 "baseline_core_source": str(args.core_source) if args.core_source else None,
                                 "adaptation": "Omit unsupported optional constructor injections; no product-policy backport; unavailable restart API is pending/N/A"}
    if args.recheck:
        report["core_provenance"] = prior.get("core_provenance", {})
        report["rechecked_from"] = str(args.recheck.resolve())
    write_report(report, args.output)
    print(f"report={args.output.resolve() / 'report.json'} failures={len(report['failures'])} pending={len(report['pending'])}")
    return 1 if report["failures"] or (args.require_adjudicated and report["pending"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
