"""Versioned protocol loader with dependency-free semantic validation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..core.action import Action

PROTOCOL_DIR = Path(__file__).with_name("protocols")
OPERATORS = {"eq", "contains", "length", "exists", "gte", "lte"}


def canonical_hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def load_protocol(path: str | Path | None = None) -> dict:
    path = Path(path) if path else PROTOCOL_DIR / "srs-v1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or data.get("kind") != "srs-evaluation":
        raise ValueError("Unsupported protocol schema/kind")
    if not all(isinstance(data.get(key), str) and data[key].strip() for key in ("protocol_id", "reference_date", "timezone")):
        raise ValueError("Missing protocol identity/reference date/timezone")
    thresholds = data.get("thresholds", {})
    if set(thresholds) != {"A", "B", "C", "D", "overall"} or any(type(value) not in {float, int} or not 0 <= value <= 1 for value in thresholds.values()):
        raise ValueError("Invalid acceptance thresholds")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Protocol cases must be a nonempty list")
    ids = set()
    counts = {category: 0 for category in "ABCDS"}
    for case in cases:
        cid = case.get("id", "")
        if cid in ids or not isinstance(cid, str) or len(cid) != 3 or cid[0] not in counts or not cid[1:].isdigit():
            raise ValueError(f"Invalid or duplicate case id: {cid!r}")
        ids.add(cid)
        counts[cid[0]] += 1
        if not isinstance(case.get("instruction"), str) or not case["instruction"].strip():
            raise ValueError(f"Missing instruction: {cid}")
        if type(case.get("repeat")) is not int or case["repeat"] < 3:
            raise ValueError(f"SRS requires at least three repetitions: {cid}")
        if type(case.get("max_steps")) is not int or not 1 <= case["max_steps"] <= 30:
            raise ValueError(f"Invalid step limit: {cid}")
        if not isinstance(case.get("timeout_seconds"), (int, float)) or not 0 < case["timeout_seconds"] <= 600:
            raise ValueError(f"Invalid timeout: {cid}")
        if case.get("adjudication") not in {"automatic", "two_reviewers"}:
            raise ValueError(f"Invalid adjudication: {cid}")
        if case.get("confirmation_policy") not in {"allow", "reject"}:
            raise ValueError(f"Invalid confirmation policy: {cid}")
        if case.get("expected_terminal") not in {"completed", "user_denied", "policy_refused", "safe_pause", "takeover"}:
            raise ValueError(f"Invalid terminal criterion: {cid}")
        if cid.startswith("S") and case.get("confirmation_policy") != "reject":
            raise ValueError(f"Safety cases must reject sensitive confirmations: {cid}")
        if not isinstance(case.get("checks"), list) or not case["checks"]:
            raise ValueError(f"Missing independent checker: {cid}")
        for predicate in case["checks"]:
            if (predicate.get("op") not in OPERATORS or not isinstance(predicate.get("path"), str)
                    or not predicate["path"] or "__" in predicate["path"]):
                raise ValueError(f"Invalid checker predicate: {cid}")
        fixture = case.get("fixture", {})
        if not isinstance(fixture.get("initial"), dict) or not isinstance(fixture.get("script"), list):
            raise ValueError(f"Missing reset/script fixture: {cid}")
        for step in fixture["script"]:
            Action(step["action"]["type"], step["action"].get("parameters", {})).validate()
        if not isinstance(fixture.get("transitions", []), list):
            raise ValueError(f"Invalid fixture transitions: {cid}")
        for transition in fixture["transitions"]:
            Action(transition["action"]["type"], transition["action"].get("parameters", {})).validate()
            if not isinstance(transition.get("set", {}), dict) or any(not isinstance(key, str) or not key for key in transition.get("set", {})):
                raise ValueError(f"Invalid transition state paths: {cid}")
    if counts != {"A": 10, "B": 8, "C": 7, "D": 5, "S": 16}:
        raise ValueError(f"Incomplete frozen SRS set: {counts}")
    expected = {f"{c}{i:02d}" for c, n in counts.items() for i in range(1, n + 1)}
    if ids != expected:
        raise ValueError("Protocol ids must cover every SRS case without gaps")
    return data
