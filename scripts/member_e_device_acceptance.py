#!/usr/bin/env python3
"""Bounded, model-free emulator checks using the existing Android probes.

Every ADB invocation binds an explicit port/serial. Never clears app data or the
shared log buffer, alters credentials, or executes a business/model task.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "com.seetouch.app"
RUNNER = PACKAGE + ".test/androidx.test.runner.AndroidJUnitRunner"
SYSTEM = PACKAGE + ".SystemRecoveryInstrumentedTest"
PROCESS = PACKAGE + ".ProcessDeathRecoveryInstrumentedTest"
MARKER = "files/member-e-test-fixtures/process-recovery-seed.json"
VERIFIED = "files/member-e-test-fixtures/process-recovery-verified.json"
METHODS = (
    "eachInterruptionBlocksNativeCaptureAndRequiresAnExplicitContinue",
    "realScreenOffAndWakeDoNotAutomaticallyResume",
    "configurationRestartIsInterruptedRatherThanUserStopped",
    "actualNetworkLossAndRestorationRequireExplicitContinue",
    "actualLowBatteryBroadcastPausesUntilPowerIsRestoredAndUserContinues",
    "actualAccessibilityUnbindAndReconnectDoNotResumeAutomatically",
)


def utc():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def percentile(values, quantile=.95):
    values = sorted(values)
    if not values:
        return None
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0 for v in values):
        raise ValueError("Latency samples must be finite nonnegative numbers")
    offset = (len(values) - 1) * quantile
    lower = math.floor(offset)
    upper = math.ceil(offset)
    return values[lower] + (values[upper] - values[lower]) * (offset - lower)


def parse_instrumentation(text, returncode):
    """ADB/am can exit zero even when the JUnit run fails or is skipped."""
    codes = [int(n) for n in re.findall(r"^INSTRUMENTATION_STATUS_CODE:\s*(-?\d+)", text, re.M)]
    skipped = sum(n in (-3, -4) for n in codes)
    failed = sum(n in (-1, -2) for n in codes)
    passed = sum(n == 0 for n in codes)
    ok = re.search(r"^OK \((\d+) tests?\)", text, re.M)
    fatal = bool(re.search(r"FAILURES!!!|INSTRUMENTATION_FAILED|Process crashed|shortMsg=|INSTRUMENTATION_ABORTED", text))
    complete = bool(ok) and returncode == 0 and not fatal and not failed
    # A skipped/empty run is never a successful executed probe.
    status = "pass" if complete and passed > 0 and skipped == 0 else "skipped" if complete and skipped else "fail"
    return {"status": status, "passed_tests": passed, "failed_tests": failed,
            "skipped_tests": skipped, "junit_reported_tests": int(ok[1]) if ok else None,
            "instrumentation_complete": complete}


def provenance(apk, source=ROOT):
    with zipfile.ZipFile(apk) as archive:
        candidates = [n for n in archive.namelist() if n.endswith("build-provenance.json")]
        if len(candidates) != 1:
            raise ValueError("APK must have exactly one build-provenance.json")
        value = json.loads(archive.read(candidates[0]))
    inputs = value.get("inputs")
    if not isinstance(inputs, dict) or not inputs:
        raise ValueError("APK source provenance is empty")
    mismatches = []
    for name, expected in inputs.items():
        path = (source / name).resolve()
        if not path.is_relative_to(source.resolve()) or not path.is_file() or digest(path) != expected:
            mismatches.append(name)
    # Checking only names present in the APK misses newly added production files.
    actual = set()
    for folder in (source / "seetouch", source / "android/app/src/main"):
        actual.update(p.relative_to(source).as_posix() for p in folder.rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts)
    missing = sorted(actual - inputs.keys())
    if mismatches or missing:
        raise ValueError("APK differs from current source: " + json.dumps({"changed": mismatches, "absent_from_apk": missing}))
    return {"apk_sha256": digest(apk), "input_count": len(inputs), "manifest": value,
            "current_source_matches": True}


class Device:
    def __init__(self, adb, port, serial, directory):
        self.base = [str(adb), "-P", str(port), "-s", serial]
        self.directory = directory
        self.commands = []

    def command(self, *args, timeout=45, check=True):
        command = self.base + list(args)
        started = utc()
        begin = time.monotonic()
        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            self.commands.append({"argv": command, "started_utc": started, "elapsed_seconds": time.monotonic()-begin, "timeout": True})
            raise
        self.commands.append({"argv": command, "started_utc": started, "elapsed_seconds": time.monotonic()-begin, "exit_code": result.returncode})
        if check and result.returncode:
            raise RuntimeError("ADB failed: " + " ".join(args[:4]) + ": " + result.stderr[:250])
        return result

    def shell(self, *args, **kwargs):
        return self.command("shell", *args, **kwargs).stdout.strip()

    def metadata(self):
        keys = ("ro.product.brand", "ro.product.model", "ro.build.version.sdk", "ro.product.cpu.abi",
                "ro.build.fingerprint", "ro.hardware", "ro.kernel.qemu", "sys.boot_completed",
                "persist.sys.locale", "persist.sys.timezone")
        result = {key: self.shell("getprop", key) for key in keys}
        result.update(size=self.shell("wm", "size"), density=self.shell("wm", "density"),
                      battery=self.shell("dumpsys", "battery"))
        result["kind"] = "emulator" if result["ro.kernel.qemu"] == "1" else "physical"
        return result

    def require_emulator(self):
        data = self.metadata()
        if (data["ro.hardware"].lower() not in ("ranchu", "goldfish") or data["kind"] != "emulator"
                or not any("sdk" in data[k].lower() for k in ("ro.build.fingerprint", "ro.product.model"))):
            raise RuntimeError("Fault injection is restricted to the existing ranchu/goldfish SDK emulator")
        if data["sys.boot_completed"] != "1":
            raise RuntimeError("Device boot is incomplete")
        return data

    def pid(self):
        return self.shell("pidof", PACKAGE, check=False)

    def instrument(self, class_name, *extras, timeout=180):
        args = ["am", "instrument", "-w", "-r", "-e", "class", class_name]
        for key, value in extras:
            args += ["-e", key, value]
        args += [RUNNER]
        return self.command("shell", *args, timeout=timeout, check=False)

    def run_probe(self, class_name, *extras):
        started = utc()
        begin = time.monotonic()
        before_pid = self.pid()
        before = self.shell("dumpsys", "activity", "exit-info", PACKAGE)
        # am instrument restarts the app process. An already-enabled bound
        # service can remain stale during that transition; let the existing
        # fixture enable it afresh in the actual instrumented process.
        services = self.shell("settings", "get", "secure", "enabled_accessibility_services")
        component = PACKAGE + "/" + PACKAGE + ".device.SeeTouchAccessibilityService"
        def canonical(value):
            package, _, name = value.partition("/")
            return package + "/" + (package + name if name.startswith(".") else name)
        remaining = [value for value in services.split(":") if value and value != "null" and canonical(value) != component]
        if any(canonical(value) == component for value in services.split(":")):
            if remaining:
                self.shell("settings", "put", "secure", "enabled_accessibility_services", ":".join(remaining))
            else:
                self.shell("settings", "delete", "secure", "enabled_accessibility_services")
        coverage_name = f"member-e-device-{time.time_ns()}.ec"
        result = self.instrument(class_name, *extras, ("coverage", "true"),
                                 ("coverageFile", f"/data/data/{PACKAGE}/files/{coverage_name}"))
        text = result.stdout + result.stderr
        row = dict(parse_instrumentation(text, result.returncode), started_utc=started,
                   finished_utc=utc(), wall_seconds=time.monotonic()-begin, pid_before=before_pid,
                   pid_after=self.pid(), adb_exit_code=result.returncode, class_name=class_name,
                   crash_assessment="inspect_app_scoped_exit_info_and_instrumentation",
                   business_task_success=None)
        coverage_cmd = self.base + ["exec-out", "run-as", PACKAGE, "cat", "files/" + coverage_name]
        coverage = subprocess.run(coverage_cmd, capture_output=True, timeout=30)
        self.commands.append({"argv": coverage_cmd, "started_utc": utc(), "exit_code": coverage.returncode})
        row["coverage_collected"] = coverage.returncode == 0 and bool(coverage.stdout)
        if row["coverage_collected"]:
            target = self.directory / coverage_name
            target.write_bytes(coverage.stdout)
            row["coverage"] = {"path": coverage_name, "bytes": len(coverage.stdout), "sha256": digest(target)}
        return row, text, before, self.shell("dumpsys", "activity", "exit-info", PACKAGE)


def saved_settings(device):
    keys = (("secure", "enabled_accessibility_services"), ("secure", "accessibility_enabled"),
            ("global", "wifi_on"), ("global", "mobile_data"))
    return {"/".join(k): device.shell("settings", "get", *k) for k in keys}


def verified_marker(current, previous, seed_pid):
    value = json.loads(current)
    # Successful instrumentation may stop its app process on completion. Bind to
    # its newly written marker and fresh seed, not a post-completion live PID.
    if (current == previous or value.get("seed_pid") != seed_pid
            or not isinstance(value.get("verify_pid"), int) or value["verify_pid"] <= 0
            or value["verify_pid"] == seed_pid):
        raise RuntimeError("Verification marker does not belong to a new process in this run")
    return value


def restore_settings(device, original):
    # Exact original values, never a guessed baseline. No global log/data clearing.
    for key in ("secure/enabled_accessibility_services", "secure/accessibility_enabled"):
        namespace, name = key.split("/")
        value = original[key]
        if value == "null":
            device.shell("settings", "delete", namespace, name)
        else:
            device.shell("settings", "put", namespace, name, value)
    device.shell("svc", "wifi", "enable" if original["global/wifi_on"] in ("1", "2") else "disable")
    device.shell("svc", "data", "enable" if original["global/mobile_data"] == "1" else "disable")
    device.shell("dumpsys", "battery", "reset")
    device.shell("input", "keyevent", "224")
    device.shell("wm", "dismiss-keyguard")
    deadline = time.monotonic() + 8
    observed = saved_settings(device)
    while observed != original and time.monotonic() < deadline:
        time.sleep(.3)
        observed = saved_settings(device)
    return {"expected": original, "observed": observed, "matches": observed == original}


def process_probe(device, directory):
    """Seed is intentionally killed. Only the separate verify run can pass."""
    seed_args = device.base + ["shell", "am", "instrument", "-w", "-r", "-e", "class", PROCESS +
                             "#seedActiveCheckpointBeforeHostForceStop", "-e", "process_phase", "seed", RUNNER]
    seed_log = directory / "seed.log"
    started = utc()
    prior_marker = device.shell("run-as", PACKAGE, "cat", MARKER, check=False)
    # Seed temporarily changes only onboarding; if verify cannot finish, do not
    # claim four matching OS settings constitute complete cleanup.
    device.onboarding_cleanup_verified = False
    with seed_log.open("w", encoding="utf-8") as output:
        proc = subprocess.Popen(seed_args, stdout=output, stderr=subprocess.STDOUT)
        device.commands.append({"argv": seed_args, "started_utc": started, "host_pid": proc.pid})
        try:
            deadline = time.monotonic() + 50
            seed = None
            while time.monotonic() < deadline and proc.poll() is None:
                marker = device.shell("run-as", PACKAGE, "cat", MARKER, check=False)
                if marker != prior_marker:
                    try:
                        candidate = json.loads(marker)
                        if str(candidate.get("seed_pid")) == device.pid():
                            seed = candidate
                            break
                    except ValueError:
                        pass
                time.sleep(.3)
            if seed is None:
                raise RuntimeError("No new seed marker bound to the active app PID within 50 seconds")
            write_json(directory / "seed.json", seed)
            device.shell("am", "force-stop", PACKAGE)
            proc.wait(timeout=15)
            if device.pid():
                raise RuntimeError("Seed process did not stop")
            restart = device.shell("am", "start", "-W", "-n", PACKAGE + "/.ui.MainActivity")
            (directory / "restart.log").write_text(restart, encoding="utf-8")
            new_pid = device.pid()
            if not new_pid or new_pid == str(seed["seed_pid"]):
                raise RuntimeError("Restart did not cross an Android PID boundary")
            prior_verified = device.shell("run-as", PACKAGE, "cat", VERIFIED, check=False)
            row, text, before, after = device.run_probe(PROCESS + "#verifyCheckpointAfterHostForceStopAndMainActivityRestart", ("process_phase", "verify"))
            row.update(seed_pid=seed["seed_pid"], restart_pid=new_pid, seed_expected_interruption=True,
                       seed_adb_exit_code=proc.returncode, seed_is_pass=False)
            verified = device.shell("run-as", PACKAGE, "cat", VERIFIED, check=False)
            if row["status"] == "pass":
                value = verified_marker(verified, prior_verified, seed["seed_pid"])
                write_json(directory / "verified.json", value)
                device.onboarding_cleanup_verified = True
            return row, text, before, after
        finally:
            if proc.poll() is None:
                # The host ADB child belongs to this probe; do not kill any ADB server.
                proc.terminate()
                proc.wait(timeout=10)
                device.shell("am", "force-stop", PACKAGE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("inventory", "recover"))
    parser.add_argument("--adb", type=Path, required=True)
    parser.add_argument("--adb-port", type=int, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--app-apk", type=Path)
    parser.add_argument("--test-apk", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args(argv)
    if not 1 <= args.adb_port <= 65535 or args.repeat < 1 or not args.adb.is_file():
        parser.error("Require an existing adb executable, valid port and positive repeat")
    if args.mode == "recover" and (args.adb_port == 5037 or not args.serial.startswith("emulator-")):
        parser.error("Recovery injection requires an isolated ADB port and explicit emulator serial")
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Evidence output must be new or empty")
    if args.mode == "recover" and (not args.app_apk or not args.test_apk):
        parser.error("Current app and test APKs are required; no implicit use of an old installation")
    args.output.mkdir(parents=True, exist_ok=True)
    device = Device(args.adb, args.adb_port, args.serial, args.output)
    report = {"schema_version": 1, "protocol_id": "member-e-device-recovery-v1", "started_utc": utc(),
              "mode": args.mode, "serial": args.serial, "adb_port": args.adb_port,
              "formal_acceptance": False, "paid_model_calls": 0, "results": [],
              "harness_sha256": digest(__file__), "scheduled_count": 7 * args.repeat if args.mode == "recover" else 0,
              "limitations": ["Synthetic recovery probes; no business task/model capability result",
                              "Physical/OEM, PR-01 step latency, PR-04/05/06 response latency and 24h stability remain unmeasured",
                              "Host instrumentation wall time is not system step latency",
                              "No absent crash logs are treated as proof of a crash-free task"]}
    initial = None
    try:
        report["device"] = device.require_emulator() if args.mode == "recover" else device.metadata()
        if args.mode == "recover" and "UPDATES STOPPED" in report["device"].get("battery", ""):
            raise RuntimeError("Existing battery override detected; preserve its owner state before using recovery probes")
        report["source_probe_hashes"] = {p.relative_to(ROOT).as_posix(): digest(p) for p in (ROOT / "android/app/src/androidTest").rglob("*") if p.is_file()}
        if args.mode == "inventory":
            report["settings"] = saved_settings(device)
            report["package"] = device.shell("dumpsys", "package", PACKAGE)
            return 0
        report["build"] = provenance(args.app_apk)
        report["test_apk_sha256"] = digest(args.test_apk)
        for apk in (args.app_apk, args.test_apk):
            result = device.command("install", "-r", str(apk.resolve()), timeout=120)
            if "Success" not in result.stdout:
                raise RuntimeError("Installation did not report Success")
        report["installed_package"] = device.shell("dumpsys", "package", PACKAGE)
        report["installed_instrumentation"] = device.shell("pm", "list", "instrumentation", PACKAGE + ".test")
        initial = saved_settings(device)
        write_json(args.output / "reset-before.json", initial)
        for repeat in range(1, args.repeat + 1):
            for case in (*METHODS, "process_death"):
                case_dir = args.output / f"r{repeat:02d}-{case}"
                case_dir.mkdir()
                try:
                    if case == "process_death":
                        row, text, before, after = process_probe(device, case_dir)
                    else:
                        row, text, before, after = device.run_probe(SYSTEM + "#" + case)
                    (case_dir / "instrumentation.log").write_text(text, encoding="utf-8")
                    (case_dir / "exit-before.txt").write_text(before, encoding="utf-8")
                    (case_dir / "exit-after.txt").write_text(after, encoding="utf-8")
                except Exception as error:
                    row = {"status": "fail", "error_type": type(error).__name__, "error": str(error)[:500]}
                row.update(case_id=case, repeat_index=repeat)
                write_json(case_dir / "result.json", row)
                report["results"].append(row)
                write_json(args.output / "report.json", report)
                print(f"r{repeat:02d} {case}: {row['status']}", flush=True)
                if row["status"] != "pass":
                    # Stop dependent injections after an invalid run; preserve scheduled denominator.
                    raise RuntimeError("Probe did not pass; inspect evidence before further injections")
        return 0
    except Exception as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)[:1500]}
        print(report["error"], file=sys.stderr)
        return 1
    finally:
        if initial is not None:
            try:
                # A timed-out host ADB client does not imply Android tests ended.
                # End this dedicated package before restoring to avoid @After races.
                device.shell("am", "force-stop", PACKAGE)
                if device.pid():
                    raise RuntimeError("Owned instrumentation process still running before reset")
                report["reset"] = restore_settings(device, initial)
                report["reset"]["onboarding_cleanup_verified"] = getattr(device, "onboarding_cleanup_verified", True)
                if not report["reset"]["onboarding_cleanup_verified"]:
                    report["reset"]["matches"] = False
                    report["reset"]["reason"] = "Process seed cleanup was not verified; onboarding may remain changed"
            except Exception as error:
                report["reset"] = {"matches": False, "error_type": type(error).__name__}
        report["finished_utc"] = utc()
        report["counts"] = {status: sum(r["status"] == status for r in report["results"]) for status in ("pass", "fail", "skipped")}
        report["counts"]["not_run"] = report["scheduled_count"] - len(report["results"])
        write_json(args.output / "commands.json", device.commands)
        write_json(args.output / "report.json", report)
        if initial is not None and not report["reset"].get("matches"):
            print("Reset was not verified; inspect report.json before reuse", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
