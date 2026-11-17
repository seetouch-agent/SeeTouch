"""敏感操作批准后若被人工接管打断，重观察时不应再次询问。"""
from unittest.mock import Mock

from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.guard import Guard
from seetouch.safety.screen import ScreenSafety


def _device():
    device = Mock()
    device.screenshot.return_value = Image.new("RGB", (100, 200), "white")
    device.screen_size.return_value = (100, 200)
    device.screen_geometry.return_value = (100, 200, 0)
    device.refresh_screen_geometry.return_value = (100, 200, 0)
    device.current_app.return_value = "com.test"
    device.ui_context.return_value = ""
    device.ui_elements.return_value = []
    device.screen_safety.return_value = ScreenSafety("clear")
    return device


def test_approval_survives_takeover_interruption(tmp_path):
    device = _device()
    asked = []
    state = {"take_over_pending": False}

    def request(data):
        asked.append(data)
        # 批准后立刻把屏幕切到敏感态，让随后的安全检查要求人工接管。
        state["take_over_pending"] = True
        return {"approved": True}

    # inspect_screen 用 getattr_static 探测 screen_safety，Mock 上探不到；
    # 走 takeover_reason 分支来触发接管。
    def takeover_reason():
        return "需要人工确认" if state["take_over_pending"] else None

    device.takeover_reason.side_effect = takeover_reason
    takeovers = []

    def interact(data):
        takeovers.append(data)
        state["take_over_pending"] = False  # 用户点“我已完成”
        return {"status": "resumed"}

    sensitive = ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="确认删除")
    reasoner = Mock()
    reasoner.predict.side_effect = [sensitive, sensitive, ActionOutput(Action("COMPLETE"))]
    runner = Runner(device, reasoner, guard=Guard(request_fn=request), interaction=interact,
                    control=ExecutionControl(), runs_dir=tmp_path, action_settle_seconds=0)

    result = runner.run(Task("删除一条记录"))

    assert result.completed is True
    assert len(asked) == 1, "同一动作批准后不应再次询问"
    assert len(takeovers) >= 1
    assert device.click.call_count == 1
