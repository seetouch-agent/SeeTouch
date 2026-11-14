"""模拟器演示（uiautomator2）：phase=login 登录与引导；phase=task 多应用任务。"""
from __future__ import annotations
import argparse, subprocess, sys, time
import xml.etree.ElementTree as ET

def sh(*a):
    return subprocess.run(["adb", *a], capture_output=True, text=True).stdout

def log(m): print(f"[demo] {m}", flush=True)

def tap_node(d, node_text, contains=False):
    root = ET.fromstring(d.dump_hierarchy())
    hit = None
    for n in root.iter("node"):
        t = (n.get("text") or "") + (n.get("content-desc") or "")
        if (node_text in t) if contains else (t == node_text):
            hit = n; break
    if hit is None:
        return False
    import re as _re
    x1, y1, x2, y2 = (int(v) for v in _re.findall(r"\d+", hit.get("bounds")))
    x, y = (x1 + x2) // 2, (y1 + y2) // 2
    sh("shell", "input", "motionevent", "DOWN", str(x), str(y))
    time.sleep(0.15)
    sh("shell", "input", "motionevent", "UP", str(x), str(y))
    return True

def screen_texts(d):
    try:
        root = ET.fromstring(d.dump_hierarchy())
    except Exception:
        return []
    out = []
    for n in root.iter("node"):
        t = (n.get("text") or "").strip()
        if t:
            out.append(t)
    return out

def connect():
    import uiautomator2 as u2
    d = u2.connect()
    d.screen_on()
    try:
        d.unlock()
    except Exception:
        pass
    return d

def click_text(d, text, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if tap_node(d, text):
            return True
        if tap_node(d, text, contains=True):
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
    d = connect()
    time.sleep(6)
    for step in range(14):
        labels = screen_texts(d)
        log(f"step {step}: {labels[:10]}")
        if labels and any("开始任务" in t for t in labels):
            return True
        if any("使用 Gradence" in t for t in labels):
            click_text(d, "使用 Gradence")
            time.sleep(8)
            edits = d(className="android.widget.EditText")
            n = edits.count
            log(f"webview edits: {n}")
            if n >= 2:
                edits[0].click(); time.sleep(1); d.send_keys("seetouch_e2e3")
                edits[1].click(); time.sleep(1); d.send_keys("StE2e!Pass2026")
                d.press("back"); time.sleep(1)
                if not click_text(d, "Sign In", 5):
                    d.press("enter")
                time.sleep(12)
            continue
        if any("我已阅读" in t for t in labels):
            click_text(d, "我已阅读"); time.sleep(1)
        before = labels
        advanced = False
        for label in ("同意并继续", "下一步", "继续", "进入应用", "完成", "开始设置"):
            if click_text(d, label, 2):
                advanced = True; break
        if not advanced:
            buttons = d(className="android.widget.Button")
            if buttons.count:
                buttons[-1].click(); advanced = True
        time.sleep(2)
        if screen_texts(d) == before:
            log("tap had no effect, trying keyboard/long-click")
            try:
                d(className="android.widget.Button").click()
            except Exception:
                pass
            d.press("tab"); time.sleep(1); d.press("enter"); time.sleep(2)
            if screen_texts(d) == before:
                try:
                    d(textContains="开始设置").long_click()
                except Exception:
                    pass
                sh("shell", "input", "keyevent", "66")
            time.sleep(2)
            if screen_texts(d) != before:
                log("keyboard fallback worked")
        time.sleep(2)
    return bool(d(textContains="开始任务").exists(timeout=3))

def task_phase(instruction: str) -> bool:
    d = connect()
    if not d(textContains="开始任务").exists(timeout=5):
        # 可能在配置页，尝试回到首页
        d.press("back"); time.sleep(2)
    edits = d(className="android.widget.EditText")
    if not edits.count:
        log("no instruction input"); return False
    edits[-1].click(); time.sleep(1)
    d.send_keys(instruction)
    d.press("back"); time.sleep(2)
    if not click_text(d, "开始任务", 5):
        return False
    deadline = time.time() + 300
    last = ""
    while time.time() < deadline:
        labels = " ".join(screen_texts(d))
        if labels != last:
            log(f"running: {labels[:120]}"); last = labels
        if any(k in labels for k in ("任务完成", "执行完成", "已完成")):
            time.sleep(3); return True
        if "任务失败" in labels:
            return False
        time.sleep(4)
    return False

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["login", "task"], required=True)
    ap.add_argument("--instruction", default="Open Settings, open About phone, press Home, then open Calculator and compute 7 times 8.")
    a = ap.parse_args()
    ok = login_phase() if a.phase == "login" else task_phase(a.instruction)
    log(f"{a.phase} ok={ok}")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
