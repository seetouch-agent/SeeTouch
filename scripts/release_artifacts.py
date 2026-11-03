"""Build and verify a source-bound APK candidate using the official Android tools.

No signing identity is created or uploaded. Supply an existing keystore through
the four SEETOUCH_* environment variables for a release build. Secrets are never
passed as command arguments or written to the manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import importlib.util
import io
import marshal
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import types
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "com.seetouch.app"


class VerificationError(ValueError):
    """Artifact cannot be demonstrated to match the selected source."""


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def version(root: Path) -> tuple[str, int]:
    values = dict(line.strip().split("=", 1) for line in
                  (root / "release/version.properties").read_text().splitlines()
                  if line.strip() and not line.lstrip().startswith("#"))
    return values["versionName"], int(values["versionCode"])


def source_inputs(root: Path) -> dict[str, str]:
    """Must match writeBuildProvenance in android/app/build.gradle.kts."""
    paths: set[Path] = set()
    for pattern in ("seetouch/**/*",
                    "android/app/src/main/**/*", "android/**/*.gradle.kts",
                    "android/gradle/libs.versions.toml", "release/version.properties",
                    "android/gradle.properties", "android/gradle/wrapper/gradle-wrapper.properties"):
        paths.update(p for p in root.glob(pattern) if p.is_file())
    return {p.relative_to(root).as_posix(): sha256(p) for p in sorted(paths)
            if not {"build", ".gradle", "__pycache__"}.intersection(p.relative_to(root).parts)}


def validate_provenance(data: dict, root: Path) -> None:
    name, code = version(root)
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise VerificationError("Unsupported or missing APK provenance schema")
    if (data.get("version_name"), data.get("version_code")) != (name, code):
        raise VerificationError("APK provenance version differs from release/version.properties")
    expected = source_inputs(root)
    actual = data.get("inputs", {})
    if not isinstance(actual, dict) or not all(isinstance(key, str) and isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for key, value in actual.items()):
        raise VerificationError("Invalid source inventory paths/digests")
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    changed = sorted(k for k in expected.keys() & actual.keys() if expected[k] != actual[k])
    if missing or extra or changed:
        raise VerificationError(f"APK/source mismatch: missing={missing}, extra={extra}, changed={changed}")
    if not any(k.startswith("android/app/src/main/python/") for k in actual):
        raise VerificationError("Android Python bridge missing from source inventory")


def _normalized_code(code: types.CodeType) -> types.CodeType:
    """Only compiler-dependent source paths are normalized, never instructions.

    Code is parsed and compared, never executed. Constant code objects include
    nested functions/classes/comprehensions and must be checked recursively.
    """
    return code.replace(co_filename="<source>", co_consts=tuple(
        _normalized_code(item) if isinstance(item, types.CodeType) else item
        for item in code.co_consts))


def validate_python_payload(package: zipfile.ZipFile, root: Path, inputs: dict) -> dict:
    """Bind actual Chaquopy app.imy code/resources to the selected source.

    A self-reported source hash list cannot establish that old/missing code was
    not packaged. Validate every runtime Python module and copied resource too.
    Python 3.12 matching the APK compiler is required for bytecode comparison.
    """
    try:
        app = zipfile.ZipFile(io.BytesIO(package.read("assets/chaquopy/app.imy")))
    except (KeyError, zipfile.BadZipFile) as error:
        raise VerificationError("APK lacks a valid Chaquopy application payload") from error
    with app:
        files = [entry.filename for entry in app.infolist() if not entry.is_dir()]
        if len(files) != len(set(files)):
            raise VerificationError("Duplicate Chaquopy payload members")
        mapping = {}
        for source in inputs:
            if source.startswith("seetouch/"):
                mapping[source] = source
            elif source.startswith("android/app/src/main/python/"):
                mapping[source.removeprefix("android/app/src/main/python/")] = source
        allowed = set()
        compiled = resources = 0
        for runtime_path, source in mapping.items():
            contents = (root / source).read_bytes()
            if runtime_path.endswith(".py"):
                pyc_path = runtime_path + "c"
                allowed.update({runtime_path, pyc_path})
                if runtime_path not in files and pyc_path not in files:
                    raise VerificationError(f"Python module absent from APK payload: {source}")
                if runtime_path in files and app.read(runtime_path) != contents:
                    raise VerificationError(f"Embedded Python source differs: {source}")
                if pyc_path in files:
                    bytecode = app.read(pyc_path)
                    if len(bytecode) < 16 or bytecode[:4] != importlib.util.MAGIC_NUMBER:
                        raise VerificationError("APK bytecode compiler differs; verify with matching Python 3.12")
                    if struct.unpack_from("<I", bytecode, 4)[0] & ~0b11:
                        raise VerificationError(f"Invalid Python bytecode header flags: {source}")
                    try:
                        actual = marshal.loads(bytecode[16:])
                        if not isinstance(actual, types.CodeType):
                            raise ValueError("Not a compiled module")
                        expected = compile(contents, "<source>", "exec", dont_inherit=True, optimize=0)
                    except (ValueError, TypeError, EOFError, SyntaxError) as error:
                        raise VerificationError(f"Invalid Python payload: {source}") from error
                    if _normalized_code(actual) != _normalized_code(expected):
                        raise VerificationError(f"Embedded Python bytecode differs from selected source: {source}")
                compiled += 1
            else:
                allowed.add(runtime_path)
                if runtime_path not in files or app.read(runtime_path) != contents:
                    raise VerificationError(f"Embedded application resource differs/missing: {source}")
                resources += 1
        unexpected = sorted(set(files) - allowed)
        if unexpected:
            raise VerificationError(f"Uninventoried Chaquopy application payload: {unexpected}")
    return {"python_modules": compiled, "runtime_resources": resources,
            "bytecode_interpreter": f"{sys.version_info.major}.{sys.version_info.minor}",
            "bytecode_optimization": 0}


def sdk_tool(sdk: Path, tool: str) -> Path:
    # The build pins this exact build-tools revision, so verification does too.
    suffix = ".bat" if os.name == "nt" and tool == "apksigner" else (
        ".exe" if os.name == "nt" else "")
    result = sdk / "build-tools/36.0.0" / (tool + suffix)
    if not result.is_file():
        raise VerificationError(f"Required Android SDK tool missing: {result}")
    return result


def run_tool(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", check=False)
    if result.returncode:
        raise VerificationError(f"{Path(command[0]).name} rejected artifact: "
                                + (result.stderr or result.stdout).strip())
    return result.stdout


def parse_badging(text: str) -> dict:
    package = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", text, re.M)
    if not package:
        raise VerificationError("aapt did not return an APK package/version")
    native = re.search(r"^native-code: (.+)$", text, re.M)
    return {"package": package[1], "version_code": int(package[2]), "version_name": package[3],
            "debuggable": bool(re.search(r"^application-debuggable", text, re.M)),
            "abis": sorted(re.findall(r"'([^']+)'", native[1]) if native else [])}


def inspect_apk(apk: Path, root: Path, sdk: Path, require_release: bool = False,
                tag: str | None = None) -> dict:
    name, code = version(root)
    if tag is not None and tag != f"v{name}":
        raise VerificationError(f"Tag must be v{name}; got {tag!r}")
    with zipfile.ZipFile(apk) as package:
        if len(package.namelist()) != len(set(package.namelist())):
            raise VerificationError("Duplicate APK ZIP members")
        if package.testzip() is not None:
            raise VerificationError("APK ZIP failed CRC integrity check")
        try:
            provenance = json.loads(package.read("assets/build-provenance.json"))
        except (KeyError, json.JSONDecodeError) as exc:
            raise VerificationError("APK has no valid source provenance") from exc
        validate_provenance(provenance, root)
        payload = validate_python_payload(package, root, provenance["inputs"])
    info = parse_badging(run_tool([str(sdk_tool(sdk, "aapt")), "dump", "badging", str(apk)]))
    if (info["package"], info["version_name"], info["version_code"]) != (PACKAGE, name, code):
        raise VerificationError("APK manifest package/version does not match the selected source")
    if set(info["abis"]) != {"arm64-v8a", "x86_64"}:
        raise VerificationError(f"Required dual ABI payload missing: {info['abis']}")
    signature = run_tool([str(sdk_tool(sdk, "apksigner")), "verify", "--verbose", "--print-certs", str(apk)])
    certificates = re.findall(r"Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})(?![0-9a-fA-F])", signature)
    if not certificates:
        raise VerificationError("No verified signer certificate digest")
    identities = re.findall(r"^Signer #\d+ certificate DN:\s*(.*)$", signature, re.M)
    debug_identity = any(re.search(r"(?:^|,)\s*CN\s*=\s*Android Debug\s*(?:,|$)", identity, re.I) for identity in identities)
    if require_release and (info["debuggable"] or debug_identity):
        raise VerificationError("Release verification rejects debug builds/signing identities")
    return {"schema_version": 1, **info, "sha256": sha256(apk), "bytes": apk.stat().st_size,
            "signer_certificate_sha256": certificates, "source_inputs": provenance["inputs"],
            "candidate_kind": "debug" if info["debuggable"] or debug_identity else "release",
            "android_debug_signing_identity": debug_identity, "embedded_python_payload": payload,
            "tag": tag, "verification": {"zip_crc": True, "signature": True,
            "source_inventory_exact": True, "python_payload_matches_source": True,
            "manifest_version": True, "dual_abi": True},
            "physical_device_acceptance": "not_performed", "published": False}


def package_candidate(apk: Path, root: Path, sdk: Path, output: Path,
                      require_release: bool = False, tag: str | None = None) -> dict:
    manifest = inspect_apk(apk, root, sdk, require_release, tag)
    filename = f"SeeTouch-{manifest['version_name']}-{manifest['candidate_kind']}.apk"
    output.mkdir(parents=True, exist_ok=True)
    target = output / filename
    if target.resolve() != apk.resolve():
        if target.exists() and sha256(target) != manifest["sha256"]:
            raise VerificationError("Output already holds a different APK; choose a fresh output directory")
        shutil.copy2(apk, target)
    if sha256(target) != manifest["sha256"]:
        raise VerificationError("APK changed during packaging; candidate bytes do not match the verified artifact")
    manifest["artifact"] = filename
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "SHA256SUMS.txt").write_text(f"{manifest['sha256']}  {filename}\n", encoding="ascii")
    (output / "README.md").write_text(
        f"# SeeTouch {manifest['version_name']} candidate\n\n"
        f"Artifact: `{filename}`; Android version code: {manifest['version_code']}.\n\n"
        "ZIP CRC, official apksigner verification, manifest version, arm64-v8a/x86_64 "
        "and the complete embedded source inventory passed. See manifest.json and SHA256SUMS.txt.\n\n"
        "This is a locally verified candidate. Physical-device acceptance and publication "
        "are recorded separately; this manifest does not claim either. Signing identity "
        "must match the previously installed APK for an in-place upgrade.\n", encoding="utf-8")
    return manifest


def build(root: Path, variant: str) -> Path:
    env = dict(os.environ)
    if variant == "release":
        names = ("SEETOUCH_KEYSTORE", "SEETOUCH_STORE_PASSWORD", "SEETOUCH_KEY_ALIAS", "SEETOUCH_KEY_PASSWORD")
        missing = [name for name in names if not os.environ.get(name)]
        if missing:
            raise VerificationError("Release signing environment missing: " + ", ".join(missing))
        if not Path(os.environ["SEETOUCH_KEYSTORE"]).is_file():
            raise VerificationError("External release keystore does not exist")
        # Gradle runs from android/ and resolves relative files from app/.
        # Keep the caller's validated path meaningful after that cwd change.
        env["SEETOUCH_KEYSTORE"] = str(Path(os.environ["SEETOUCH_KEYSTORE"]).resolve())
    wrapper = root / "android" / ("gradlew.bat" if os.name == "nt" else "gradlew")
    command = [str(wrapper), "--no-daemon", ":app:assemble" + variant.capitalize()]
    if os.name != "nt":
        command.insert(0, "sh")
    subprocess.run(command, cwd=root / "android", check=True, env=env)
    return root / f"android/app/build/outputs/apk/{variant}/app-{variant}.apk"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify"))
    parser.add_argument("--apk", type=Path)
    parser.add_argument("--variant", choices=("debug", "release"), default="debug")
    parser.add_argument("--require-release", action="store_true")
    parser.add_argument("--sdk", type=Path, default=os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tag")
    args = parser.parse_args()
    try:
        if args.sdk is None:
            raise VerificationError("Set ANDROID_HOME or pass --sdk")
        apk = build(ROOT, args.variant) if args.command == "build" else args.apk
        if apk is None or not apk.is_file():
            raise VerificationError("Provide an existing --apk")
        result = package_candidate(apk, ROOT, args.sdk, args.output,
                                   args.require_release or args.command == "build" and args.variant == "release", args.tag)
        print(json.dumps({k: result[k] for k in ("artifact", "sha256", "candidate_kind")}, indent=2))
        return 0
    except (VerificationError, OSError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        print(f"VERIFICATION FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
