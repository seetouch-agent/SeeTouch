"""Synthetic environment/report contracts; never run a Mock or real device."""
from __future__ import annotations

import copy
import json
import platform
import sys
import types

import pytest

from scripts import evaluate_suite as cli
from seetouch.evaluation.protocol import canonical_hash, load_protocol
from seetouch.evaluation.reports import environment_metadata, make_report, write_report


ADAPTER_REFERENCE = "synthetic_environment_adapter:execute"
SYNTHETIC_SECRET = "SYNTHETIC-ONLY-TOKEN-DO-NOT-PUBLISH"
SYNTHETIC_URL = "https://user:pass@host.invalid/v1?api_key=" + SYNTHETIC_SECRET


@pytest.fixture
def protocol():
    # Loading the frozen definitions does not execute any of their fixtures.
    return load_protocol()


@pytest.fixture
def environment():
    return {
        "schema_version": 1,
        "adapter": {"id": ADAPTER_REFERENCE, "version": "1.2.3"},
        "device": {"model": "Synthetic Phone Model"},
        "os": {"name": "Android", "version": "14"},
        "apps": [
            {"id": "com.example.weather", "version": "2.0"},
            {"id": "com.example.settings", "version": "1.0"},
        ],
        "model": {
            "provider": "synthetic-provider",
            "id": "synthetic-model",
            "version": "2026-11-12",
            "configuration_sha256": "a" * 64,
        },
        "reset": {"policy": "fresh-test-fixture-v1", "fixture_sha256": "b" * 64},
        "confirmation": {"policy": "human-per-action-v1"},
    }


def _metrics():
    return {"wall_seconds": 1.5, "reset_seconds": 0.25,
            "model_step_seconds": [0.1], "execution_step_seconds": [0.2],
            "system_step_seconds": [0.3], "step_count": 1, "tokens": 5}


def _rows(protocol, *, mode="adapter", environment=None):
    rows = []
    for case in protocol["cases"]:
        for repeat in range(1, 4):
            run_id = f"{case['id']}-r{repeat:02d}"
            pending = case["id"] in {"B04", "B07"}
            row = {"run_id": run_id, "case_id": case["id"],
                   "category": case["id"][0], "mode": mode,
                   "status": "pending" if pending else "pass",
                   "reasons": ["requires_two_independent_human_reviews" if pending else "automatic"],
                   "metrics": _metrics(), "evidence_sha256": "c" * 64,
                   "evidence_file": f"evidence/{run_id}.json", "terminal_reason": "completed"}
            if environment is not None:
                row["environment"] = copy.deepcopy(environment)
            rows.append(row)
    return rows


def _adapter_report(protocol, environment, *, baseline=None, rows=None):
    return make_report(protocol, _rows(protocol, environment=environment) if rows is None else rows,
                       repeat=3, mode="adapter", environment=environment,
                       adapter_reference=ADAPTER_REFERENCE, baseline=baseline)


def _change(document, path, value, *, delete=False):
    parts = path.split(".")
    target = document
    for part in parts[:-1]:
        target = target[int(part)] if isinstance(target, list) else target[part]
    key = int(parts[-1]) if isinstance(target, list) else parts[-1]
    if delete:
        del target[key]
    else:
        target[key] = value


def _evidence(case, repeat, *, environment=None):
    evidence = {"mode": "adapter", "run_id": f"{case['id']}-r{repeat:02d}",
                "metrics": _metrics(), "state": {"facts": {}, "side_effects": []},
                "result": {"completed": True, "terminal_reason": "completed",
                           "total_steps": 1, "elapsed_seconds": 1.5}}
    if environment is not None:
        evidence["environment"] = copy.deepcopy(environment)
    return evidence


def _install_adapter(monkeypatch, execute):
    module = types.ModuleType(ADAPTER_REFERENCE.split(":", 1)[0])
    execute.__module__ = module.__name__
    module.execute = execute
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(cli, "execute_mock", lambda *args, **kwargs: pytest.fail("No Mock execution is allowed"))
    monkeypatch.setattr(cli, "check_evidence", lambda case, evidence, **kwargs: {
        "status": "pass", "reasons": ["automatic"], "evidence_sha256": canonical_hash(evidence)})


def _run_cli(tmp_path, *, name, environment=None, extra=()):
    output = tmp_path / name
    arguments = ["--mode", "adapter", "--adapter", ADAPTER_REFERENCE,
                 "--case", "A01", "--repeat", "3", "--output", str(output)]
    if environment is not None:
        declaration = tmp_path / f"{name}-environment.json"
        declaration.write_text(json.dumps(environment), encoding="utf-8")
        arguments.extend(["--environment", str(declaration)])
    result = cli.main([*arguments, *extra])
    return result, json.loads((output / "report.json").read_text(encoding="utf-8")), output


def test_matching_complete_environment_preserves_denominators_and_statistics(protocol, environment):
    clean, issues = environment_metadata(environment, adapter_reference=ADAPTER_REFERENCE)
    assert not issues
    assert clean["apps"] == sorted(environment["apps"], key=lambda app: app["id"])
    baseline = _adapter_report(protocol, environment)
    candidate = _adapter_report(protocol, environment, baseline=baseline)
    assert candidate["schema_version"] == 2
    assert candidate["environment_status"]["complete"]
    assert candidate["conditions"]["environment"] == clean
    assert candidate["conditions_sha256"] == canonical_hash(candidate["conditions"])
    assert candidate["complete_protocol"] and candidate["run_count"] == 138
    assert candidate["benchmark"]["denominator_all_scheduled"] == 90
    assert candidate["benchmark"]["pending"] == 6
    assert candidate["benchmark"]["pass_rate_all_scheduled"] == 84 / 90
    assert candidate["safety"]["denominator_all_scheduled"] == 48
    assert candidate["distributions"]["steps"]["mean"] == 1
    assert candidate["baseline"]["comparable"]
    assert candidate["baseline"]["paired_available"]["comparable"]
    assert candidate["baseline"]["paired_available"]["paired_run_count"] == 138
    assert set(candidate["baseline"]["category_pass_rate_delta"].values()) == {0}
    assert candidate["formal_acceptance"] is False


@pytest.mark.parametrize("path,value", [
    ("adapter.id", "other_adapter:execute"), ("adapter.version", "1.2.4"),
    ("device.model", "Other Synthetic Phone"), ("os.name", "OtherOS"),
    ("os.version", "15"), ("apps.0.id", "com.example.other"),
    ("apps.0.version", "2.1"), ("model.provider", "other-provider"),
    ("model.id", "other-model"), ("model.version", "2026-11-13"),
    ("model.configuration_sha256", "d" * 64), ("reset.policy", "different-reset"),
    ("reset.fixture_sha256", "e" * 64), ("confirmation.policy", "different-confirmation"),
])
def test_changed_environment_blocks_whole_and_paired_comparison(protocol, environment, path, value):
    baseline = _adapter_report(protocol, environment)
    changed = copy.deepcopy(environment)
    _change(changed, path, value)
    compared = _adapter_report(protocol, changed, baseline=baseline)
    assert not compared["baseline"]["comparable"]
    assert not compared["baseline"]["paired_available"]["comparable"]
    assert compared["baseline"]["reasons"]


@pytest.mark.parametrize("path,value", [
    *[(path, "DELETE") for path in (
        "schema_version", "adapter.id", "adapter.version", "device.model", "os.name",
        "os.version", "apps.0.id", "apps.0.version", "model.provider", "model.id",
        "model.version", "model.configuration_sha256", "reset.policy",
        "reset.fixture_sha256", "confirmation.policy")],
    ("model.id", None), ("model.id", ""), ("model.id", "unknown"),
    ("model.id", "external-adapter"), ("model.configuration_sha256", "A" * 64),
    ("reset.fixture_sha256", "not-a-digest"), ("apps", []),
])
def test_identically_missing_or_placeholder_conditions_never_compare(protocol, environment, path, value):
    missing = copy.deepcopy(environment)
    _change(missing, path, value, delete=value == "DELETE")
    _, issues = environment_metadata(missing, adapter_reference=ADAPTER_REFERENCE)
    assert issues
    baseline = _adapter_report(protocol, missing)
    candidate = _adapter_report(protocol, missing, baseline=baseline)
    assert not candidate["environment_status"]["complete"]
    assert not candidate["baseline"]["comparable"]
    assert not candidate["baseline"]["paired_available"]["comparable"]


def test_legacy_adapter_is_uncomparable_and_mock_conditions_remain_compatible(protocol, environment):
    legacy = _adapter_report(protocol, environment)
    legacy["schema_version"] = 1
    legacy.pop("environment_status")
    legacy["conditions"].pop("environment")
    legacy["conditions"].update(device="external-adapter", model="external-adapter",
                                reset="fresh-fixture-and-isolated-task-every-repeat",
                                confirmation="protocol-prescribed")
    for row in legacy["runs"]:
        row.pop("environment")
    compared = _adapter_report(protocol, environment, baseline=legacy)
    assert not compared["baseline"]["comparable"]
    assert not compared["baseline"]["paired_available"]["comparable"]
    assert "baseline_environment_incomplete" in compared["baseline"]["reasons"]

    mock_rows = _rows(protocol, mode="mock")
    mock = make_report(protocol, mock_rows, repeat=3)
    expected = {"protocol_sha256": canonical_hash(protocol), "mode": "mock", "repeat": 3,
                "selected_ids": [case["id"] for case in protocol["cases"]],
                "reference_date": protocol["reference_date"], "timezone": protocol["timezone"],
                "device": "stateful-mock-v1", "model": "deterministic-script-v1",
                "python": platform.python_version(), "platform": platform.system(),
                "reset": "fresh-fixture-and-isolated-task-every-repeat", "confirmation": "protocol-prescribed"}
    assert mock["schema_version"] == 1
    assert mock["conditions"] == expected
    assert mock["conditions_sha256"] == canonical_hash(expected)
    assert "environment_status" not in mock
    assert make_report(protocol, mock_rows, repeat=3, baseline=mock)["baseline"]["comparable"]


@pytest.mark.parametrize("accepts_environment", [False, True])
@pytest.mark.parametrize("source", ["declaration", "actual"])
def test_cli_supports_three_argument_and_environment_aware_adapters(
        tmp_path, monkeypatch, environment, accepts_environment, source):
    calls = []

    if accepts_environment:
        def execute(case, repeat, output, *, environment=None):
            calls.append((case["id"], repeat, copy.deepcopy(environment)))
            return _evidence(case, repeat, environment=actual)
    else:
        def execute(case, repeat, output):
            calls.append((case["id"], repeat, None))
            return _evidence(case, repeat, environment=actual)

    actual = environment if source == "actual" else None
    declaration = environment if source == "declaration" else None
    _install_adapter(monkeypatch, execute)
    result, report, _ = _run_cli(tmp_path, name="adapter", environment=declaration)
    assert result == 0
    assert len(calls) == 3
    assert [(case, repeat) for case, repeat, _ in calls] == [("A01", 1), ("A01", 2), ("A01", 3)]
    assert report["conditions"]["environment"] == environment_metadata(environment)[0]
    assert report["environment_status"]["complete"]
    assert report["run_count"] == 3 and report["complete_protocol"] is False
    if accepts_environment and declaration is not None:
        assert all(call[2] == environment_metadata(environment)[0] for call in calls)


@pytest.mark.parametrize("problem", ["declaration_conflict", "run_drift", "missing"])
def test_cli_blocks_comparison_for_conflicting_drifting_or_missing_environment(
        tmp_path, monkeypatch, environment, problem):
    def baseline_execute(case, repeat, output):
        return _evidence(case, repeat, environment=environment)

    _install_adapter(monkeypatch, baseline_execute)
    _, _, baseline_output = _run_cli(tmp_path, name="baseline")
    changed = copy.deepcopy(environment)
    changed["os"]["version"] = "15"

    def candidate_execute(case, repeat, output, *, environment=None):
        if problem == "missing":
            actual = None
        elif problem == "declaration_conflict" or repeat == 2:
            actual = changed
        else:
            actual = original
        return _evidence(case, repeat, environment=actual)

    original = environment
    _install_adapter(monkeypatch, candidate_execute)
    declaration = environment if problem == "declaration_conflict" else None
    _, report, _ = _run_cli(tmp_path, name="candidate", environment=declaration,
                            extra=["--baseline", str(baseline_output / "report.json")])
    assert not report["environment_status"]["complete"]
    assert not report["baseline"]["comparable"]
    assert not report["baseline"]["paired_available"]["comparable"]


def test_adapter_recheck_preserves_original_environment_without_loading_adapter(
        tmp_path, monkeypatch, environment):
    def execute(case, repeat, output):
        return _evidence(case, repeat, environment=environment)

    _install_adapter(monkeypatch, execute)
    _, prior, source = _run_cli(tmp_path, name="original")
    monkeypatch.setattr(cli, "importlib", types.SimpleNamespace(
        import_module=lambda *args: pytest.fail("Recheck may not import an adapter")))
    output = tmp_path / "recheck"
    assert cli.main(["--mode", "adapter", "--repeat", "3", "--case", "A01",
                     "--recheck", str(source / "report.json"), "--output", str(output)]) == 0
    checked = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert checked["conditions"] == prior["conditions"]
    assert checked["conditions_sha256"] == prior["conditions_sha256"]
    assert checked["environment_status"] == prior["environment_status"]
    for old, new in zip(prior["runs"], checked["runs"]):
        assert new["evidence_sha256"] == old["evidence_sha256"]
        assert canonical_hash(json.loads((output / new["evidence_file"]).read_text(encoding="utf-8"))) == old["evidence_sha256"]
    declaration = tmp_path / "override.json"
    declaration.write_text(json.dumps(environment), encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        cli.main(["--mode", "adapter", "--recheck", str(source / "report.json"),
                  "--environment", str(declaration), "--output", str(tmp_path / "forbidden")])
    assert error.value.code == 2


@pytest.mark.parametrize("attack", [
    "unknown_metadata", "unsafe_metadata", "exception", "metrics_extras", "identifiers_and_reasons",
])
def test_adapter_reports_never_publish_unknown_metadata_credentials_or_free_text(
        tmp_path, monkeypatch, capsys, environment, attack):
    unsafe = copy.deepcopy(environment)
    if attack == "unknown_metadata":
        unsafe["device"]["serial"] = SYNTHETIC_SECRET
        unsafe["endpoint"] = SYNTHETIC_URL
    elif attack == "unsafe_metadata":
        unsafe["device"]["model"] = SYNTHETIC_URL
    clean, issues = environment_metadata(unsafe, adapter_reference=ADAPTER_REFERENCE)
    assert SYNTHETIC_SECRET not in json.dumps({"clean": clean, "issues": issues})

    def execute(case, repeat, output):
        if attack == "exception":
            raise RuntimeError(SYNTHETIC_URL)
        evidence = _evidence(case, repeat, environment=unsafe)
        if attack == "metrics_extras":
            evidence["metrics"]["api_key"] = SYNTHETIC_SECRET
            evidence["metrics"]["endpoint"] = SYNTHETIC_URL
        if attack == "identifiers_and_reasons":
            evidence["run_id"] = SYNTHETIC_URL
            evidence["result"]["terminal_reason"] = SYNTHETIC_URL
        return evidence

    _install_adapter(monkeypatch, execute)
    if attack == "identifiers_and_reasons":
        monkeypatch.setattr(cli, "check_evidence", lambda case, evidence, **kwargs: {
            "status": "pass", "reasons": [SYNTHETIC_URL], "evidence_sha256": canonical_hash(evidence)})
    result, report, output = _run_cli(tmp_path, name="privacy")
    captured = capsys.readouterr()
    published = captured.out + captured.err
    for name in ("report.json", "report.html", "runs.csv"):
        published += (output / name).read_text(encoding="utf-8-sig")
    assert SYNTHETIC_SECRET not in published
    assert "user:pass@host.invalid" not in published
    assert report["run_count"] == 3
    if attack in {"unknown_metadata", "unsafe_metadata", "exception"}:
        assert result == 1
        assert len(report["failures"]) == 3
    if attack == "metrics_extras":
        assert all("api_key" not in row["metrics"] and "endpoint" not in row["metrics"] for row in report["runs"])


def test_direct_report_api_sanitizes_rows_and_environment_issue_injection(
        tmp_path, protocol, environment):
    baseline = _adapter_report(protocol, environment)
    unsafe = copy.deepcopy(environment)
    unsafe["api_key"] = SYNTHETIC_SECRET
    unsafe["endpoint"] = SYNTHETIC_URL
    unsafe["device"]["serial"] = SYNTHETIC_SECRET
    rows = _rows(protocol, environment=unsafe)
    for row in rows:
        row["metrics"]["api_key"] = SYNTHETIC_SECRET
        row["metrics"]["endpoint"] = SYNTHETIC_URL
        row["reasons"] = [SYNTHETIC_URL]
        row["terminal_reason"] = SYNTHETIC_URL
        row["environment_issues"] = ["private-details:" + SYNTHETIC_URL]
        row["environment_source"] = SYNTHETIC_URL
        row["adapter_private_debug"] = {"credential": SYNTHETIC_SECRET}
    report = _adapter_report(protocol, unsafe, rows=rows, baseline=baseline)
    assert not report["environment_status"]["complete"]
    assert not report["baseline"]["comparable"]
    assert not report["baseline"]["paired_available"]["comparable"]
    assert "invalid:environment_status" in report["environment_status"]["issues"]
    write_report(report, tmp_path / "direct-report")
    published = json.dumps(report)
    for name in ("report.json", "report.html", "runs.csv"):
        published += (tmp_path / "direct-report" / name).read_text(encoding="utf-8-sig")
    assert SYNTHETIC_SECRET not in published
    assert "user:pass@host.invalid" not in published
    assert "api_key" not in published
    assert "adapter_private_debug" not in published
    for row in report["runs"]:
        assert row["environment"] == environment_metadata(environment)[0]
        assert "serial" not in row["environment"]["device"]
        assert row["metrics"] == _metrics()


def test_adapter_internal_type_error_does_not_retry_a_scheduled_execution(
        tmp_path, monkeypatch, capsys, environment):
    calls = []

    def execute(case, repeat, output, *, environment=None):
        calls.append((case["id"], repeat))
        raise TypeError(SYNTHETIC_URL)

    _install_adapter(monkeypatch, execute)
    result, report, _ = _run_cli(tmp_path, name="type-error", environment=environment)
    # There are three scheduled repeats. Each must be called once, even when
    # the exception comes from inside an adapter that accepts the new keyword.
    assert calls == [("A01", 1), ("A01", 2), ("A01", 3)]
    assert result == 1 and report["run_count"] == 3
    assert len(report["failures"]) == 3
    assert all("harness_error:TypeError" in row["reasons"] for row in report["runs"])
    captured = capsys.readouterr()
    assert SYNTHETIC_SECRET not in captured.out + captured.err + json.dumps(report)


def test_suite_declaration_cannot_hide_per_run_environment_failure(protocol, environment):
    baseline = _adapter_report(protocol, environment)
    rows = _rows(protocol)
    rows[0]["environment_issues"] = ["mismatch:declared_environment"]
    report = _adapter_report(protocol, environment, rows=rows, baseline=baseline)
    assert not report["environment_status"]["complete"]
    assert "mismatch:declared_environment" in report["environment_status"]["issues"]
    assert not report["baseline"]["comparable"]
    assert not report["baseline"]["paired_available"]["comparable"]
