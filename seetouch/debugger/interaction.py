"""One-shot, owner-bound human replies. Reuses ExecutionControl for suspension."""
from __future__ import annotations

import threading
import time
import uuid

from ..core.control import ExecutionControl


class HumanInteraction:
    def __init__(self, control: ExecutionControl, emit, owner: str, *,
                 confirmation_timeout: float = 60, question_timeout: float = 300):
        self.control, self.emit, self.owner = control, emit, owner
        self.confirmation_timeout = confirmation_timeout
        self.question_timeout = question_timeout
        self._condition = threading.Condition()
        self.pending: dict | None = None
        self._reply: dict | None = None
        self._deadline = 0.0

    def request(self, data: dict) -> dict:
        kind = data.get("type", "CONFIRM")
        if kind not in {"CONFIRM", "ASK_USER", "TAKE_OVER"}:
            raise ValueError("Unsupported human interaction")
        with self._condition:
            if self.control.snapshot()[0] == "stopped":
                return {"status": "stopped", "approved": False}
            if self.pending is not None:
                raise RuntimeError("A human interaction is already pending")
            timeout = self.confirmation_timeout if kind == "CONFIRM" else self.question_timeout
            deadline = time.monotonic() + timeout
            self._deadline = deadline
            self.pending = {**data, "type": kind, "id": uuid.uuid4().hex,
                            "timeout_seconds": timeout}
            self._reply = None
            if kind in {"ASK_USER", "TAKE_OVER"}:
                self.control.set_mode("waiting_user" if kind == "ASK_USER" else "takeover")
            self.emit(dict(self.pending))
            question_timed_out = False
            try:
                while self._reply is None:
                    remaining = deadline - time.monotonic()
                    if kind == "CONFIRM" and remaining <= 0:
                        self._reply = {"approved": False, "choice": "timeout"}
                        break
                    if kind == "ASK_USER" and remaining <= 0 and not question_timed_out:
                        self.pending["resume_on_answer"] = self.control.snapshot()[0] == "waiting_user"
                        if self.pending["resume_on_answer"]:
                            self.control.set_mode("paused")
                        question_timed_out = True
                        self.pending["timed_out"] = True
                        self.emit({**self.pending, "timed_out": True})
                    self._condition.wait(max(0.01, min(0.25, remaining)) if remaining > 0 else 0.25)
                return self._reply
            finally:
                self.pending = None
                self.emit({"closed": True})

    def respond(self, owner: str, data: dict) -> bool:
        with self._condition:
            pending = self.pending
            if owner != self.owner or not pending or data.get("id") != pending["id"] or self._reply is not None:
                return False
            mode = self.control.snapshot()[0]
            if mode == "stopped":
                return False
            kind = pending["type"]
            if kind == "CONFIRM":
                # No truthy strings/integers, implicit approval or model replies.
                if mode != "running" or time.monotonic() >= self._deadline or type(data.get("approved")) is not bool:
                    return False
                approved = data["approved"]
                self._reply = {"approved": approved, "choice": "allow" if approved else "deny",
                               "request_id": pending["id"]}
            elif kind == "ASK_USER":
                if data.get("cancel") is True:
                    self.control.set_mode("stopped")
                    self._reply = {"status": "stopped"}
                else:
                    answer = data.get("answer")
                    if not isinstance(answer, str) or not answer.strip() or len(answer) > 8192:
                        return False
                    self._reply = {"status": "answered", "answer": answer.strip()}
                    if mode == "waiting_user" or pending.get("resume_on_answer"):
                        self.control.set_mode("running")
                    elif mode == "paused":
                        # Explicit pause remains in force when the answer arrives.
                        pass
            elif kind == "TAKE_OVER" and data.get("resume") is True:
                self.control.set_mode("running")
                self._reply = {"status": "resumed"}
            else:
                return False
            self._condition.notify_all()
            return True

    def cancel(self, *, stopped: bool = True) -> None:
        with self._condition:
            if stopped:
                self.control.set_mode("stopped")
            elif self.pending and self.pending["type"] == "ASK_USER":
                self.pending["resume_on_answer"] = False
            if self.pending and (stopped or self.pending["type"] == "CONFIRM"):
                self._reply = {"approved": False, "choice": "stopped" if stopped else "interrupted",
                               "status": "stopped" if stopped else "interrupted"}
                self._condition.notify_all()
