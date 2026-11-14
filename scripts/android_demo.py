"""模拟器演示：phase=login 完成登录与引导；phase=task 执行多应用任务。"""
from __future__ import annotations
import argparse, re, subprocess, sys, time
import xml.etree.ElementTree as ET

def adb(*a, timeout=90):
    return subprocess.run(["adb", *a], capture_output=True, text=True, timeout=timeout).stdout

def dump():
    for _ in range(4):
        adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
        out = subprocess.run(["adb", "exec-out", "cat", "/sdcard/ui.xml"], capture_output=True, text=True)
        if out.stdout.strip().startswith("<?xml"):
            return ET.fromstring(out.stdout)
        time.sleep(1)
    raise RuntimeError("dump failed")

def all_nodes(root):
    return list(root.iter("node"))

def center(n):
    x1, y1, x2, y2 = (int(v) for v in re.findall(r"\d+", n.get("bounds")))
    return (x1 + x2) // 2, (y1 + y2) // 2

def tap(n):
    x, y = center(n); adb("shell", "input", "tap", str(x), str(y))

def find(root, text, cls=None):
    hits = []
    for n in all_nodes(root):
        label = (n.get("text") or "") + "|" + (n.get("content-desc") or "")
        if text.lower() in label.lower() and (cls is None or n.get("class") == cls):
            hits.append(n)
    return hits

def texts(root):
    return [n.get("text") for n in all_nodes(root) if n.get("text")]

def log(m): print(f"[demo] {m}", flush=True)

def login_phase():
    adb("shell", "svc", "power", "stayon", "true")
    adb("shell", "settings", "put", "system", "screen_off_timeout", "1800000")
    adb("shell", "locksettings", "set-disabled", "true")
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    adb("shell", "input", "keyevent", "82")
    adb("shell", "wm", "dismiss-keyguard")
    time.sleep(2)
    focus = adb("shell", "dumpsys", "window", "|", "grep", "-E", "mCurrentFocus|mFocusedApp")
    log(f"focus: {focus.strip()[:200]}")
    log(f"size: {adb('shell','wm','size').strip()} density: {adb('shell','wm','density').strip()}")
    adb("shell", "settings", "put", "secure", "enabled_accessibility_services",
        "com.seetouch.app/com.seetouch.app.device.SeeTouchAccessibilityService")
    adb("shell", "settings", "put", "secure", "accessibility_enabled", "1")
    adb("shell", "am", "start", "-W", "-n", "com.seetouch.app/.ui.MainActivity")
    time.sleep(8)
    logged_in = False
    for step in range(15):
        root = dump(); t = texts(root)
        log(f"step {step}: {t[:10]}")
        if find(root, "开始任务"):
            return True
        if find(root, "使用 Gradence 账号登录") and not logged_in:
            tap(find(root, "使用 Gradence 账号登录")[0]); time.sleep(8)
            root = dump()
            edits = find(root, "android.widget.EditText") and [n for n in all_nodes(root) if n.get("class") == "android.widget.EditText"]
            log(f"webview edits: {len(edits)} texts={texts(root)[:8]}")
            if len(edits) >= 2:
                tap(edits[0]); time.sleep(1); adb("shell", "input", "text", "seetouch_e2e3")
                tap(edits[1]); time.sleep(1); adb("shell", "input", "text", "StE2e%21Pass2026")
                adb("shell", "input", "keyevent", "4"); time.sleep(1)
                if find(root, "Sign In"):
                    tap(find(root, "Sign In")[0])
                else:
                    adb("shell", "input", "keyevent", "66")
                time.sleep(12); logged_in = True
            continue
        if find(root, "我已阅读"):
            tap(find(root, "我已阅读")[0]); time.sleep(1)
        # 任意可点击的按钮/文字按钮，按已知标签优先
        tapped = False
        for label in ("同意并继续", "下一步", "继续", "进入应用", "完成", "开始设置"):
            hits = find(root, label)
            if hits:
                tap(hits[0]); tapped = True; break
        if not tapped:
            clickable = [n for n in all_nodes(root) if n.get("clickable") == "true" and (n.get("text") or "")]
            if clickable:
                tap(clickable[-1]); tapped = True
        time.sleep(3)
        if not tapped and not find(root, "使用 Gradence 账号登录"):
            time.sleep(2)
    return bool(find(dump(), "开始任务"))

def task_phase(instruction: str):
    root = dump()
    if not find(root, "开始任务"):
        return False
    edits = [n for n in all_nodes(root) if n.get("class") == "android.widget.EditText"]
    if not edits:
        log("no input field"); return False
    tap(edits[-1]); time.sleep(1)
    adb("shell", "input", "text", instruction.replace(" ", "%s"))
    adb("shell", "input", "keyevent", "4"); time.sleep(2)
    if not find(dump(), "开始任务"):
        return False
    tap(find(dump(), "开始任务")[0])
    deadline = time.time() + 300
    seen = ""
    while time.time() < deadline:
        root = dump(); t = texts(root)
        if t != seen:
            log(f"running: {t[:8]}"); seen = t
        joined = " ".join(t)
        if "任务完成" in joined or "执行完成" in joined or "已完成" in joined:
            time.sleep(3); return True
        if "任务失败" in joined or "失败" in joined:
            return False
        time.sleep(5)
    return False

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["login", "task"], required=True)
    ap.add_argument("--instruction", default="Open Settings, open About phone, press Home, then open Calculator and compute 7 times 8.")
    a = ap.parse_args()
    ok = login_phase() if a.phase == "login" else task_phase(a.instruction)
    log(f"{a.phase} ok={ok}")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
