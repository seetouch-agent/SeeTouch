from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.harness.stopwatch import STOPPED_LAPS


@pytest.mark.parametrize("task,package,blocked", [
    ("Leave the recorded lap visible for later.", "com.android.deskclock", True),
    ("停表后保留圈速记录。", "com.android.deskclock", True),
    ("Reset the stopwatch first, then keep the next lap.", "com.android.deskclock", False),
    ("Keep the recorded lap.", "org.other", False),
])
def test_reset_of_retained_lap(tmp_path, task, package, blocked):
    device, model = Mock(), Mock()
    device.current_app.return_value = package
    device.takeover_reason.return_value = None
    device.screen_size.return_value = (100, 200)
    device.screen_geometry.return_value = (100, 200, 0)
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.ui_elements.return_value = [
        {"resource": key, "desc": label, "bounds": rect, "clickable": True}
        for key, label, rect in (
            ("stopwatch_time_wrapper", "", [0, 10, 40, 30]), ("lap_number", "# 1", [0, 40, 20, 55]),
            ("lap_time", "06.40", [30, 40, 50, 55]), ("lap_total", "06.40", [55, 40, 75, 55]),
            ("left_button", "Reset", [0, 165, 30, 200]), ("fab", "Start", [40, 165, 60, 200]))]
    device.ui_context.return_value = ""
    model.predict.side_effect = [ActionOutput(Action("CLICK", {"point": [150, 900]})),
                                 ActionOutput(Action("COMPLETE"))]
    runner = Runner(device, model, runs_dir=tmp_path, action_settle_seconds=0)
    assert runner.run(Task(task)).completed
    assert device.click.call_count == int(not blocked)
    assert (STOPPED_LAPS in str(model.predict.call_args_list[0])) == (package == "com.android.deskclock")
    events = (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8")
    assert ("retained_lap_reset_blocked" in events) == blocked
