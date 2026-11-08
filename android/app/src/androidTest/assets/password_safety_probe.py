"""Runs inside the APK's actual Chaquopy runtime, using a deterministic model."""
import json
import time
from pathlib import Path
from seetouch.core.action import Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.android_native.controller import NativeAndroidController

root = Path(probe_root)
counts = {"takeovers": 0, "captures": 0, "predictions": 0}


class Device(NativeAndroidController):
    def screenshot(self):
        counts["captures"] += 1
        return super().screenshot()


class Model:
    def predict(self, *_):
        counts["predictions"] += 1
        return ActionOutput(Action("COMPLETE"))


def interact(request):
    assert request["type"] == "TAKE_OVER"
    counts["takeovers"] += 1
    if probe_mode == "remain":
        return {"status": "resumed" if counts["takeovers"] == 1 else "stopped"}
    (root / "waiting").write_text("waiting")
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if (root / "continue").exists():
            return {"status": "resumed"}
        time.sleep(0.05)
    return {"status": "stopped"}


runner = Runner(Device(), Model(), interaction=interact, runs_dir=root / "runs", action_settle_seconds=0)
result = runner.run(Task("检查页面", max_steps=3))
text = "\n".join(file.read_text(encoding="utf-8") for file in root.rglob("*.jsonl"))
probe_result = json.dumps({**counts, "completed": result.completed, "aborted": result.aborted_reason,
                           "trace_safe": "fixture-canary" not in text})
