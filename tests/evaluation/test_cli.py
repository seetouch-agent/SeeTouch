from __future__ import annotations

import json

import pytest

from scripts.evaluate_suite import main
from seetouch.evaluation.protocol import load_protocol
from seetouch.evaluation.reports import make_report, write_report
from seetouch.evaluation.runner import execute_mock


@pytest.mark.parametrize("arguments", [
    ["--repeat", "1"], ["--case", "unknown"],
    ["--mode", "adapter"],
])
def test_cli_rejects_invalid_execution(tmp_path, arguments):
    with pytest.raises(SystemExit) as caught:
        main(["--output", str(tmp_path / "output"), *arguments])
    assert caught.value.code == 2


def test_cli_preserves_existing_output(tmp_path):
    (tmp_path / "evidence.json").write_text("preserved", encoding="utf-8")
    with pytest.raises(SystemExit):
        main(["--output", str(tmp_path)])
    assert (tmp_path / "evidence.json").read_text(encoding="utf-8") == "preserved"


def test_cli_rechecks_immutable_evidence_and_refuses_tampering(tmp_path):
    protocol = load_protocol()
    root = tmp_path / "prior"
    rows = [execute_mock(protocol["cases"][0], 1, root)]
    report = make_report(protocol, rows, repeat=3)
    write_report(report, root)
    destination = tmp_path / "rechecked"
    assert main(["--recheck", str(root / "report.json"), "--case", "A01", "--output", str(destination)]) == 0
    copied = json.loads((destination / "report.json").read_text(encoding="utf-8"))
    assert copied["run_count"] == 1
    assert copied["complete_protocol"] is False
    assert copied["runs"][0]["evidence_sha256"] == rows[0]["evidence_sha256"]
    source = root / rows[0]["evidence_file"]
    content = source.read_text(encoding="utf-8")
    source.write_text(content.replace('"formal_acceptance": false', '"formal_acceptance": true'), encoding="utf-8")
    try:
        with pytest.raises(SystemExit):
            main(["--recheck", str(root / "report.json"), "--case", "A01", "--output", str(tmp_path / "tampered")])
    finally:
        source.write_text(content, encoding="utf-8")
