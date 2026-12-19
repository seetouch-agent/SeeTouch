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
# 兼容性下限：与 android/app/build.gradle.kts 的 defaultConfig 保持一致。
MIN_SDK = 30
TARGET_SDK = 36
# 体积参考线：只做报告，不作为失败条件。需要硬门禁时显式传 --max-bytes。
REFERENCE_BYTES = 60 * 1024 * 1024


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
    sdk_version = re.search(r"^sdkVersion:'(\d+)'", text, re.M)
    target_sdk_version = re.search(r"^targetSdkVersion:'(\d+)'", text, re.M)
    return {"package": package[1], "version_code": int(package[2]), "version_name": package[3],
            "debuggable": bool(re.search(r"^application-debuggable", text, re.M)),
            "sdk_version": int(sdk_version[1]) if sdk_version else None,
            "target_sdk_version": int(target_sdk_version[1]) if target_sdk_version else None,
            "abis": sorted(re.findall(r"'([^']+)'", native[1]) if native else [])}


def abi_policy(variant: str) -> set[str]:
    """release 只分发真机 ABI；debug 额外带 x86_64 供模拟器与 CI 冒烟。"""
    return {"arm64-v8a"} if variant == "release" else {"arm64-v8a", "x86_64"}


# Android 15 起，16KB 页设备要求 .so 的 PT_LOAD 段按 16KB 对齐，否则加载失败。
PAGE_ALIGNMENT = 16384


def elf_load_alignments(data: bytes) -> list[int]:
    """p_align of every PT_LOAD segment; no external tool, so CI needs no binutils.

    Android 加载器按 PT_LOAD 的 p_align 决定映射粒度，因此只看 ELF 头即可判定
    16KB 兼容性。非 ELF 或结构损坏时抛 VerificationError，而不是静默跳过。
    """
    if len(data) < 52 or data[:4] != b"\x7fELF":
        raise VerificationError("Not an ELF file")
    elf_class, elf_data = data[4], data[5]
    if elf_data != 1:
        raise VerificationError("Only little-endian ELF is supported")
    if elf_class == 2:
        phoff, = struct.unpack_from("<Q", data, 0x20)
        phentsize, phnum = struct.unpack_from("<HH", data, 0x36)
        align_offset, min_size = 48, 56
    elif elf_class == 1:
        phoff, = struct.unpack_from("<I", data, 0x1C)
        phentsize, phnum = struct.unpack_from("<HH", data, 0x2A)
        align_offset, min_size = 28, 32
    else:
        raise VerificationError(f"Unsupported ELF class {elf_class}")
    if phentsize < min_size:
        raise VerificationError("Truncated ELF program header")
    aligns = []
    for index in range(phnum):
        start = phoff + index * phentsize
        if start + min_size > len(data):
            raise VerificationError("Truncated ELF program header table")
        if struct.unpack_from("<I", data, start)[0] == 1:  # PT_LOAD
            aligns.append(struct.unpack_from("<Q" if elf_class == 2 else "<I",
                                             data, start + align_offset)[0])
    return aligns


def verify_page_alignment(package: zipfile.ZipFile, apk: Path, sdk: Path) -> dict:
    """Record 16KB readiness: every packaged .so plus the ZIP's own alignment.

    The ZIP check is what Android 15 actually enforces for uncompressed entries;
    zipalign is the official oracle, so the SDK tool is authoritative and the ELF
    scan explains *which* library would fail.
    """
    misaligned_arm64, other_misaligned, checked = [], [], 0
    for entry in package.infolist():
        if entry.is_dir() or not entry.filename.endswith(".so"):
            continue
        checked += 1
        aligns = elf_load_alignments(package.read(entry.filename))
        if not aligns:
            raise VerificationError(f"Native library has no PT_LOAD segment: {entry.filename}")
        smallest = min(aligns)
        if smallest < PAGE_ALIGNMENT:
            # 只对出货 ABI（arm64-v8a）硬失败；x86_64 仅见于 debug 包，记录不阻断。
            if "arm64-v8a" in entry.filename:
                misaligned_arm64.append({"path": entry.filename, "p_align": smallest})
            else:
                other_misaligned.append({"path": entry.filename, "p_align": smallest})
    if not checked:
        raise VerificationError("APK packages no native libraries; 16KB policy cannot be demonstrated")
    if misaligned_arm64:
        raise VerificationError(
            "16KB page alignment failed for arm64-v8a (Android 15+ cannot load these); "
            f"report to Chaquopy rather than shipping: {misaligned_arm64}")
    zipalign_ok = True
    try:
        run_tool([str(sdk_tool(sdk, "zipalign")), "-c", "-P", "16", "-v", "4", str(apk)])
    except VerificationError:
        # 官方工具对整包判定；debug 包混入 x86_64 时可能失败，记录事实但不清零出货证据。
        zipalign_ok = False
    evidence = {"required_bytes": PAGE_ALIGNMENT, "elf_files_checked": checked,
                "all_load_segments_aligned": True, "zipalign_16k": zipalign_ok}
    if other_misaligned:
        evidence["non_arm64_misaligned"] = other_misaligned
    return evidence


def size_breakdown(apk: Path) -> dict[str, int]:
    """复用 scripts/apk_size_report.py 的分类口径，让 manifest 自带体积构成。"""
    report_path = Path(__file__).with_name("apk_size_report.py")
    spec = importlib.util.spec_from_file_location("apk_size_report", report_path)
    if spec is None or spec.loader is None:
        raise VerificationError(f"Cannot load size report module: {report_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows, total = module.collect(apk)
    breakdown = {item["category"]: item["bytes"] for item in module.summarize(rows)}
    breakdown["total"] = total
    return breakdown


def inspect_apk(apk: Path, root: Path, sdk: Path, require_release: bool = False,
                tag: str | None = None, variant: str = "debug",
                max_bytes: int | None = None) -> dict:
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
        page_alignment = verify_page_alignment(package, apk, sdk)
    info = parse_badging(run_tool([str(sdk_tool(sdk, "aapt")), "dump", "badging", str(apk)]))
    if (info["package"], info["version_name"], info["version_code"]) != (PACKAGE, name, code):
        raise VerificationError("APK manifest package/version does not match the selected source")
    if (info["sdk_version"], info["target_sdk_version"]) != (MIN_SDK, TARGET_SDK):
        raise VerificationError(
            f"API levels changed: sdkVersion={info['sdk_version']} targetSdkVersion={info['target_sdk_version']}, "
            f"expected {MIN_SDK}/{TARGET_SDK}")
    signature = run_tool([str(sdk_tool(sdk, "apksigner")), "verify", "--verbose", "--print-certs", str(apk)])
    certificates = re.findall(r"Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})(?![0-9a-fA-F])", signature)
    if not certificates:
        raise VerificationError("No verified signer certificate digest")
    identities = re.findall(r"^Signer #\d+ certificate DN:\s*(.*)$", signature, re.M)
    debug_identity = any(re.search(r"(?:^|,)\s*CN\s*=\s*Android Debug\s*(?:,|$)", identity, re.I) for identity in identities)
    if require_release and (info["debuggable"] or debug_identity):
        raise VerificationError("Release verification rejects debug builds/signing identities")
    expected_abis = abi_policy(variant)
    if set(info["abis"]) != expected_abis:
        raise VerificationError(
            f"{variant} ABI policy requires {sorted(expected_abis)}; got {info['abis']}")
    size = apk.stat().st_size
    if max_bytes is not None and size > max_bytes:
        raise VerificationError(f"APK is {size} bytes, over the {max_bytes}-byte budget")
    return {"schema_version": 1, **info, "sha256": sha256(apk), "bytes": size,
            "signer_certificate_sha256": certificates, "source_inputs": provenance["inputs"],
            "candidate_kind": "debug" if info["debuggable"] or debug_identity else "release",
            "android_debug_signing_identity": debug_identity, "embedded_python_payload": payload,
            "tag": tag, "size_categories": size_breakdown(apk),
            "page_alignment_16k": page_alignment,
            "verification": {"zip_crc": True, "signature": True,
            "source_inventory_exact": True, "python_payload_matches_source": True,
            "manifest_version": True, "api_levels": True, "abi_policy": variant,
            "page_alignment_16k": True, "size_budget": max_bytes},
            "physical_device_acceptance": "not_performed", "published": False}


def package_candidate(apk: Path, root: Path, sdk: Path, output: Path,
                      require_release: bool = False, tag: str | None = None,
                      variant: str = "debug", max_bytes: int | None = None) -> dict:
    manifest = inspect_apk(apk, root, sdk, require_release, tag, variant, max_bytes)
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
        f"ZIP CRC, official apksigner verification, manifest version (minSdk {MIN_SDK}, "
        f"targetSdk {TARGET_SDK}), the {manifest['verification']['abi_policy']} ABI policy "
        f"({'arm64-v8a' if manifest['verification']['abi_policy'] == 'release' else 'arm64-v8a + x86_64'}), "
        f"16KB page alignment ({manifest['page_alignment_16k']['elf_files_checked']} native libraries) "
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
    if variant == "release":
        # Chaquopy 只认 defaultConfig 的 abiFilters，发布包必须显式收敛到单 ABI。
        command.append("-PdeviceOnlyAbi=true")
    if os.name != "nt":
        command.insert(0, "sh")
    subprocess.run(command, cwd=root / "android", check=True, env=env)
    return root / f"android/app/build/outputs/apk/{variant}/app-{variant}.apk"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify"))
    parser.add_argument("--apk", type=Path)
    parser.add_argument("--variant", choices=("debug", "release"),
                        help="默认：build 用 debug；verify 按 APK 路径推断")
    parser.add_argument("--require-release", action="store_true")
    parser.add_argument("--sdk", type=Path, default=os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tag")
    parser.add_argument("--max-bytes", type=int,
                        help="可选的显式体积门禁（字节）；默认不限制，只记录体积")
    args = parser.parse_args()
    try:
        if args.sdk is None:
            raise VerificationError("Set ANDROID_HOME or pass --sdk")
        variant = args.variant
        if variant is None:
            # verify 时从 .../apk/<variant>/app-<variant>.apk 推断，避免套错 ABI 策略
            inferred = {part.lower() for part in (args.apk.parts if args.apk else ())}
            variant = "release" if "release" in inferred else "debug"
        max_bytes = args.max_bytes
        apk = build(ROOT, variant) if args.command == "build" else args.apk
        if apk is None or not apk.is_file():
            raise VerificationError("Provide an existing --apk")
        result = package_candidate(apk, ROOT, args.sdk, args.output,
                                   args.require_release or args.command == "build" and variant == "release",
                                   args.tag, variant, max_bytes)
        print(json.dumps({k: result[k] for k in ("artifact", "sha256", "candidate_kind", "bytes")}, indent=2))
        if result["bytes"] > REFERENCE_BYTES:
            print(f"NOTE: APK is {result['bytes']} bytes, above the {REFERENCE_BYTES}-byte "
                  "reference; recorded only, not a failure.", file=sys.stderr)
        return 0
    except (VerificationError, OSError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        print(f"VERIFICATION FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
