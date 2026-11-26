"""safety/guard.py 单测。"""

from __future__ import annotations

import pytest

from seetouch.core.action import (
    ACTION_CLICK,
    ACTION_COMPLETE,
    Action,
    ActionOutput,
)
from seetouch.core.task import Task
from seetouch.safety.guard import (
    Guard,
    action_is_sensitive,
    task_is_sensitive,
)


def _output(
    action_type: str = ACTION_CLICK,
    parameters: dict | None = None,
    action_summary: str = "",
    screen_summary: str = "",
) -> ActionOutput:
    return ActionOutput(
        action=Action(type=action_type, parameters=parameters or {"point": [100, 100]}),
        action_summary=action_summary,
        screen_summary=screen_summary,
    )


# ---------- 关键词识别 ----------

def test_task_sensitive_for_payment():
    assert task_is_sensitive("帮我在美团支付外卖订单")


def test_task_sensitive_for_order():
    assert task_is_sensitive("在饿了么下单一份麦当劳")


def test_task_not_sensitive_for_browse():
    assert not task_is_sensitive("打开抖音看看推荐视频")


@pytest.mark.parametrize("summary", [
    "点击立即支付按钮", "确认支付", "确认结算", "确定清除数据", "确认发送", "确认允许访问相册",
])
def test_explicit_sensitive_actions_remain_sensitive(summary):
    assert action_is_sensitive(_output(action_summary=summary))


@pytest.mark.parametrize("summary", ["点击确认按钮", "点击“确定”按钮", "确认当前筛选条件"])
def test_generic_confirmation_word_is_not_a_risk_by_itself(summary):
    assert not action_is_sensitive(_output(action_summary=summary, screen_summary="筛选设置页"))


def test_generic_confirmation_uses_explicit_sensitive_screen_summary_without_ui_nodes():
    guard = Guard()
    out = _output(action_summary="点击确认按钮", screen_summary="已进入付款页")
    assert guard.needs_confirmation(Task("继续"), out)
    assert guard.last_assessment.source == "screen_summary"


def test_generic_confirmation_with_position_still_uses_destructive_dialog_context():
    guard = Guard()
    out = _output(action_summary="点击右下角的“确定”按钮", screen_summary="是否要删除此记录？")
    assert guard.needs_confirmation(Task("处理当前记录"), out)
    assert guard.last_assessment.source == "screen_summary"


def test_generic_confirmation_is_not_bound_to_another_actionable_control():
    guard = Guard()
    out = _output(action_summary="点击确定按钮", screen_summary="修改商品筛选选项")
    nodes = '\n'.join([
        '- text="确定" desc="" center=[100,100] flags=click',
        '- text="立即支付" desc="" center=[900,900] flags=click',
    ])
    assert not guard.needs_confirmation(Task("设置筛选条件"), out, ui_context=nodes)


def test_action_not_sensitive_when_complete():
    out = _output(action_type=ACTION_COMPLETE, action_summary="任务完成")
    assert not action_is_sensitive(out)


def test_action_not_sensitive_for_browsing_click():
    out = _output(action_summary="点击搜索框")
    assert not action_is_sensitive(out)


# ---------- Guard 组合 ----------

def test_needs_confirmation_combines_task_and_action():
    task = Task(instruction="去美团下单一份猪蹄")
    sensitive_out = _output(action_summary="点击确认下单按钮")
    benign_out = _output(action_summary="点击搜索框")

    guard = Guard(prompt_fn=lambda _msg: True)
    assert guard.needs_confirmation(task, sensitive_out)
    assert not guard.needs_confirmation(task, benign_out)


def test_needs_confirmation_even_when_task_has_no_sensitive_keyword():
    task = Task(instruction="跟张三说明天开会")
    sensitive_out = _output(action_summary="点击立即支付")
    guard = Guard(prompt_fn=lambda _msg: True)
    assert guard.needs_confirmation(task, sensitive_out)


def test_ask_uses_prompt_fn():
    answers = []
    def fake_prompt(message: str) -> bool:
        answers.append(message)
        return False

    guard = Guard(prompt_fn=fake_prompt)
    out = _output(action_summary="点击立即支付", screen_summary="支付页")
    approved = guard.ask(out, screenshot_path="/tmp/x.png")
    assert approved is False
    assert len(answers) == 1
    assert "立即支付" in answers[0]
    assert "/tmp/x.png" in answers[0]
