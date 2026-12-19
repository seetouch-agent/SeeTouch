"""Offline by default; --run uses exclusively the API34 test AVD after the live task."""
import argparse
import hashlib
import atexit
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from goal_file import build_record

area = Path(__file__).resolve().parents[2] / "seetouch-combined-20261208"
folder = area / "build-output" / "dispatch-r18"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--run", action="store_true", help="take the dedicated AVD after handoff")
parser.add_argument("--receipt", help="new subdirectory; prior results are preserved")
parser.add_argument("--notification-only", action="store_true",
                    help="run only the native post-approval frame and real notification shade fixture")
parser.add_argument("--test-only-notification", action="store_true",
                    help="use the separately built and signed r18 notification fixture on the same main APK")
parser.add_argument("--drawn-shade", action="store_true",
                    help="require two physical frames showing the expanded panel before saving its image")
parser.add_argument("--extra", action="append", default=[], metavar="Class#method",
                    help="specific r18 instrumentation method to append")
args = parser.parse_args()
notification = ("NativePendingConfirmationInstrumentedTest",
                "approvalDoesNotCoverNextFrameAndShadeActionsStayBoundToTheirRequest")
if args.notification_only and args.extra:
    parser.error("the notification fixture is a separate run")
if args.test_only_notification and not args.notification_only:
    parser.error("the supplemental test package is limited to the single notification fixture")
if args.drawn_shade and not args.test_only_notification:
    parser.error("--drawn-shade requires the notification-only supplemental fixture")
if args.receipt is None:
    args.receipt = ("notification-drawn-shade" if args.drawn_shade else "notification-test-only"
                    if args.test_only_notification else ("notification" if args.notification_only else "combined"))
if not re.fullmatch(r"[A-Za-z0-9_-]+", args.receipt):
    parser.error("invalid receipt directory")
results = folder / args.receipt
methods = [
    ("ApprovalReuseAfterTakeoverTest","missingFieldReplansWithoutPause"),
    ("ApprovalReuseAfterTakeoverTest","lostAcknowledgementDoesNotRepeatClickOrPause"),
    ("ConfirmationOverlayOpenTest","visibleApprovalDispatchesOpenExactlyOnce"),
    ("ApprovalReuseAfterTakeoverTest","rewordedOpenAfterActualTakeoverUsesTheSingleApproval"),
    ("ConfirmationOverlayOpenTest","notificationShadeStillProtected"),
    ("PasswordProtectionInstrumentedTest","ordinarySearchRemainsUsableAndMeasuresInspectionLatency"),
    ("PasswordProtectionInstrumentedTest","genuineTextPasswordMetadataIsMasked"),
    ("PasswordProtectionInstrumentedTest","visibleSearchHintIsNotInputAndTypeReplacesValue"),
    ("ConfirmationOverlayOpenTest","localizedSettingsUsesOneApproval"),
    ("ConfirmationOverlayOpenTest","changedWidgetOnDefaultHomeDispatchesOnlyTheBoundLauncher"),
]
if args.notification_only:
    methods = [notification]
for extra in args.extra:
    if not re.fullmatch(r"[A-Za-z]\w*#[A-Za-z]\w*", extra):
        parser.error("invalid Class#method")
    candidate = tuple(extra.split("#"))
    if candidate == notification:
        parser.error("use --notification-only for the native notification fixture")
    if candidate[0] == "NotallyTitleInputTest":
        parser.error("NotallyTitleInputTest requires its separate empty-note fixture; use notally_instrument.py")
    if candidate in methods:
        parser.error(f"duplicate method: {extra}")
    methods.append(candidate)
sources = area / "inputs/dispatch-r18/android/app/src/androidTest/java/com/seetouch/app"
for cls, method in methods:
    source = (sources / f"{cls}.kt").read_text(encoding="utf-8")
    if not re.search(r"@Test\s+fun\s+" + re.escape(method) + r"\s*\(", source):
        parser.error(f"method absent from r18 source: {cls}#{method}")
if not args.run:
    print("OFFLINE PLAN: no ADB calls, no device changes")
    for cls, method in methods:
        print(f"{cls}#{method}")
    sys.exit(0)
adb = area.parent / "android-toolchain-20261027/sdk/platform-tools/adb.exe"
target = [str(adb), "-P", "5080", "-s", "emulator-5580"]
def run(*args):
    return subprocess.check_output(target + list(args), timeout=160).decode("utf-8", "replace").strip()
assert run("shell","getprop","ro.boot.qemu.avd_name") == "seetouch_bili_wechat_r8"
assert run("shell","getprop","sys.boot_completed") == "1"
assert run("shell","getprop","ro.build.version.sdk") == "34"
verification = build_record()
app = folder / "outputs/apk/debug/app-debug.apk"
test_folder = folder
if args.test_only_notification:
    test_folder = folder.parent / ("qa-notification-drawn-r18" if args.drawn_shade else "qa-notification-r18")
    supplemental = json.loads((test_folder / "verification.json").read_text(encoding="utf-8-sig"))
    assert supplemental["reference"] == folder.name and supplemental["application"] == verification["application"]
    assert supplemental["instrumentation"]["package"] == "com.seetouch.app.test"
    assert supplemental["instrumentation"]["signer_sha256"] == verification["application"]["signer_sha256"]
    relative = "android/app/src/androidTest/java/com/seetouch/app/NativePendingConfirmationInstrumentedTest.kt"
    staged = json.loads((test_folder / "build-inputs.json").read_text(encoding="utf-8-sig"))
    saved = next(row["sha256"] for row in staged if row["path"].replace(chr(92), "/") == relative)
    source_dir = Path(__file__).resolve().parent
    if args.drawn_shade:
        source_dir /= "notification-laid-out"
    assert saved == hashlib.sha256((source_dir / Path(relative).name).read_bytes()).hexdigest()
    verification = supplemental
test = test_folder / "outputs/apk/androidTest/debug/app-debug-androidTest.apk"
def apk_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def installed_digest(package):
    paths = run("shell", "pm", "path", package).splitlines()
    if not paths:
        return None
    if len(paths) != 1 or not paths[0].startswith("package:/"):
        raise RuntimeError(f"expected a single installed APK for {package}")
    return run("shell","sha256sum",paths[0].removeprefix("package:")).split()[0]
for path, section in ((app,"application"), (test,"instrumentation")):
    assert verification[section]["sha256"] == apk_digest(path)
if installed_digest("com.seetouch.app") != verification["application"]["sha256"]:
    raise RuntimeError("installed SeeTouch is not the verified live-task r18 APK")
if args.notification_only:
    package = run("shell","dumpsys","package","com.seetouch.app")
    if not re.search(r"android\.permission\.POST_NOTIFICATIONS:\s*granted=true\b",package):
        raise RuntimeError("native notification fixture requires notifications already enabled on this AVD")
results.mkdir(exist_ok=False)
component = "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService"
key = "enabled_accessibility_services"
original_services = run("shell","settings","get","secure",key)
original_enabled = run("shell","settings","get","secure","accessibility_enabled")
assert original_services in ("null", "", component) and original_enabled in ("0", "1", "null")
binding = []

def observe(name):
    output = run("shell","dumpsys","accessibility")
    bound = re.search(r"(?m)^\s*Bound services:(.*)$", output)
    crashed = re.search(r"(?m)^\s*Crashed services:(.*)$", output)
    row = {"stage": name, "timestamp": time.time(), "bound": bool(bound and "SeeTouch" in bound[1]),
           "crashed": bool(crashed and "SeeTouchAccessibilityService" in crashed[1]),
           "configured": run("shell","settings","get","secure",key) == component}
    binding.append(row)
    (results / "binding.json").write_text(json.dumps(binding, indent=2),encoding="utf-8")
    return row

def restore():
    for name, value in ((key, original_services), ("accessibility_enabled", original_enabled)):
        if value in ("", "null"):
            run("shell", "settings", "delete", "secure", name)
        else:
            run("shell", "settings", "put", "secure", name, value)
    for _ in range(12):
        time.sleep(.5)
        row = observe("restored_after_suite")
        if original_services != component or original_enabled != "1" or (row["bound"] and not row["crashed"]):
            break
    final = [run("shell","settings","get","secure", name) for name in (key, "accessibility_enabled")]
    ok = final == [original_services, original_enabled]
    if original_services == component and original_enabled == "1":
        ok = ok and row["bound"] and not row["crashed"]
    (results / "restoration.json").write_text(json.dumps({"restored": ok, "bound": row["bound"],
        "configured": row["configured"], "crashed": row["crashed"]}, indent=2), encoding="utf-8")
    if not ok:
        raise RuntimeError("accessibility settings or post-suite binding were not restored")

observe("before_install")
atexit.register(restore)
if installed_digest("com.seetouch.app.test") != verification["instrumentation"]["sha256"]:
    assert "Success" in run("install","-r","-t",str(test))
assert installed_digest("com.seetouch.app.test") == verification["instrumentation"]["sha256"]
observe("after_install")
# Updating the APK may leave the component enabled but marked as crashed.
# Verify a genuine binding once; each fixture then manages its own enable/restore pair.
run("shell","settings","delete","secure",key)
time.sleep(1)
run("shell","settings","put","secure",key,component)
run("shell","settings","put","secure","accessibility_enabled","1")
for _ in range(10):
    state = observe("preflight_bind")
    if state["bound"] and not state["crashed"]:
        break
    time.sleep(.5)
else:
    raise RuntimeError("SeeTouch service did not bind before the suite")
run("shell","settings","delete","secure",key)
time.sleep(1)
assert not observe("fixture_owns_next_bind")["bound"]
def tasks():
    result=run("shell","run-as com.seetouch.app sh -c 'ls files/runs 2>/dev/null || true'")
    return set(re.findall(r"\btask_[0-9]+_[a-fA-F0-9]+\b",result))
receipt={"api":"34","avd":"seetouch_bili_wechat_r8","serial":"emulator-5580","adb_port":5080,
         "apk_sha256":verification["application"]["sha256"],
         "instrumentation_source":test_folder.name,
         "suite":"native_notification" if args.notification_only else "combined",
         "instrumentation_sha256":verification["instrumentation"]["sha256"],"tests":[]}
for cls, method in methods:
    before=set() if args.notification_only else tasks()
    log=run("shell","am","instrument","-w","-r","-e","class",f"com.seetouch.app.{cls}#{method}","com.seetouch.app.test/androidx.test.runner.AndroidJUnitRunner")
    (results/(str(len(receipt["tests"])+1)+"-"+method+".txt")).write_text(log,encoding="utf-8")
    codes = re.findall(r"INSTRUMENTATION_STATUS_CODE: (-?\d+)", log)
    ok=("OK (1 test)" in log and "FAILURES" not in log and codes == ["1", "0"]
        and f"INSTRUMENTATION_STATUS: test={method}" in log)
    result={"method":method,"passed":ok}
    if args.test_only_notification:
        fields = dict(re.findall(r"(?m)^INSTRUMENTATION_RESULT: (qa_[a-z_]+)=([^\r\n]+)", log))
        result["fixture"] = fields
        try:
            fraction = float(fields["qa_first_frame_changed_fraction"])
            result["passed"] &= (0.0 <= fraction <= .04 and fields.get("qa_distinct_requests") == "true"
                                 and fields.get("qa_native_clicks") == "1"
                                 and fields.get("qa_worker_stage") == "second_denied")
        except (KeyError, ValueError):
            result["passed"] = False
        name = fields.get("qa_shade_capture", "")
        if re.fullmatch(r"qa-notification-shade-[0-9a-f-]{36}\.png", name):
            path = "cache/" + name
            expected = run("shell","run-as","com.seetouch.app","sha256sum",path).split()[0]
            size = int(run("shell","run-as","com.seetouch.app","wc","-c",path).split()[0])
            assert 0 < size <= 8 * 1024 * 1024
            raw = bytearray()
            for start in range(0, size, 65536):
                chunk = subprocess.check_output(target + ["exec-out","run-as","com.seetouch.app","dd",
                    "if="+path,"bs=65536",f"skip={start//65536}","count=1","status=none"],timeout=20)
                assert len(chunk) == min(65536, size-start)
                raw.extend(chunk)
            assert hashlib.sha256(raw).hexdigest() == expected and raw.startswith(bytes.fromhex("89504e470d0a1a0a"))
            (results/"real-system-shade.png").write_bytes(raw)
            result["shade_png_sha256"] = expected
            run("shell","run-as","com.seetouch.app","rm",path)
        result["passed"] &= ("shade_png_sha256" in result and int(fields.get("qa_shade_title_matches","0")) > 0)
        if args.drawn_shade:
            result["passed"] &= float(fields.get("qa_shade_panel_changed_fraction","0")) >= .35
    if not ok:
        print(log[-2100:],flush=True)
    new_tasks = set() if args.notification_only else tasks()-before
    for task in sorted(new_tasks):
        raw=run("shell","run-as","com.seetouch.app","cat",f"files/runs/{task}/interactions.jsonl")
        events=[json.loads(line) for line in raw.splitlines() if line.strip()]
        result.update(task_id=task,pauses=sum(x["type"]=="recovery_pause" for x in events),
                      blocked_repeats=sum(x["type"]=="uncertain_repeat_blocked" for x in events),
                      confirms=sum(x["type"]=="confirmation" for x in events))
        if method=="missingFieldReplansWithoutPause":
            trace=run("shell","run-as","com.seetouch.app","cat",f"files/runs/{task}/trace.jsonl")
            first=json.loads(trace.splitlines()[0])["execution"]
            result["first_execution"]={k:first.get(k) for k in ("action_type","error_code","dispatched")}
            result["passed"] &= first.get("error_code")=="no_focused_input" and first.get("dispatched") is False
        if method == "changedWidgetOnDefaultHomeDispatchesOnlyTheBoundLauncher":
            confirmations = [e for e in events if e["type"] == "confirmation"]
            result["home_open_evidence"] = [
                {k:e.get(k) for k in ("action","approved","category","source_app","target_package")}
                for e in confirmations
            ]
            result["passed"] &= (len(confirmations) == 1 and confirmations[0].get("approved") is True
                and confirmations[0].get("target_package") == "com.android.settings"
                and confirmations[0].get("source_app") == "com.google.android.apps.nexuslauncher"
                and confirmations[0].get("category") == "cross_app")
    if method in ("missingFieldReplansWithoutPause","lostAcknowledgementDoesNotRepeatClickOrPause"):
        count=int(method.startswith("lostAck"))
        result["passed"] &= result.get("pauses")==count and result.get("blocked_repeats")==count
    if method == "changedWidgetOnDefaultHomeDispatchesOnlyTheBoundLauncher":
        result["passed"] &= "home_open_evidence" in result
    if method in ("visibleApprovalDispatchesOpenExactlyOnce","localizedSettingsUsesOneApproval",
                  "rewordedOpenAfterActualTakeoverUsesTheSingleApproval"):
        result["passed"] &= result.get("confirms") == 1 and result.get("pauses") == 0
    receipt["tests"].append(result)
    (results/"emulator.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    print(result,flush=True)
atexit.unregister(restore)
restore()
sys.exit(0 if all(r["passed"] for r in receipt["tests"]) else 1)
