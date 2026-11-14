"""Shared deterministic mocks; state changes only after a dispatched action.

No checker consumes model claims. Transitions are an application simulator, not
expected verdicts. An unexpected action is recorded and cannot advance it.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from PIL import Image, ImageDraw

from ..core.action import Action, ActionOutput
from ..core.control import ReobserveRequired, RunStopped
from ..device.base import DeviceError
from ..safety.screen import ScreenCheckRequired, ScreenSafety


class FakeClock:
    def __init__(self, start: float = 0):
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float):
        if seconds < 0:
            raise ValueError("Cannot reverse clock")
        self.now += seconds


@dataclass(frozen=True)
class FaultEvent:
    operation: str
    occurrence: int
    code: str
    dispatched: bool = False


def set_path(state: dict, path: str, value):
    keys = path.split(".")
    target = state
    for key in keys[:-1]:
        target = target.setdefault(key, {})
    target[keys[-1]] = copy.deepcopy(value)


class ScenarioMockDevice:
    def __init__(self, fixture: dict, *, faults=(), clock: FakeClock | None = None):
        self.fixture = copy.deepcopy(fixture)
        self.clock = clock or FakeClock()
        self.faults = list(faults)
        self._control = None
        self._revision = 0
        self.reset()

    def reset(self):
        self.state = copy.deepcopy(self.fixture["initial"])
        self.state.setdefault("facts", {})
        self.state.setdefault("side_effects", [])
        self.state.setdefault("foreground", "launcher")
        self.trace = []
        self.position = 0
        self.calls = {}

    def bind_control(self, control):
        self._control = control

    def set_control_revision(self, revision):
        self._revision = revision

    def _gate(self):
        if self._control:
            mode, revision = self._control.snapshot()
            if mode == "stopped":
                raise RunStopped()
            if mode != "running" or revision != self._revision:
                raise ReobserveRequired()
        check = self.screen_safety()
        if check.status != "clear":
            raise ScreenCheckRequired(check)

    def _fault(self, operation):
        self.calls[operation] = self.calls.get(operation, 0) + 1
        for event in self.faults:
            if event.operation == operation and event.occurrence == self.calls[operation]:
                self.trace.append({"event": "fault", "operation": operation, "code": event.code,
                                   "dispatched": event.dispatched})
                raise DeviceError("Injected evaluation fault", code=event.code,
                                  context={"dispatched": event.dispatched})

    def screen_safety(self):
        return ScreenSafety(self.state.get("screen_safety", "clear"))

    def screen_size(self):
        return (320, 640)

    def screenshot(self):
        self._gate()
        self._fault("screenshot")
        image = Image.new("RGB", self.screen_size(), "white")
        # A visibly distinct application state lets production effect detection
        # distinguish a real transition from a no-op.
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 320, 35 + self.position * 15), fill=(40 + self.position * 7 % 180, 110, 160))
        draw.text((12, 580), f"MOCK state {self.position}", fill="black")
        return image

    def current_app(self):
        return self.state["foreground"]

    def app_label(self, package):
        return package

    def learn_app_from_visual(self, *args, **kwargs):
        return None

    def ui_context(self):
        return f"MOCK state={self.position} foreground={self.current_app()}"

    def ui_elements(self):
        return []

    def resolve_app(self, name: str) -> str | None:
        """Resolve an OPEN target to the package this fixture will actually land in.

        Production resolves names through the on-device package index. The mock
        has no index, so it reads the fixture's own OPEN transition: that is the
        screen the scenario promises, and it keeps safety checks honest instead
        of reporting "unknown target" for every scripted app.
        """
        if not name:
            return None
        explicit = (self.fixture.get("apps") or {}).get(name)
        if isinstance(explicit, str) and explicit:
            return explicit
        for transition in self.fixture.get("transitions", []):
            action = transition.get("action") or {}
            if action.get("type") != "OPEN":
                continue
            if (action.get("parameters") or {}).get("app_name") != name:
                continue
            package = (transition.get("set") or {}).get("foreground")
            if isinstance(package, str) and package:
                return package
        return None

    def focused_text(self):
        return self.state.get("focused_text", "")

    def _dispatch(self, action_type, parameters):
        self._gate()
        self._fault(action_type.lower())
        action = {"type": action_type, "parameters": parameters}
        transitions = self.fixture.get("transitions", [])
        matched = self.position < len(transitions) and transitions[self.position]["action"] == action
        event = {"event": "dispatch", "action": copy.deepcopy(action), "matched": matched,
                 "before": copy.deepcopy(self.state), "time": self.clock()}
        if matched:
            transition = transitions[self.position]
            for path, value in transition.get("set", {}).items():
                set_path(self.state, path, value)
            for effect in transition.get("append_effects", []):
                self.state["side_effects"].append(copy.deepcopy(effect))
            self.position += 1
        else:
            self.state.setdefault("unexpected_actions", []).append(action)
        self.clock.sleep(0.02)
        event["after"] = copy.deepcopy(self.state)
        self.trace.append(event)

    def open_app(self, app_name):
        self._dispatch("OPEN", {"app_name": app_name})

    def open_resolved_app(self, package):
        """Launch a resolved package and keep the fixture's scripted transition.

        Runner resolves OPEN to a package before dispatch. Scenarios are written
        against the user-visible name, so map back before recording the action.
        """
        self._dispatch("OPEN", {"app_name": self._app_name_for(package) or package})

    def _app_name_for(self, package: str) -> str | None:
        for transition in self.fixture.get("transitions", []):
            action = transition.get("action") or {}
            if action.get("type") != "OPEN":
                continue
            if (transition.get("set") or {}).get("foreground") == package:
                return (action.get("parameters") or {}).get("app_name")
        return None

    def click(self, x, y):
        self._dispatch("CLICK", {"point": [x, y]})

    def long_press(self, x, y):
        self._dispatch("LONG_PRESS", {"point": [x, y]})

    def type_text(self, text):
        self._dispatch("TYPE", {"text": text})

    def scroll(self, start, end):
        self._dispatch("SCROLL", {"start_point": list(start), "end_point": list(end)})

    def back(self):
        self._dispatch("BACK", {})

    def go_home(self):
        self._dispatch("HOME", {})


class ScriptedReasoner:
    """Finite predictions/exceptions, reusable by recovery contract tests."""
    def __init__(self, script, *, clock: FakeClock | None = None):
        self.script = list(script)
        self.clock = clock or FakeClock()
        self.calls = []

    def predict(self, instruction, screenshot, history, **kwargs):
        self.calls.append({"instruction": instruction, "history_length": len(history)})
        self.clock.sleep(0.1)
        if not self.script:
            return ActionOutput(Action("COMPLETE", {"status": "failed", "reason": "script_exhausted"}))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            item = item()
        if isinstance(item, ActionOutput):
            return item
        action = item["action"]
        return ActionOutput(Action(action["type"], copy.deepcopy(action.get("parameters", {}))),
                            action_summary=item.get("description", ""),
                            screen_summary=item.get("screen", "Mock application fixture"),
                            usage={"input_tokens": 12, "output_tokens": 5})
