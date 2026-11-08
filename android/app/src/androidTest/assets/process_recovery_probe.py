"""Two host-coordinated Android processes; synthetic history, real native fresh captures."""
import builtins
import hashlib
import json
import uuid
from pathlib import Path

from PIL import Image
from seetouch.core.action import Action, ActionOutput
from seetouch.core.session import Session
from seetouch.core.task import Task
from seetouch.history import HistoryStore

runs = Path(process_files_dir) / "runs"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


if process_probe_phase == "seed":
    source = "task_process_seed_" + uuid.uuid4().hex[:12]
    session = Session(Task("核对合成页面后继续任务", task_id=source, max_steps=5), runs)
    screenshot = session.save_screenshot(1, Image.new("RGB", (100, 200), "blue"))
    session.record_step(1, ActionOutput(Action("CLICK", {"point": [100, 200]}),
                                       screen_summary="进程终止前的合成页面", action_summary="已完成的历史步骤"),
                        True, screenshot_path=screenshot,
                        execution_result={"dispatched": True, "status": "dispatched"})
    session.record_interaction({"type": "user_answer", "question": "选择城市？", "answer": "上海"})
    session.record_interaction({"type": "confirmation", "approved": True,
                                "description": "OLD_PROCESS_APPROVAL_MUST_NOT_AUTHORIZE"})
    session.dispatch_started(Action("CLICK", {"point": [900, 900]}), "fixture-dispatched-unknown")
    session.checkpoint("RUNNING", "host_process_death_fixture")
    # Deliberately do not close or mark interrupted. The host kills this process.
    builtins._seetouch_process_seed_session = session
    active = HistoryStore(runs).get_detail(source)["task"]["active"]
    assert active is True
    process_probe_result = json.dumps({"source_task_id": source, "source_epoch": session.epoch,
                                       "source_trace_sha256": digest(session.trace_path),
                                       "source_image_sha256": digest(screenshot), "source_image": str(screenshot),
                                       "seed_active": active, "checkpoint_status": "RUNNING"})
elif process_probe_phase == "verify":
    from seetouch.core.runner import Runner
    from seetouch.core.recovery import load_resume_checkpoint
    from seetouch.device.android_native.controller import NativeAndroidController
    from seetouch.safety.guard import Guard
    from seetouchapp import recovery_entry

    assert not hasattr(builtins, "_seetouch_process_seed_session"), "Python runtime did not cross a process boundary"
    metadata = json.loads(process_seed_json)
    source = metadata["source_task_id"]
    candidates = json.loads(recovery_entry.handle(process_files_dir, "{}"))["tasks"]
    assert any(item["task_id"] == source for item in candidates)
    detail = HistoryStore(runs).get_detail(source)
    assert detail["task"]["status"] == "INTERRUPTED"
    assert not detail["task"]["active"]
    assert len(detail["steps"]) == 1
    assert digest(runs / source / "trace.jsonl") == metadata["source_trace_sha256"]
    assert digest(metadata["source_image"]) == metadata["source_image_sha256"]
    checkpoint = load_resume_checkpoint(runs, source)
    assert checkpoint.inflight["dispatched"] == "unknown"

    counts = {"captures": 0, "actions": 0, "predictions": 0, "new_confirmations": 0}
    prompts = []

    class Device(NativeAndroidController):
        def screenshot(self):
            counts["captures"] += 1
            return super().screenshot()

        def click(self, x, y):
            counts["actions"] += 1
            raise AssertionError("A historical or unapproved action reached native dispatch")

    class Model:
        def __init__(self, sensitive):
            self.sensitive = sensitive

        def predict(self, instruction, screenshot, history):
            counts["predictions"] += 1
            prompts.append(instruction)
            assert screenshot.width > 0 and screenshot.height > 0
            assert history and history[0].action.type == "CLICK"
            assert "historical_context_only" in history[0].notes
            assert "原任务中断原因" in instruction and "host_process_death_fixture" in instruction
            assert "结果不确定" in instruction and "旧批准均已失效" in instruction
            assert "上海" in instruction
            assert "OLD_PROCESS_APPROVAL_MUST_NOT_AUTHORIZE" not in instruction
            return ActionOutput(Action("CLICK", {"point": [900, 900]}), action_summary="发送消息") if self.sensitive else ActionOutput(Action("COMPLETE"))

    def deny_fresh_confirmation(request):
        counts["new_confirmations"] += 1
        return {"approved": False, "choice": "denied"}

    children = []
    for sensitive in (False, True):
        child = "task_process_child_" + uuid.uuid4().hex[:12]
        guard = Guard(request_fn=deny_fresh_confirmation)
        guard.last_decision = {"approved": True, "old_process_canary": True}
        runner = Runner(Device(), Model(sensitive), guard=guard, runs_dir=runs,
                        action_settle_seconds=0, validate_effects=False, track_apps=False)
        runner.start(Task("核对合成页面后继续任务", task_id=child, max_steps=5), resume_from=source)
        assert runner.guard.last_decision == {}
        try:
            while not runner.is_finished:
                runner.step()
            result = runner.session.summarize()
            assert result.parent_task_id == source and result.epoch != metadata["source_epoch"]
            assert result.completed is (not sensitive)
            if sensitive:
                assert result.aborted_reason == "user_denied"
            events = HistoryStore(runs).get_detail(child)["events"]
            assert not any(event.get("description") == "OLD_PROCESS_APPROVAL_MUST_NOT_AUTHORIZE" for event in events)
            assert not any(event.get("type") == "confirmation" and event.get("approved") is True for event in events)
            children.append({"task_id": child, "epoch": result.epoch, "parent_task_id": result.parent_task_id,
                             "completed": result.completed})
        finally:
            runner.session.close_history()
    assert counts == {"captures": 2, "actions": 0, "predictions": 2, "new_confirmations": 1}
    assert HistoryStore(runs).get_detail(source)["task"]["status"] == "INTERRUPTED"
    process_probe_result = json.dumps({"listed_by_recovery_entry": True, "source_interrupted": True,
                                       "history_and_screenshot_preserved": True, "unknown_inflight_retained": True,
                                       "fresh_observation": True, "old_approval_invalidated": True,
                                       "counts": counts, "children": children})
else:
    raise ValueError("process fixture requires seed or verify phase")
