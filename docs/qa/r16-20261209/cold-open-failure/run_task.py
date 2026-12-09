"""Operate the verified SeeTouch build and collect this isolated task's evidence."""
import io
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
from goal_file import DEVICE, digest, load_goal, verified_task, verify_device

sys.stdout.reconfigure(encoding="utf-8")
root = Path(__file__).resolve().parent
device = DEVICE
goal = load_goal()

def run(*args):
    return subprocess.check_output(device + list(args), timeout=40).decode("utf-8", "replace").strip()

def shell(*cmd):
    return run("shell", *cmd)

def record(name, obj):
    target = root / name
    pending = target.with_suffix(f'.{os.getpid()}.pending')
    pending.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(pending, target)

def shot(name="screen"):
    assert re.fullmatch(r"[a-z0-9_-]+", name)
    png = subprocess.check_output(device + ["exec-out", "screencap", "-p"], timeout=15)
    img = Image.open(io.BytesIO(png))
    img.thumbnail((405,720))
    img.save(root / (name + ".png"))

sha = verify_device()
mode, *args = sys.argv[1:]
if mode == "screen":
    shot(*args)
    sys.exit()
if mode == "tap":
    x, y = map(int,args[:2])
    assert 0 <= x < 405 and 0 <= y < 720 and len(args)==3
    with (root/"operator.jsonl").open("a",encoding="utf-8") as f:
        f.write(json.dumps(dict(time=shell("date -u +%FT%TZ"),button=args[2],point=[x,y]))+"\n")
    shell("input", "tap", str(round(x*1080/405)), str(round(y*1920/720)))
    sys.exit()
pkg = "com.seetouch.app"
meta = root/"task.json"
if mode == "submit":
    from cold_probe import require_cold
    require_cold(sha)
    draft = json.loads((root/"input/verified-draft.json").read_text(encoding="utf-8"))
    if (meta.exists() or draft['text'] != goal or draft.get('goal_sha256') != digest(goal)
            or draft.get('apk_sha256') != sha):
        raise RuntimeError('Cannot submit: task already exists or draft receipt differs from goal.txt')
    tmp = "/data/local/tmp/seetouch_submit_bili_r16_cold_open.xml"
    try:
        shell("uiautomator", "dump", tmp)
        tree = ET.fromstring(shell("cat", tmp))
    finally:
        shell("rm", "-f", tmp)
    nodes = [n for n in tree.iter("node") if n.get("package")==pkg]
    assert any(n.get("class")=="android.widget.EditText" and n.get("text")==goal for n in nodes)
    buttons = [n for n in nodes if n.get("content-desc")=="发送任务" and n.get("enabled")=="true"]
    assert len(buttons)==1
    x1,y1,x2,y2 = map(int,re.findall(r"\d+",buttons[0].get("bounds","")))
    def tasks():
        return set(re.findall(r"\btask_[0-9]+_[a-f0-9]+\b",shell("run-as com.seetouch.app sh -c 'ls files/runs 2>/dev/null || true'")))
    old=tasks()
    since=shell("date '+%m-%d %H:%M:%S.000'")
    require_cold(sha)
    shell("input", "tap", str((x1+x2)//2), str((y1+y2)//2))
    for _ in range(35):
        new=tasks()-old
        if new: break
        time.sleep(.5)
    assert len(new)==1,"Could not identify new task"
    task=new.pop()
    record("task.json",dict(task=task,goal=goal,goal_sha256=digest(goal),apk_sha256=sha,since=since))
    for _ in range(20):
        raw=shell(f"run-as com.seetouch.app sh -c 'cat files/runs/{task}/checkpoint.json 2>/dev/null || true'")
        if raw:break
        time.sleep(.4)
    cp = json.loads(raw)
    if cp.get('task_id') != task or cp.get('instruction') != goal or not cp.get('status'):
        raise RuntimeError('New task checkpoint cannot verify the instruction and status')
    print(task, cp['status'], 'goal_sha256', digest(cp['instruction']))
    sys.exit()
assert mode=="status"
info=verified_task()
task=info["task"]
assert re.fullmatch(r"task_[0-9]+_[a-f0-9]+", task)
def fetch(name):
    raw=shell(f"run-as com.seetouch.app sh -c 'cat files/runs/{task}/{name} 2>/dev/null || true'")
    if name.endswith(".jsonl"):
        return [json.loads(line) for line in raw.splitlines() if line.strip().endswith("}")]
    return json.loads(raw) if raw else {}

def short(obj, keys):
    return {k:obj[k] for k in keys.split() if k in obj}

steps=[short(x,"step app screen_summary action_summary action_type execution_success execution notes") for x in fetch("trace.jsonl")]
events=[short(x,"type step action parameters category source_app target_package status reason error_code executed approved choice window_bound component_bound same_window same_component ui_changed") for x in fetch("interactions.jsonl") if x.get("type")!="screen_safety_check"]
cp=short(fetch("checkpoint.json"),"task_id status reason current_step instruction")
summary=short(fetch("summary.json"),"task_id instruction status completed total_steps history_status history_error terminal_reason aborted_reason answer model_id")
if (info.get('apk_sha256') != sha or cp.get('task_id') != task or cp.get('instruction') != goal or not cp.get('status') or
        (summary and (summary.get('task_id') != task or summary.get('instruction') != goal))):
    raise RuntimeError('Installed APK, task identity, instruction or checkpoint status differs from the run receipt')
logs=run("logcat","-d","-T",info["since"],"-s","python.stderr:W")
http=re.findall(r'HTTP Request: POST https://api\.deepseek\.com/chat/completions "HTTP/[^ ]+ (\d+) ',logs)
foreground=next((line.strip() for line in shell('dumpsys', 'activity', 'activities').splitlines()
                 if 'topResumedActivity=' in line), '')
record("receipt.json",dict(**info,steps=steps,events=events,checkpoint=cp,summary=summary,http=http,foreground=foreground))
print(json.dumps(dict(steps=len(steps),last=steps[-1:] and short(steps[-1],"step app screen_summary action_summary action_type execution_success"),
                      events=events[-3:],checkpoint=cp,summary=summary,http=len(http),foreground=foreground),ensure_ascii=False))
