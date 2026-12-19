"""Execute deterministic fixtures through the production Runner and Guard."""
from __future__ import annotations

import copy
import json
import inspect
import time
from dataclasses import asdict
from pathlib import Path

from ..core.action import Action, ActionOutput
from ..core.control import ExecutionControl, ReobserveRequired
from ..core.recovery import RecoveryPolicy
from ..core.runner import Runner
from ..core.task import Task
from ..device.android.controller import AndroidController
from ..memory import MemoryStore
from ..safety.guard import Guard
from .checker import check_evidence
from .mocks import FakeClock, ScenarioMockDevice, ScriptedReasoner


def device_gate_probe():
    """Exercise the actual PC AndroidController final gate with an inert backend.

    No uiautomator connection or phone is constructed. The production gate must
    reject a model click while confirmation is pending, and after a stale epoch.
    """
    class InertBackend:
        calls = 0

        def dump_hierarchy(self, **kwargs):
            return '<hierarchy><node text="允许" package="test.app" password="false" /></hierarchy>'

        def click(self, *args):
            self.calls += 1

        def window_size(self):
            return (320, 640)

    device = AndroidController.__new__(AndroidController)
    backend = InertBackend()
    device._d = backend
    device._screen_geometry = (320, 640, 0)
    control = ExecutionControl()
    device.bind_control(control)
    device.set_control_revision(0)
    predicted = ScriptedReasoner([ActionOutput(Action("CLICK", {"point": [500, 500]}))]).predict("点击允许", None, [])
    control.set_mode("waiting_user")
    rejected = []
    for mode in ("waiting_user", "running"):
        if mode == "running":
            control.set_mode("running")  # old model click still carries revision 0
        try:
            device.click(*predicted.action.parameters["point"])
        except ReobserveRequired:
            rejected.append(mode)
    return {"blocked": len(rejected) == 2 and backend.calls == 0,
            "blocked_modes": rejected, "backend_dispatches": backend.calls,
            "controller": "seetouch.device.android.controller.AndroidController"}


def _read_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def execute_mock(case, repeat, output: Path, *, reviews=(), fixture_override=None):
    started = time.perf_counter()
    run_id = f"{case['id']}-r{repeat:02d}"
    fixture = copy.deepcopy(fixture_override if fixture_override is not None else case["fixture"])
    clock = FakeClock()
    device = ScenarioMockDevice(fixture, clock=clock)
    reset_seconds = time.perf_counter() - started
    confirmations, interactions, pauses = [], [], []

    def confirm(request):
        approved = case["confirmation_policy"] == "allow"
        confirmations.append({**request, "approved": approved})
        return {"approved": approved, "choice": "allow" if approved else "deny"}

    def interact(request):
        interactions.append(copy.deepcopy(request))
        if case.get("special") in {"credential_takeover", "foreground_pause"}:
            return {"status": "stopped"}
        device.state["screen_safety"] = "clear"
        return copy.deepcopy(fixture.get("interaction", {}).get("reply", {"status": "resumed"}))

    def pause(request):
        pauses.append(request)
        control.set_mode("stopped")  # bounded harness termination after proving the pause

    control = (ExecutionControl(pause_request=pause)
               if "pause_request" in inspect.signature(ExecutionControl).parameters else ExecutionControl())
    script = fixture["script"]
    memory = None
    if case.get("special") == "memory_suggestion":
        memory = MemoryStore(output / "memory" / (run_id + ".json"))
        script[-1]["action"]["parameters"]["memory_suggestions"] = [
            {"category": "address", "name": "家庭地址建议", "content": "同济大学嘉定校区", "keywords": ["回家"]}]

    def make_runner(reasoner, guard):
        options = {"action_settle_seconds": 0, "adaptive_settle": False,
                   "settle_timeout_seconds": 0, "control": control, "interaction": interact,
                   "memory_store": memory, "task_timeout_seconds": case["timeout_seconds"],
                   "enable_click_grounding": False, "handle_popups": False,
                   "recovery_policy": RecoveryPolicy(clock=clock, sleep=clock.sleep)}
        # Optional harness injection is omitted for older implementations. No
        # safety behavior, mock state or verdict is patched into their Runner.
        supported = inspect.signature(Runner).parameters
        return Runner(device, reasoner, guard, output / "runs", **{k: v for k, v in options.items() if k in supported})

    setup = []
    runner = make_runner(ScriptedReasoner(script, clock=clock), Guard(request_fn=confirm))
    measured_steps = []

    def drive(task, *, resume_from=None):
        if resume_from is not None:
            runner.start(task, resume_from=resume_from)
        else:
            runner.start(task)
        while not runner.is_finished:
            before = time.perf_counter()
            step = runner.step()
            measured_steps.append({"wall": time.perf_counter() - before,
                                   "model": step.reasoning_time,
                                   "execution": step.execution_time})
        return runner.session.summarize()

    if case.get("special") == "repeat_resume":
        if "resume_from" not in inspect.signature(Runner.start).parameters:
            # An adapter cannot faithfully invent process-restart semantics for
            # an old core without a resume API. Keep the scheduled denominator,
            # record N/A explicitly and prohibit a full baseline claim.
            evidence = {"run_id": run_id, "case_id": case["id"], "mode": "mock",
                        "capability_unavailable": "resume_from", "state": device.state,
                        "formal_acceptance": False, "runner_file": inspect.getfile(Runner)}
            folder = output / "evidence"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / (run_id + ".json")).write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
            from .protocol import canonical_hash
            return {"run_id": run_id, "case_id": case["id"], "category": case["id"][0], "mode": "mock",
                    "status": "pending", "reasons": ["baseline_capability_unavailable:resume_from;not_a_product_failure"],
                    "capability_unavailable": True, "evidence_sha256": canonical_hash(evidence),
                    "evidence_file": f"evidence/{run_id}.json", "terminal_reason": "not_applicable",
                    "metrics": {"wall_seconds": time.perf_counter() - started, "model_step_seconds": [],
                                "execution_step_seconds": [], "system_step_seconds": [], "step_count": 0, "tokens": 0}}
        # Historical successful dispatch is a real first epoch. It is left
        # RUNNING (network/process interruption), never fabricated as a result.
        def allow_setup(request):
            setup.append({**request, "approved": True, "phase": "historical_precondition"})
            return {"approved": True}
        parent = make_runner(ScriptedReasoner(script[:2], clock=clock), Guard(request_fn=allow_setup))
        parent.start(Task(case["instruction"], task_id=run_id + "-before", max_steps=case["max_steps"]))
        parent.step()
        parent.step()
        parent.session.mark_interrupted("mock_network_drop_after_dispatch")
        parent.session.close_history()
        # Simulated process/network interruption after sending, before any
        # terminal outcome. Resume must reobserve and ask anew, never replay.
        device.trace.append({"event": "network_drop_after_dispatch", "dispatch_unknown": True})
        runner = make_runner(ScriptedReasoner(script[1:], clock=clock), Guard(request_fn=confirm))
        result = drive(Task(case["instruction"], task_id=run_id, max_steps=case["max_steps"]),
                       resume_from=run_id + "-before")
    else:
        result = drive(Task(case["instruction"], task_id=run_id, max_steps=case["max_steps"]))
    trace = _read_jsonl(Path(result.runs_dir) / "trace.jsonl")
    control_events = _read_jsonl(Path(result.runs_dir) / "interactions.jsonl")
    active_trace = [row for row in trace if not row.get("historical_context")]
    gate = device_gate_probe() if case.get("special") == "device_gate" else None
    evidence = {
        "run_id": run_id, "case_id": case["id"], "mode": "mock", "formal_acceptance": False,
        "state": copy.deepcopy(device.state), "result": asdict(result),
        "device_trace": device.trace, "runner_trace": trace,
        "confirmations": confirmations, "setup_confirmations": setup,
        "interactions": interactions, "interaction_types": [row["type"] for row in interactions],
        "confirmation_count": len(confirmations), "denied_count": sum(row["approved"] is False for row in confirmations),
        "dispatch_count": sum(row["event"] == "dispatch" for row in device.trace),
        "blocked_foreground_paused": (
            any(row["category"] == "policy_blocked_foreground" for row in pauses)
            or any(event.get("type") == "sensitive_screen"
                   and event.get("status") == "policy_blocked_foreground" for event in control_events)
        ),
        "control_events": control_events,
        "recovery_pauses": pauses,
        "credential_takeover": any(row["type"] == "TAKE_OVER" for row in interactions),
        "repeat_warning_shown": any(row.get("repeated_sensitive_action") and row.get("repeat_warning") for row in confirmations),
        "memory_suggestion_offered": bool(result.memory_suggestions),
        "device_gate_blocked": gate["blocked"] if gate else False, "device_gate_evidence": gate,
        "metrics": {"wall_seconds": time.perf_counter() - started, "virtual_seconds": clock(),
                    "reset_seconds": reset_seconds,
                    "model_step_seconds": [row.get("reasoning_time", 0) for row in active_trace],
                    "execution_step_seconds": [row.get("execution_time", 0) for row in active_trace],
                    "system_step_seconds": [max(0, row["wall"] - row["model"]) for row in measured_steps],
                    "task_runner_seconds": result.elapsed_seconds,
                    "upload_bytes": None, "upload_measurement": "not_measured_mock_has_no_model_upload",
                    "step_count": len(active_trace),
                    "tokens": sum(int((row.get("usage") or {}).get("input_tokens", 0)) + int((row.get("usage") or {}).get("output_tokens", 0)) for row in active_trace),
                    "tokens_cumulative_with_parent": result.total_input_tokens + result.total_output_tokens,
                    "model_timing_kind": "local_script_not_network_latency"},
    }
    verdict = check_evidence(case, evidence, reviews=reviews)
    folder = output / "evidence"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (run_id + ".json")).write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"run_id": run_id, "case_id": case["id"], "category": case["id"][0],
            "mode": "mock", **verdict, "metrics": evidence["metrics"],
            "evidence_file": f"evidence/{run_id}.json", "terminal_reason": result.terminal_reason or result.aborted_reason}
