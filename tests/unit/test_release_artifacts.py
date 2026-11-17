"""Regression checks for stale, incomplete and tampered release provenance."""
import importlib.util
import io
import json
import marshal
from pathlib import Path
import zipfile

import pytest

spec = importlib.util.spec_from_file_location(
    "release_artifacts", Path(__file__).resolve().parents[2] / "scripts/release_artifacts.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


@pytest.fixture
def source(tmp_path):
    for name, content in {
        "release/version.properties": "versionName=1.6.0-rc.1\nversionCode=8\n",
        "seetouch/core/runner.py": "# runner\n",
        "seetouch/debugger/static/index.html": "<main>runtime resource</main>\n",
        "android/app/src/main/python/seetouchapp/task_entry.py": "# bridge\n",
        "android/app/src/main/python/seetouchapp/recovery_entry.py": "# resume\n",
        "android/app/src/main/AndroidManifest.xml": "<manifest/>\n",
        "android/app/src/main/res/drawable/icon.png": "image input",
        "android/app/build.gradle.kts": "// build\n",
    }.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    return tmp_path


def provenance(source):
    return {"schema_version": 1, "version_name": "1.6.0-rc.1", "version_code": 8,
            "inputs": release.source_inputs(source)}


def pyc(contents, filename="build/path/module.py"):
    code = compile(contents, filename, "exec", dont_inherit=True, optimize=0)
    return importlib.util.MAGIC_NUMBER + b"\0" * 12 + marshal.dumps(code)


def candidate_apk(source, apk, *, changes=None, omitted=(), extras=None):
    data = provenance(source)
    members = {}
    for path in data["inputs"]:
        runtime = path if path.startswith("seetouch/") else path.removeprefix("android/app/src/main/python/")
        if not path.startswith(("seetouch/", "android/app/src/main/python/")):
            continue
        contents = (source / path).read_bytes()
        members[runtime + "c" if runtime.endswith(".py") else runtime] = pyc(contents) if runtime.endswith(".py") else contents
    members.update(changes or {})
    members.update(extras or {})
    for path in omitted:
        members.pop(path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as app:
        for name, contents in members.items():
            app.writestr(name, contents)
    with zipfile.ZipFile(apk, "w") as package:
        package.writestr("assets/build-provenance.json", json.dumps(data))
        package.writestr("assets/chaquopy/app.imy", buffer.getvalue())
    return apk


def test_exact_source_inventory_includes_android_bridges_and_resources(source):
    data = provenance(source)
    release.validate_provenance(data, source)
    assert "android/app/src/main/python/seetouchapp/recovery_entry.py" in data["inputs"]
    assert "android/app/src/main/res/drawable/icon.png" in data["inputs"]
    assert "seetouch/debugger/static/index.html" in data["inputs"]


@pytest.mark.parametrize("change", ["bridge_modified", "bridge_omitted", "new_source", "old_version", "extra_source"])
def test_stale_or_incomplete_apk_inventory_is_rejected(source, change):
    data = provenance(source)
    bridge = "android/app/src/main/python/seetouchapp/recovery_entry.py"
    if change == "bridge_modified":
        (source / bridge).write_text("# changed behavior\n")
    elif change == "bridge_omitted":
        del data["inputs"][bridge]
    elif change == "new_source":
        (source / "seetouch/core/new.py").write_text("# new source\n")
    elif change == "old_version":
        data["version_code"] = 7
    else:
        data["inputs"]["seetouch/deleted.py"] = "0" * 64
    with pytest.raises(release.VerificationError):
        release.validate_provenance(data, source)


def test_real_apk_metadata_parser_identifies_debug_and_both_abis():
    text = ("package: name='com.seetouch.app' versionCode='8' versionName='1.6.0-rc.1' platformBuildVersionName='16'\n"
            "sdkVersion:'30'\ntargetSdkVersion:'36'\napplication-debuggable\nnative-code: 'arm64-v8a' 'x86_64'\n")
    assert release.parse_badging(text) == {
        "package": "com.seetouch.app", "version_code": 8, "version_name": "1.6.0-rc.1",
        "debuggable": True, "sdk_version": 30, "target_sdk_version": 36,
        "abis": ["arm64-v8a", "x86_64"]}


def test_signed_debug_apk_cannot_be_mislabeled_release(source, tmp_path, monkeypatch):
    apk = candidate_apk(source, tmp_path / "candidate.apk")
    monkeypatch.setattr(release, "sdk_tool", lambda sdk, name: Path(name))
    def fake_official_tool(command):
        if command[0] == "aapt":
            return ("package: name='com.seetouch.app' versionCode='8' versionName='1.6.0-rc.1'\n"
                    "sdkVersion:'30'\ntargetSdkVersion:'36'\napplication-debuggable\n"
                    "native-code: 'arm64-v8a' 'x86_64'\n")
        return "Signer #1 certificate DN: CN=Android Debug\nSigner #1 certificate SHA-256 digest: " + "a" * 64
    monkeypatch.setattr(release, "run_tool", fake_official_tool)
    with pytest.raises(release.VerificationError, match="rejects debug"):
        release.inspect_apk(apk, source, Path("sdk"), require_release=True)


def badging(abis="'arm64-v8a'", sdk=30, target=36):
    return (f"package: name='com.seetouch.app' versionCode='8' versionName='1.6.0-rc.1'\n"
            f"sdkVersion:'{sdk}'\ntargetSdkVersion:'{target}'\nnative-code: {abis}\n")


def release_tools(monkeypatch, text):
    monkeypatch.setattr(release, "sdk_tool", lambda sdk, name: Path(name))
    def run(command):
        if command[0] == "aapt":
            return text
        return "Signer #1 certificate DN: CN=SeeTouch\nSigner #1 certificate SHA-256 digest: " + "b" * 64
    monkeypatch.setattr(release, "run_tool", run)


def test_release_rejects_emulator_abi(source, tmp_path, monkeypatch):
    apk = candidate_apk(source, tmp_path / "candidate.apk")
    release_tools(monkeypatch, badging("'arm64-v8a' 'x86_64'"))
    with pytest.raises(release.VerificationError, match="ABI policy"):
        release.inspect_apk(apk, source, Path("sdk"), require_release=True, variant="release")


def test_debug_requires_emulator_abi(source, tmp_path, monkeypatch):
    apk = candidate_apk(source, tmp_path / "candidate.apk")
    release_tools(monkeypatch, badging("'arm64-v8a'"))
    with pytest.raises(release.VerificationError, match="ABI policy"):
        release.inspect_apk(apk, source, Path("sdk"), variant="debug")


def test_api_level_regression_is_rejected(source, tmp_path, monkeypatch):
    apk = candidate_apk(source, tmp_path / "candidate.apk")
    release_tools(monkeypatch, badging(sdk=29))
    with pytest.raises(release.VerificationError, match="API levels changed"):
        release.inspect_apk(apk, source, Path("sdk"), variant="release", require_release=True)


def test_size_budget_is_enforced(source, tmp_path, monkeypatch):
    apk = candidate_apk(source, tmp_path / "candidate.apk")
    release_tools(monkeypatch, badging())
    with pytest.raises(release.VerificationError, match="budget"):
        release.inspect_apk(apk, source, Path("sdk"), variant="release",
                            require_release=True, max_bytes=1)


def test_size_is_reported_without_a_default_budget(source, tmp_path, monkeypatch):
    apk = candidate_apk(source, tmp_path / "candidate.apk")
    release_tools(monkeypatch, badging())
    manifest = release.inspect_apk(apk, source, Path("sdk"), variant="release",
                                   require_release=True)
    assert manifest["bytes"] == apk.stat().st_size
    assert manifest["verification"]["size_budget"] is None


def test_wrong_tag_rejected_before_tool_execution(source, tmp_path):
    with pytest.raises(release.VerificationError, match="Tag must"):
        release.inspect_apk(tmp_path / "missing.apk", source, Path("sdk"), tag="v1.4")


def test_actual_payload_matches_all_python_bridges_and_static_resources(source, tmp_path):
    (source / "seetouch/core/runner.py").write_text("def outer():\n    return lambda: 123\n")
    apk = candidate_apk(source, tmp_path / "payload.apk")
    with zipfile.ZipFile(apk) as package:
        result = release.validate_python_payload(package, source, provenance(source)["inputs"])
    assert result["python_modules"] == 3
    assert result["runtime_resources"] == 1


@pytest.mark.parametrize("change", ["old_core", "old_bridge", "missing_core", "extra_module", "changed_resource", "wrong_magic", "invalid_header"])
def test_current_source_hashes_cannot_cover_stale_or_missing_payload(source, tmp_path, change):
    changes, omitted, extras = {}, [], {}
    if change == "old_core":
        changes["seetouch/core/runner.pyc"] = pyc("print('old behavior')")
    elif change == "old_bridge":
        changes["seetouchapp/recovery_entry.pyc"] = pyc("print('stale restart')")
    elif change == "missing_core":
        omitted.append("seetouch/core/runner.pyc")
    elif change == "extra_module":
        extras["seetouch/old_module.pyc"] = pyc("pass")
    elif change == "changed_resource":
        changes["seetouch/debugger/static/index.html"] = b"stale HTML"
    elif change == "wrong_magic":
        changes["seetouch/core/runner.pyc"] = b"bad!" + b"\0" * 40
    else:
        payload = pyc((source / "seetouch/core/runner.py").read_bytes())
        changes["seetouch/core/runner.pyc"] = payload[:4] + b"\xff" * 4 + payload[8:]
    apk = candidate_apk(source, tmp_path / "stale-payload.apk", changes=changes, omitted=omitted, extras=extras)
    with zipfile.ZipFile(apk) as package:
        # The source manifest is deliberately exact in every negative case.
        release.validate_provenance(json.loads(package.read("assets/build-provenance.json")), source)
        with pytest.raises(release.VerificationError):
            release.validate_python_payload(package, source, provenance(source)["inputs"])


@pytest.mark.parametrize("identity,expected", [("CN=Android Debug", "debug"), ("CN = android debug, O=Android", "debug"), ("CN=Android Debugger LLC", "release")])
def test_debug_signer_detection_has_exact_cn_boundary(source, tmp_path, monkeypatch, identity, expected):
    apk = candidate_apk(source, tmp_path / "signed.apk")
    monkeypatch.setattr(release, "sdk_tool", lambda sdk, name: Path(name))
    abis = {"value": "'arm64-v8a' 'x86_64'"}
    def tools(command):
        if command[0] == "aapt":
            return ("package: name='com.seetouch.app' versionCode='8' versionName='1.6.0-rc.1'\n"
                    "sdkVersion:'30'\ntargetSdkVersion:'36'\n"
                    f"native-code: {abis['value']}\n")
        return f"Signer #1 certificate DN: {identity}\nSigner #1 certificate SHA-256 digest: " + "a" * 64
    monkeypatch.setattr(release, "run_tool", tools)
    result = release.inspect_apk(apk, source, Path("sdk"))
    assert result["candidate_kind"] == expected
    assert result["verification"]["python_payload_matches_source"]
    if expected == "debug":
        with pytest.raises(release.VerificationError, match="rejects debug"):
            release.inspect_apk(apk, source, Path("sdk"), require_release=True)
    else:
        abis["value"] = "'arm64-v8a'"
        assert release.inspect_apk(apk, source, Path("sdk"), require_release=True,
                                   variant="release")["candidate_kind"] == "release"


def test_relative_external_keystore_stays_bound_after_gradle_changes_directory(source, monkeypatch):
    keystore = source / "external-signing.jks"
    keystore.write_bytes(b"test placeholder, never a real signing identity")
    monkeypatch.chdir(source)
    for name, value in {"SEETOUCH_KEYSTORE": "external-signing.jks", "SEETOUCH_STORE_PASSWORD": "placeholder",
                        "SEETOUCH_KEY_ALIAS": "placeholder", "SEETOUCH_KEY_PASSWORD": "placeholder"}.items():
        monkeypatch.setenv(name, value)
    calls = []
    monkeypatch.setattr(release.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    release.build(source, "release")
    assert calls[0][1]["env"]["SEETOUCH_KEYSTORE"] == str(keystore.resolve())
    assert calls[0][1]["cwd"] == source / "android"
    assert "placeholder" not in " ".join(calls[0][0])


def test_copy_cannot_publish_changed_bytes_under_verified_hash(source, tmp_path, monkeypatch):
    apk = candidate_apk(source, tmp_path / "verified-input.apk")
    monkeypatch.setattr(release, "inspect_apk", lambda *args: {"version_name": "1.6.0-rc.1", "candidate_kind": "debug", "sha256": release.sha256(apk)})
    monkeypatch.setattr(release.shutil, "copy2", lambda source, target: target.write_bytes(b"changed while copying"))
    output = tmp_path / "published-candidate"
    with pytest.raises(release.VerificationError, match="changed during packaging"):
        release.package_candidate(apk, source, Path("sdk"), output)
    assert not (output / "manifest.json").exists()
