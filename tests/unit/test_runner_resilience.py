"""Runner execution-budget, retry, and trace metadata tests."""

import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image

from seetouch.core.action import ACTION_COMPLETE, ACTION_WAIT, Action, ActionOutput
from seetouch.core.exceptions import VLMAPIError
from seetouch.core.runner import Runner
from seetouch.core.task import Task


def _device():
    device = MagicMock()
    device.screenshot.return_value = Image.new("RGB", (100, 200))
    device.current_app.return_value = None
    return device


def _complete():
    return ActionOutput(
        action=Action(type=ACTION_COMPLETE, parameters={}),
        raw_output='{"action":"COMPLETE","parameters":{}}',
    )


def test_unrequested_force_stop_recovery_stops_before_navigation(tmp_path):
    for action in [Action("HOME"), Action("LONG_PRESS", {"point": [500, 782]}),
                   Action("OPEN", {"app_name": "设置"})]:
        reasoner = MagicMock()
        reasoner.predict.return_value = ActionOutput(
            action=action, action_summary="进入应用信息强制停止地图，再重新启动以恢复界面。")
        device = _device()
        result = Runner(device, reasoner, runs_dir=tmp_path).run(
            Task("打开地图，搜索上海虹桥火车站，查看驾车路线", task_id="map-" + action.type))
        assert not result.completed and result.aborted_reason == "recovery_out_of_scope"
        device.home.assert_not_called()
        device.long_press.assert_not_called()
        device.open_app.assert_not_called()


def test_force_stop_requires_explicit_task():
    from seetouch.safety.policy import unrequested_force_stop
    assert not unrequested_force_stop("请强行停止测试应用", "点击强制停止")
    assert unrequested_force_stop("不要强停应用", "进入设置以强制关闭应用")
    assert not unrequested_force_stop("查询系统版本", "打开设置")


def test_task_timeout_is_terminal_and_classified(tmp_path):
    reasoner = MagicMock()
    runner = Runner(
        _device(), reasoner, runs_dir=tmp_path,
        task_timeout_seconds=0.01, max_model_retries=0,
    )
    task = Task("open settings", task_id="timeout-task")
    runner.start(task)
    time.sleep(0.02)
    result = runner.step()
    assert result.terminal
    assert result.terminal_reason == "task_timeout"
    runner.session.summarize()
    summary = json.loads((tmp_path / task.task_id / "summary.json").read_text(encoding="utf-8"))
    assert summary["completed"] is False
    assert summary["reason_code"] == "timeout"


def test_transient_api_error_retries_then_succeeds(tmp_path):
    rate_limited = VLMAPIError("429")
    rate_limited.status_code = 429
    reasoner = MagicMock()
    reasoner._config = SimpleNamespace(model_id="vision-test")
    reasoner.predict.side_effect = [rate_limited, _complete()]
    runner = Runner(
        _device(), reasoner, runs_dir=tmp_path,
        max_model_retries=1, model_retry_backoff_seconds=0,
    )
    task = Task("open settings", task_id="retry-task")
    result = runner.run(task)
    assert result.completed is True
    assert reasoner.predict.call_count == 2
    interactions = (tmp_path / task.task_id / "interactions.jsonl").read_text(encoding="utf-8")
    assert '"type": "model_retry"' in interactions
    trace = json.loads((tmp_path / task.task_id / "trace.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert trace["task_id"] == "retry-task"
    assert trace["model_id"] == "vision-test"
    assert trace["reasoner"] == "MagicMock"


def test_auth_error_is_not_retried(tmp_path):
    denied = VLMAPIError("401")
    denied.status_code = 401
    reasoner = MagicMock()
    reasoner.predict.side_effect = denied
    result = Runner(
        _device(), reasoner, runs_dir=tmp_path,
        max_model_retries=3, model_retry_backoff_seconds=0,
    ).run(Task("open settings", task_id="auth-task"))
    assert result.completed is False
    assert result.reason_code == "permission_missing"
    assert reasoner.predict.call_count == 1


def test_parse_retry_recovers_without_executing_fallback(tmp_path):
    bad = ActionOutput(action=Action(type=ACTION_WAIT), raw_output="bad", parse_error=True)
    reasoner = MagicMock()
    reasoner.predict.side_effect = [bad, _complete()]
    device = _device()
    result = Runner(device, reasoner, runs_dir=tmp_path).run(Task("test", task_id="parse-ok"))
    assert result.completed
    assert reasoner.predict.call_count == 2
    assert "无法解析" in reasoner.predict.call_args_list[1].args[0]
    device.click.assert_not_called()


def test_parse_retry_exhaustion_stops_without_dispatch(tmp_path):
    bad = ActionOutput(action=Action(type=ACTION_WAIT), raw_output="bad", parse_error=True)
    reasoner = MagicMock()
    reasoner.predict.return_value = bad
    device = _device()
    result = Runner(device, reasoner, runs_dir=tmp_path).run(Task("test", task_id="parse-fail"))
    assert not result.completed
    assert result.aborted_reason == "unparsable_response"
    assert reasoner.predict.call_count == 3
    device.click.assert_not_called()


def test_default_retry_budget_and_backoff(tmp_path, monkeypatch):
    error = VLMAPIError("429")
    error.status_code = 429
    reasoner = MagicMock()
    reasoner.predict.side_effect = [error, error, error, _complete()]
    runner = Runner(_device(), reasoner, runs_dir=tmp_path)
    delays = []
    monkeypatch.setattr(runner, "_sleep", delays.append)
    result = runner.run(Task("open settings", task_id="default-retry"))
    assert result.completed
    assert reasoner.predict.call_count == 4
    assert delays[:3] == [1.0, 2.0, 4.0]
    events = [json.loads(line) for line in
              (tmp_path / "default-retry" / "interactions.jsonl").read_text().splitlines()]
    retries = [event for event in events if event.get("type") == "model_retry"]
    assert [event["delay_seconds"] for event in retries] == [1.0, 2.0, 4.0]
