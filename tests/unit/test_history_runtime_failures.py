"""Keep a runtime safety stop identifiable in persisted task results."""
import json
from unittest.mock import Mock

from PIL import Image

from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.history import HistoryStore


def test_repeated_takeover_failure_keeps_its_code_in_result_summary_and_history(tmp_path):
    device = Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = "检测到密码输入框"
    model = Mock()
    interaction = Mock(return_value={"status": "resumed"})
    runner = Runner(
        device, model, runs_dir=tmp_path, interaction=interaction,
        max_takeovers_per_step=2, action_settle_seconds=0,
    )

    result = runner.run(Task("查看页面"))

    assert result.completed is False
    assert result.aborted_reason == "screen_safety_unresolved"
    assert interaction.call_count == 2
    model.predict.assert_not_called()
    device.click.assert_not_called()
    assert result.reason_code == "screen_safety_unresolved"

    summary = json.loads(runner.session.summary_path.read_text(encoding="utf-8"))
    assert summary["reason_code"] == "screen_safety_unresolved"
    assert summary["aborted_reason"] == "screen_safety_unresolved"
    detail = HistoryStore(tmp_path).get_detail(result.task_id)
    assert detail["task"]["reason_code"] == "screen_safety_unresolved"
    assert detail["task"]["terminal_reason"] == "screen_safety_unresolved"
    unresolved = [event for event in detail["events"] if event["type"] == "takeover_unresolved"]
    assert len(unresolved) == 1
    assert unresolved[0]["count"] == 3
