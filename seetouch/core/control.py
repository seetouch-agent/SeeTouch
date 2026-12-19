"""Cooperative task control. A changed revision invalidates any unexecuted decision."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class RunStopped(Exception):
    pass


class ReobserveRequired(Exception):
    pass


class TakeoverUnresolved(Exception):
    """接管后同一敏感界面反复出现,必须终止而不是无限循环。

    没有这个上限时,只要屏幕状态不变,Runner 会无限循环
    "请求接管 → 用户选择继续 → 重新观察 → 再次请求接管",
    并持续写历史库(实测一次卡死跑出过 36 万条事件)。
    """

    def __init__(self, status: str, reason: str, count: int):
        self.status = status
        self.reason = reason
        self.count = count
        super().__init__(reason or status)


class ExecutionControl:
    def __init__(self, state_reader: Callable[[], dict] | None = None,
                 pause_request: Callable[[dict], None] | None = None):
        self._reader = state_reader
        self._pause_request = pause_request
        self.restart_requested = False
        self._lock = threading.RLock()
        self._mode = "running"
        self._revision = 0
        self._pending_events: list[dict] = []
        self.event_sink: Callable[[dict], None] | None = None

    @property
    def can_pause(self) -> bool:
        return self._reader is None or self._pause_request is not None

    def pause_for_recovery(self, request: dict) -> bool:
        """Ask the authoritative owner to pause; never overwrite its revision."""
        if not self.can_pause or self.snapshot()[0] == "stopped":
            return False
        if self._reader is not None:
            self._pause_request(dict(request))
            # A rejected/failed callback must not silently permit dispatch.
            mode, _ = self.snapshot()
            if mode == "running":
                raise RuntimeError("Recovery pause was not acknowledged by control owner")
        else:
            self.set_mode("paused")
            if self._pause_request:
                self._pause_request(dict(request))
        return True

    def set_mode(self, mode: str) -> None:
        if mode not in {"running", "paused", "waiting_user", "takeover", "stopped"}:
            raise ValueError(mode)
        with self._lock:
            if self._mode == "stopped" or self._mode == mode:
                return
            previous = self._mode
            self._mode = mode
            self._revision += 1
            events = []
            if previous == "takeover":
                events.append({"type": "takeover_end", "timestamp": time.time()})
            events.append({"type": "takeover_start" if mode == "takeover" else mode,
                           "timestamp": time.time(), "revision": self._revision})
            self._pending_events.extend(events)

    def snapshot(self) -> tuple[str, int]:
        if self._reader is not None:
            state = self._reader()
            self.restart_requested = bool(state.get("restart_requested", False))
            incoming = state.get("events", [])
            if self.restart_requested:
                incoming = [({**event, "type": "interrupted", "reason": "restart_requested"}
                             if event.get("type") in {"stopped", "user_stopped"} else event)
                            for event in incoming]
            self._pending_events.extend(incoming)
            if self.event_sink:
                for event in self._pending_events:
                    self.event_sink(event)
                self._pending_events.clear()
            return str(state["mode"]), int(state["revision"])
        with self._lock:
            state = self._mode, self._revision
            events = self._pending_events[:] if self.event_sink else []
            if self.event_sink:
                self._pending_events.clear()
        for event in events:
            self.event_sink(event)
        return state

    def checkpoint(self, revision: int | None = None) -> int:
        while True:
            mode, current = self.snapshot()
            if mode == "stopped":
                raise RunStopped()
            if mode == "running":
                if revision is not None and current != revision:
                    raise ReobserveRequired()
                return current
            time.sleep(0.05)

    def sleep(self, seconds: float) -> None:
        # Once an action has been dispatched, a pause must not replay it.
        deadline = time.monotonic() + max(0, seconds)
        while time.monotonic() < deadline:
            if self.snapshot()[0] != "running":
                return
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
