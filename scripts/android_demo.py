"""在模拟器里走完「登录 → 复杂多应用任务」，供录屏使用。只用 adb，不依赖 uiautomator2。"""
from __future__ import annotations

import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

def adb(*args: str, timeout: int = 60) -> str:
    return subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout).stdout

def dump() -> ET.Element:
    for _ in range(3):
        adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
        out = subprocess.run(["adb", "exec-out", "cat", "/sdcard/ui.xml"], capture_output=True, text=True)
        if out.stdout.strip().startswith("<?xml"):
            return ET.fromstring(out.stdout)
        time.sleep(1)
    raise RuntimeError("uiautomator dump failed")

def nodes(root, cls=None, contains=None) -> list[ET.Element]:
    found = []
    for n in root.iter("node"):
        text = (n.get("text") or "") + "|" + (n.get("content-desc") or "")
        if cls and n.get("class") != cls:
            continue
        if contains and contains.lower() not in text.lower():
            continue
        found.append(n)
    return found

def center(node) -> tuple[int, int]:
    x1, y1, x2, y2 = (int(v) for v in re.findall(r"\d+", node.get("bounds")))
    return (x1 + x2) // 2, (y1 + y2) // 2

def tap(node):
    x, y = center(node)
    adb("shell", "input", "tap", str(x), str(y))

def tap_text(text, *, cls=None, timeout=20) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        hits = nodes(dump(), cls=cls, contains=text)
        if hits:
            tap(hits[0]); return True
        time.sleep(1)
    return False

def type_text(value: str):
    adb("shell", "input", "text", value.replace(" ", "%s"))

def log(msg: str):
    print(f"[demo] {msg}", flush=True)

def onboarding():
    tap_text("开始设置")
    time.sleep(1)
    tap_text("我已阅读")
    for label in ("下一步", "继续", "同意并继续", "开始设置"):
        if tap_text(label, timeout=3):
            break
    time.sleep(1)
    if not tap_text("使用 Gradence 账号登录", timeout=8):
        log("login button not found"); return False
    time.sleep(6)
    fields = [n for n in nodes(dump(), cls="android.widget.EditText")]
    log(f"webview inputs: {len(fields)}")
    if len(fields) < 2:
        return False
    tap(fields[0]); time.sleep(1); type_text("seetouch_e2e3")
    tap(fields[1]); time.sleep(1); type_text("StE2e!Pass2026")
    adb("shell", "input", "keyevent", "4")  # 收起键盘
    time.sleep(1)
    if not tap_text("Sign In", timeout=8):
        adb("shell", "keyevent", "66")
    time.sleep(10)
    return True

def finish_onboarding():
    for _ in range(4):
        root = dump()
        if nodes(root, contains="开始任务"):
            return True
        for label in ("下一步", "完成", "进入应用", "跳过", "继续"):
            hits = nodes(root, contains=label)
            if hits:
                tap(hits[0]); break
        time.sleep(2)
    return bool(nodes(dump(), contains="开始任务"))

def run_task(instruction: str) -> bool:
    root = dump()
    edits = nodes(root, cls="android.widget.EditText")
    if not edits:
        log("no instruction field"); return False
    tap(edits[-1]); time.sleep(1); type_text(instruction)
    adb("shell", "input", "keyevent", "4"); time.sleep(1)
    tap_text("开始任务", timeout=10)
    deadline = time.time() + 300
    while time.time() < deadline:
        root = dump()
        if nodes(root, contains="任务完成") or nodes(root, contains="已完成"):
            return True
        if nodes(root, contains="任务失败") or nodes(root, contains="失败"):
            return False
        time.sleep(5)
    return False

def main() -> int:
    adb("shell", "settings", "put", "secure", "enabled_accessibility_services",
        "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService")
    adb("shell", "settings", "put", "secure", "accessibility_enabled", "1")
    adb("shell", "am", "start", "-W", "-n", "com.seetouch.app/.ui.MainActivity")
    time.sleep(8)
    log("dumping first screen")
    print([n.get("text") for n in nodes(dump()) if n.get("text")][:12], flush=True)
    ok = onboarding()
    log(f"login ok={ok}")
    ok2 = finish_onboarding()
    log(f"onboarding ok={ok2}")
    if not ok or not ok2:
        return 1
    done = run_task("Open Settings, open About phone, press Home, then open Calculator and compute 7 times 8.")
    log(f"task ok={done}")
    return 0 if done else 1

if __name__ == "__main__":
    sys.exit(main())
