"""Contracts preventing Android gate omissions and weakening existing CI.

These checks need no Android SDK or YAML dependency. Actual Gradle execution,
coverage percentages, Lint and APK verification remain separate CI/local gates.
"""
from collections import Counter
from pathlib import Path
import re

import pytest


ROOT = Path(__file__).resolve().parents[2]
ENVIRONMENT_TEST = "tests/evaluation/test_environment_metadata.py"
DEVICE_HARNESS_TEST = "e2e/member_e_acceptance/test_device_harness.py"


def _scope_entries(gradle: str, name: str) -> list[str]:
    match = re.search(rf"val {name} = (?:setOf|listOf)\((.*?)\n\)", gradle, re.S)
    assert match, f"Missing explicit {name} inventory"
    return re.findall(r'"([^"\n]+\.kt)"', match[1])


def _scope_errors(core: list[str], android: list[str], actual: set[str]) -> set[str]:
    errors = set()
    if any(count > 1 for count in Counter(core).values()):
        errors.add("duplicate core")
    if any(count > 1 for count in Counter(android).values()):
        errors.add("duplicate android")
    if set(core) & set(android):
        errors.add("overlap")
    declared = set(core) | set(android)
    if actual - declared:
        errors.add("unclassified")
    if declared - actual:
        errors.add("missing source")
    return errors


def test_every_production_kotlin_source_has_exactly_one_coverage_scope():
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    source_root = ROOT / "android/app/src/main/java/com/seetouch/app"
    actual = {path.relative_to(source_root).as_posix() for path in source_root.rglob("*.kt")}
    core = _scope_entries(gradle, "coreSources")
    android = _scope_entries(gradle, "androidSources")
    assert actual, "Source enumeration must not be empty"
    assert not _scope_errors(core, android, actual)
    assert "history/HistoryCleanupBootReceiver.kt" in android


@pytest.mark.parametrize(("core", "android", "expected"), [
    (["Core.kt"], [], {"unclassified"}),
    (["Core.kt", "Core.kt"], ["Android.kt"], {"duplicate core"}),
    (["Core.kt"], ["Android.kt", "Android.kt"], {"duplicate android"}),
    (["Core.kt", "Android.kt"], ["Android.kt"], {"overlap"}),
    (["Core.kt", "Ghost.kt"], ["Android.kt"], {"missing source"}),
])
def test_scope_contract_rejects_omissions_duplicates_overlaps_and_nonexistent_sources(
    core, android, expected,
):
    assert _scope_errors(core, android, {"Core.kt", "Android.kt"}) == expected


@pytest.mark.parametrize("configuration", [".gitlab-ci.yml", ".github/workflows/test.yml"])
def test_android_ci_runs_required_gates_and_retains_their_reports(configuration):
    text = (ROOT / configuration).read_text(encoding="utf-8")
    commands = "\n".join(line for line in text.splitlines() if "gradlew --no-daemon" in line)
    tasks = set(re.findall(r":app:(\w+)", commands))
    assert {
        "testDebugUnitTest", "coreCoverageCheck", "androidLifecycleCoverageReport",
        "lintDebug", "lintRelease", "assembleDebug", "assembleRelease",
        "assembleDebugAndroidTest",
    } <= tasks
    assert "|| true" not in text
    assert not re.search(r"(?:allow_failure|continue-on-error):\s*true", text)
    for path in ("android/app/build/reports/", "android/app/build/test-results/",
                 "android/app/build/outputs/apk/", "artifacts/android/"):
        assert path in text
    assert "release_artifacts.py verify --apk android/app/build/outputs/apk/debug/app-debug.apk" in text


def test_existing_gitlab_whole_evaluation_and_compatibility_gates_are_preserved():
    text = (ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8")
    active = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "python scripts/evaluate_suite.py --mode mock --repeat 3 --output artifacts/evaluation" in active
    assert "python e2e/run_e2e.py --mode mock --repeat 3 --results-dir artifacts/fixed8" in active
    assert "paths: [artifacts/python/, artifacts/evaluation/, artifacts/fixed8/]" in active
    commands = [line for line in active.splitlines() if "-m pytest " in line]
    assert len(commands) == 2
    unit = next(command for command in commands if "-m pytest tests/unit " in command)
    assert ENVIRONMENT_TEST in unit and DEVICE_HARNESS_TEST in unit
    # The original tests directory already includes the environment module.
    compat = next(command for command in commands if "-m pytest tests android/app/src/test/python " in command)
    assert DEVICE_HARNESS_TEST in compat
    assert "-m ruff check seetouch scripts tests e2e/member_e_acceptance" in active


def test_github_unit_and_bridge_jobs_keep_their_explicit_synthetic_scope():
    text = (ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8")
    active = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "evaluate_suite.py" not in active and "run_e2e.py" not in active
    commands = [line for line in active.splitlines() if "-m pytest " in line]
    assert len(commands) == 2
    assert all("tests/unit" in command for command in commands)
    assert all(ENVIRONMENT_TEST in command and DEVICE_HARNESS_TEST in command for command in commands)
    assert all(not re.search(r"tests/evaluation(?:\s|$)", command) for command in commands)
    assert any("android/app/src/test/python" in command for command in commands)
    assert "-m ruff check seetouch scripts tests e2e/member_e_acceptance" in active


def test_unsigned_release_checks_are_executable_and_match_on_both_ci_providers():
    blocks = []
    for configuration in (".gitlab-ci.yml", ".github/workflows/test.yml"):
        text = (ROOT / configuration).read_text(encoding="utf-8")
        match = re.search(r"^([ ]+)python3? - <<'PY'\n(.*?)^\1PY$", text, re.M | re.S)
        assert match, "Unsigned release verification command missing"
        lines = match[2].splitlines()
        code = "\n".join(line[len(match[1]):] for line in lines) + "\n"
        compile(code, configuration, "exec")
        blocks.append(code)
    assert blocks[0] == blocks[1], "Unsigned release verification drifted between providers"
    assert "'signature_verified': False" in blocks[0]


@pytest.mark.parametrize("configuration", [".gitlab-ci.yml", ".github/workflows/test.yml"])
def test_host_only_android_gate_cannot_consume_inherited_release_signing_identity(configuration):
    text = (ROOT / configuration).read_text(encoding="utf-8")
    if configuration == ".gitlab-ci.yml":
        android_job = text.split("\nandroid-build:\n", 1)[1].split("\nrelease-package:\n", 1)[0]
        # The independent tag package still uses the real signed-release verifier.
        release_job = text.split("\nrelease-package:\n", 1)[1]
        assert "--variant release --require-release" in release_job
        assert "unset SEETOUCH_" not in release_job
    else:
        android_job = text.split("\n  android:\n", 1)[1]
    isolation = "unset SEETOUCH_KEYSTORE SEETOUCH_STORE_PASSWORD SEETOUCH_KEY_ALIAS SEETOUCH_KEY_PASSWORD"
    assert isolation in android_job
    assert android_job.index(isolation) < android_job.index("sh gradlew --no-daemon")
