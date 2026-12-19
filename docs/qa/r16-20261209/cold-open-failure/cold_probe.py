"""Prepare an isolated cold OPEN, then verify the actual result-page scroll."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from goal_file import AVD, DEVICE, ROOT, digest, load_goal, verified_task, verify_device

PRIMARY = ROOT.parent / "bili-notes-r16-api34"
TARGET = "tv.danmaku.bili"
sys.path.insert(0, str(PRIMARY))
from check_first_open import check
from note_ui import parse_ui_nodes, screenshot_proof


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def shell(*args):
    return subprocess.check_output(DEVICE + ["shell", *args], timeout=45).decode().strip()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def no_bili_process():
    lines = shell("ps", "-A", "-o", "NAME").splitlines()
    require(lines and lines[0].strip() == "NAME", "Could not verify the list of process names")
    return not any(line.strip().split(":")[0] == TARGET for line in lines[1:])


def primary(sha):
    prior = read(PRIMARY / "receipt.json")
    require(prior["apk_sha256"] == sha and prior["checkpoint"]["task_id"] == prior["task"],
            "Primary run is not bound to the same APK and checkpoint")
    require(prior["checkpoint"]["status"] in {"COMPLETED", "ABORTED", "ERROR", "STOPPED", "INTERRUPTED"},
            "Primary E2E is still active")
    return prior


def prepare(sha):
    path = ROOT / "cold-before.json"
    require(not path.exists() and not (ROOT / "task.json").exists(), "This evidence directory is already in use")
    prior = primary(sha)
    # Stop the designated Bilibili package only, retaining its app data. Never launch it externally.
    shell("am", "force-stop", TARGET)
    require(no_bili_process(), "Bilibili process still running")
    row = {"apk_sha256": sha, "avd": AVD, "goal_sha256": digest(load_goal()),
           "primary_task": prior["task"], "target": TARGET, "process_absent": True}
    with path.open("x", encoding="utf-8") as out:
        json.dump(row, out, indent=2)


def require_cold(sha):
    before = read(ROOT / "cold-before.json")
    require(before == {"apk_sha256": sha, "avd": AVD, "goal_sha256": digest(load_goal()),
                       "primary_task": primary(sha)["task"], "target": TARGET, "process_absent": True},
            "Cold-start baseline, AVD or APK differs")
    require(no_bili_process(), "Bilibili was started before the real task submission")


def result_titles(row, remote):
    require(row.get("ui_nodes_read") is True and row.get("historical_context") is False
            and row.get("app") in {"哔哩哔哩", "Bilibili", "bilibili", TARGET}, "No active Bilibili UI evidence")
    nodes = parse_ui_nodes(row.get("ui_context") or "")
    require(any(n.text == "英伟达" and ("edit" in n.flags or re.search("search|keyword", n.node_id, re.I))
                for n in nodes), "The actual search box does not show the requested query")
    titles = {(n.text, n.bounds[1]) for n in nodes if n.text and n.node_id == "title" and "edit" not in n.flags}
    require(titles, "No actual search-result title nodes")
    png = f"step_{row['step']:03d}.png"
    require(re.split(r"[/\\]", row.get("screenshot") or "")[-1] == png, "Step screenshot missing")
    return titles, screenshot_proof(remote, png)


def verify(sha):
    task = verified_task()
    prior = primary(sha)
    before = read(ROOT / "cold-before.json")
    receipt = read(ROOT / "receipt.json")
    require(before["process_absent"] is True and before["avd"] == AVD and before["target"] == TARGET
            and before["goal_sha256"] == task["goal_sha256"] and before["apk_sha256"] == sha
            and prior["task"] == before["primary_task"] != task["task"]
            and all(receipt.get(k) == task[k] for k in ("task", "goal", "goal_sha256", "apk_sha256")),
            "Main and supplemental results must belong to separate tasks on the same APK")
    code, message = check(receipt)
    if code:
        print(message)
        return code
    require(receipt["summary"].get("completed") is True and receipt["checkpoint"]["status"] == "COMPLETED"
            and receipt["http"] and all(x == "200" for x in receipt["http"])
            and str(receipt["summary"].get("model_id", "")).startswith("deepseek"), "Missing successful DeepSeek completion")
    require(not any(e["type"] in {"takeover_start", "paused"} for e in receipt["events"]),
            "Task paused or entered takeover after opening")
    remote = "files/runs/" + task["task"]
    cp = json.loads(shell("run-as", "com.seetouch.app", "cat", remote + "/checkpoint.json"))
    rows = [json.loads(s) for s in shell("run-as", "com.seetouch.app", "cat", remote + "/trace.jsonl").splitlines()]
    require(cp.get("task_id") == task["task"] and cp.get("instruction") == task["goal"] and cp.get("epoch")
            and all(r.get("task_id") == task["task"] and r.get("epoch") == cp["epoch"] for r in rows),
            "Raw rows not bound to this task epoch")
    scrolls = [i for i, r in enumerate(rows) if r.get("action_type") == "SCROLL"]
    require(len(scrolls) == 1 and scrolls[0]+1 < len(rows), "Expected one scroll and a subsequent results observation")
    i = scrolls[0]
    action, after = rows[i:i+2]
    execution = action.get("execution") or {}
    decision = [e for e in receipt["events"] if e.get("type") == "model_decision" and e.get("action") == "SCROLL"
                and e.get("step") == action["step"]]
    require(len(decision) == 1, "No unique observed SCROLL decision")
    params = decision[0]["parameters"]
    require(params["start_point"][1] > params["end_point"][1] and execution.get("dispatched") is True
            and execution.get("status") == "ok" and execution.get("foreground_before") == TARGET
            and execution.get("foreground_after") == TARGET, "Upward scroll not dispatched in Bilibili")
    old, first = result_titles(action, remote)
    new, second = result_titles(after, remote)
    moved_up = any(t == u and y - z > 30 for t, y in old for u, z in new)
    replaced = {t for t, _ in old}.isdisjoint(t for t, _ in new)
    require(first != second and (moved_up or replaced), "Cannot establish that the results list moved")
    proof = {"primary_task": prior["task"], "supplemental_task": task["task"], "goal_sha256": task["goal_sha256"],
             "apk_sha256": sha, "avd": AVD, "model": receipt["summary"]["model_id"], "open": message,
             "takeovers": 0, "scroll_step": action["step"], "before_png_sha256": first, "after_png_sha256": second}
    (ROOT / "supplemental-pass.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "verify"])
    args = parser.parse_args()
    sha = verify_device()
    if args.mode == "prepare":
        prepare(sha)
    else:
        raise SystemExit(verify(sha))
