"""Model-free cold-start observations on the dedicated emulator.

Measures an upper observation bound through synthetic text readback. ADB/UI dump
overhead is included; Activity TotalTime alone never passes PR-07.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.member_e_device_acceptance import (  # noqa: E402
    Device, PACKAGE, digest, percentile, provenance, restore_settings,
    saved_settings, utc, write_json,
)


def settings_equivalent(expected, observed):
    """Android may flatten the same ComponentName in short or full form."""
    services_key = "secure/enabled_accessibility_services"

    def components(value):
        result = set()
        for item in value.split(":"):
            if not item or item == "null":
                continue
            package, separator, name = item.partition("/")
            result.add(package + separator + (package + name if name.startswith(".") else name))
        return result

    if expected.keys() != observed.keys():
        return False
    return all(components(value) == components(observed[key]) if key == services_key
               else value == observed[key] for key, value in expected.items())


def editable_home(xml):
    root = ET.fromstring(xml)
    nodes = list(root.iter("node"))
    if not any(n.get("text") == "开始任务" for n in nodes):
        return None
    for node in nodes:
        if (node.get("package") == PACKAGE and node.get("class") == "android.widget.EditText"
                and node.get("enabled") == "true" and node.get("focusable") == "true"):
            match = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
            if match:
                x1, y1, x2, y2 = map(int, match.groups())
                if x2 > x1 and y2 > y1:
                    return ((x1 + x2) // 2, (y1 + y2) // 2)
    return None


def ui(device, remote):
    try:
        output = device.shell("uiautomator", "dump", "--compressed", remote, timeout=20)
        if "dumped" not in output.lower():
            raise RuntimeError("UI dump did not complete")
        text = device.shell("cat", remote)
        ET.fromstring(text)
        return text
    finally:
        device.shell("rm", "-f", remote)


def cold_start(device, repeat):
    device.shell("am", "force-stop", PACKAGE)
    if device.pid():
        raise RuntimeError("App is still running; not a cold start")
    start_utc = utc()
    begin = time.monotonic()
    activity = device.shell("am", "start", "-W", "-n", PACKAGE + "/.ui.MainActivity")
    remote = f"/data/local/tmp/seetouch-startup-{time.time_ns()}.xml"
    before = ui(device, remote)
    center = editable_home(before)
    if center is None:
        return {"status": "pending", "reason": "No enabled task input on home; complete onboarding through normal UI first",
                "repeat_index": repeat, "started_utc": start_utc, "activity_launch": activity,
                "observation_seconds": time.monotonic() - begin, "pid": device.pid()}
    text = f"seetouch_probe_{repeat:02d}"
    device.shell("input", "tap", *(str(v) for v in center))
    device.shell("input", "text", text)
    observed = ui(device, remote)
    elapsed = time.monotonic() - begin
    input_matches = any(n.get("class") == "android.widget.EditText" and n.get("text") == text
                        for n in ET.fromstring(observed).iter("node"))
    total = re.search(r"^TotalTime:\s*(\d+)", activity, re.M)
    return {"status": "observed" if input_matches else "fail", "repeat_index": repeat,
            "started_utc": start_utc, "pid": device.pid(), "activity_launch": activity,
            "activity_total_time_ms": int(total[1]) if total else None,
            "typed_input_readback": input_matches, "observed_input_ready_upper_seconds": elapsed,
            "within_8s_observed": input_matches and elapsed <= 8,
            "pr07_verdict": "upper_bound_within_8s" if input_matches and elapsed <= 8 else "inconclusive",
            "business_task_started": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", type=Path, required=True)
    parser.add_argument("--adb-port", type=int, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--app-apk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args(argv)
    if args.adb_port == 5037 or not args.serial.startswith("emulator-") or args.repeat < 1:
        parser.error("Require isolated port, emulator serial and positive repeat")
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Output must be new or empty")
    args.output.mkdir(parents=True, exist_ok=True)
    device = Device(args.adb, args.adb_port, args.serial, args.output)
    report = {"protocol_id": "member-e-startup-observation-v1", "started_utc": utc(),
              "formal_acceptance": False, "paid_model_calls": 0, "results": [],
              "scheduled_count": args.repeat, "harness_sha256": digest(__file__),
              "limitations": ["Official emulator only; no physical/OEM result", "Includes ADB and UIAutomator observation overhead",
                              "A value over 8 seconds is inconclusive for PR-07, not proof the app itself missed it",
                              "No business task, PR-01 step latency or task crash-free rate measured"]}
    code = 1
    installed = False
    original_settings = None
    try:
        report["device"] = device.require_emulator()
        if "UPDATES STOPPED" in report["device"].get("battery", ""):
            raise RuntimeError("Existing battery override belongs to another preparation; preserve it")
        report["build"] = provenance(args.app_apk)
        original_settings = saved_settings(device)
        report["reset_before"] = original_settings
        result = device.command("install", "-r", str(args.app_apk.resolve()), timeout=120)
        if "Success" not in result.stdout:
            raise RuntimeError("APK installation did not report Success")
        installed = True
        device.shell("input", "keyevent", "224")
        device.shell("wm", "dismiss-keyguard")
        for repeat in range(1, args.repeat + 1):
            row = cold_start(device, repeat)
            report["results"].append(row)
            write_json(args.output / "report.json", report)
            print(f"startup r{repeat:02d}: {row['status']}", flush=True)
            if row["status"] != "observed":
                break
        samples = [r["observed_input_ready_upper_seconds"] for r in report["results"] if r["status"] == "observed"]
        report["observation_upper_seconds"] = {"n": len(samples), "missing": args.repeat-len(samples),
            "mean": sum(samples)/len(samples) if samples else None, "p50": percentile(samples, .5), "p95": percentile(samples)}
        code = 0 if len(samples) == args.repeat else 1
    except Exception as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)[:500]}
    finally:
        try:
            # Task text is only remember{} state in MainActivity, not a saved setting.
            if installed:
                device.shell("am", "force-stop", PACKAGE)
                device.shell("am", "start", "-W", "-n", PACKAGE + "/.ui.MainActivity")
                after = ui(device, f"/data/local/tmp/seetouch-startup-reset-{time.time_ns()}.xml")
                reset = not any(n.get("class") == "android.widget.EditText" and n.get("text", "").startswith("seetouch_probe_")
                                for n in ET.fromstring(after).iter("node"))
                report["synthetic_text_cleared"] = reset
                if not reset:
                    code = 1
        except Exception as error:
            report["reset_error_type"] = type(error).__name__
            code = 1
        # Cleanup is outside every cold_start timer. A force-stop can disable
        # an accessibility service, so clearing task text alone is insufficient.
        if original_settings is not None:
            try:
                reset = restore_settings(device, original_settings)
                reset["raw_matches"] = reset["matches"]
                reset["matches"] = settings_equivalent(reset["expected"], reset["observed"])
                report["reset"] = reset
                if not reset["matches"]:
                    code = 1
            except Exception as error:
                report["reset"] = {"matches": False, "error_type": type(error).__name__}
                code = 1
        report["finished_utc"] = utc()
        write_json(args.output / "commands.json", device.commands)
        write_json(args.output / "report.json", report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
