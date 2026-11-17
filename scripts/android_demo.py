"""模拟器演示：phase=login 登录与引导；phase=task 多应用任务。"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


def sh(*args: str) -> str:
    return subprocess.run(["adb", *args], capture_output=True, text=True).stdout


def log(message: str) -> None:
    print(f"[demo] {message}", flush=True)


def tap_node(device, text: str) -> bool:
    root = ET.fromstring(device.dump_hierarchy())
    hit = None
    for node in root.iter("node"):
        label = (node.get("text") or "") + (node.get("content-desc") or "")
        if text in label:
            hit = node
            break
    if hit is None:
        return False
    x1, y1, x2, y2 = (int(value) for value in re.findall(r"\d+", hit.get("bounds")))
    x, y = (x1 + x2) // 2, (y1 + y2) // 2
    sh("shell", "input", "motionevent", "DOWN", str(x), str(y))
    time.sleep(0.15)
    sh("shell", "input", "motionevent", "UP", str(x), str(y))
    return True


def screen_texts(device) -> list[str]:
    try:
        root = ET.fromstring(device.dump_hierarchy())
    except Exception:
        return []
    return [node.get("text").strip() for node in root.iter("node") if node.get("text")]


def click_text(device, text: str, timeout: float = 8) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if tap_node(device, text):
            return True
        time.sleep(0.5)
    return False


def login_phase() -> bool:
    sh("shell", "locksettings", "set-disabled", "true")
    sh("shell", "svc", "power", "stayon", "true")
    sh("shell", "settings", "put", "secure", "enabled_accessibility_services",
       "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService")
    sh("shell", "settings", "put", "secure", "accessibility_enabled", "1")
    sh("shell", "am", "start", "-W", "-n", "com.seetouch.app/.ui.MainActivity")
    time.sleep(6)

    import uiautomator2 as u2

    device = u2.connect()
    device.screen_on()
    for step in range(14):
        labels = screen_texts(device)
        log(f"step {step}: {labels[:8]}")
        if any("开始任务" in label for label in labels):
            return True
        if any("使用 Gradence" in label for label in labels):
            click_text(device, "使用 Gradence")
            time.sleep(8)
            edits = device(className="android.widget.EditText")
            count = edits.count
            log(f"webview edits: {count}")
            if count >= 2:
                edits[0].click()
                time.sleep(1)
                device.send_keys("seetouch_e2e3")
                edits[1].click()
                time.sleep(1)
                device.send_keys("StE2e!Pass2026")
                device.press("back")
                time.sleep(1)
                if not click_text(device, "Sign In", 5):
                    device.press("enter")
                time.sleep(12)
            continue
        if any("我已阅读" in label for label in labels):
            click_text(device, "我已阅读")
            time.sleep(1)
        advanced = False
        for label in ("同意并继续", "下一步", "继续", "进入应用", "完成", "开始设置"):
            if click_text(device, label, 2):
                advanced = True
                break
        if not advanced:
            buttons = device(className="android.widget.Button")
            if buttons.count:
                buttons[-1].click()
        time.sleep(3)
    return any("开始任务" in label for label in screen_texts(device))


def task_phase(instruction: str) -> bool:
    import uiautomator2 as u2

    device = u2.connect()
    if not any("开始任务" in label for label in screen_texts(device)):
        device.press("back")
        time.sleep(2)
    edits = device(className="android.widget.EditText")
    if not edits.count:
        log("no instruction input")
        return False
    edits[-1].click()
    time.sleep(1)
    device.send_keys(instruction)
    device.press("back")
    time.sleep(2)
    if not click_text(device, "开始任务", 5):
        return False
    deadline = time.time() + 300
    last = ""
    while time.time() < deadline:
        labels = " ".join(screen_texts(device))
        if labels != last:
            log(f"running: {labels[:100]}")
            last = labels
        if any(key in labels for key in ("任务完成", "执行完成", "已完成")):
            time.sleep(3)
            return True
        if "任务失败" in labels:
            return False
        time.sleep(4)
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["login", "task"], required=True)
    parser.add_argument("--instruction", default=(
        "Open Settings, open About phone, press Home, then open Calculator and compute 7 times 8."
    ))
    args = parser.parse_args()
    ok = login_phase() if args.phase == "login" else task_phase(args.instruction)
    log(f"{args.phase} ok={ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
