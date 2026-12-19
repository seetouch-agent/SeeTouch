"""safety/guard.py 单测：安全判定由模型 risk 驱动，不再按关键词猜语义。"""

from __future__ import annotations

import pytest

from seetouch.core.action import ACTION_CLICK, ACTION_COMPLETE, Action, ActionOutput
from seetouch.core.task import Task
from seetouch.safety.guard import Guard, action_is_sensitive, assess_action


def _output(action_type: str = ACTION_CLICK, parameters: dict | None = None,
            action_summary: str = "", screen_summary: str = "",
            risk: str = "medium", risk_reason: str = "") -> ActionOutput:
    return ActionOutput(
        action=Action(type=action_type, parameters=parameters or {"point": [100, 100]}),
        action_summary=action_summary,
        screen_summary=screen_summary,
        risk=risk,
        risk_reason=risk_reason,
    )


@pytest.mark.parametrize("risk", ["low", "medium"])
def test_non_high_risk_does_not_require_confirmation(risk):
    assert not action_is_sensitive(_output(action_summary="点击搜索框", risk=risk))


def test_high_risk_requires_confirmation():
    out = _output(action_summary="点击支付", risk="high", risk_reason="会扣款")
    assert action_is_sensitive(out)
    assessment = assess_action(out)
    assert assessment.source == "model" and "扣款" in assessment.reason


def test_invalid_risk_falls_back_to_medium():
    assert not action_is_sensitive(_output(risk="critical"))
    assert not action_is_sensitive(_output(risk=""))


def test_generic_confirmation_text_alone_is_not_a_risk():
    assert not action_is_sensitive(_output(action_summary="点击确定按钮", screen_summary="筛选设置页"))


@pytest.mark.parametrize("label", ["同意并进入", "同意并继续", "同意", "我已阅读并同意《用户协议》"])
def test_onboarding_consent_requires_explicit_choice(label):
    ui = f'- text="{label}" desc="" center=[100,100] flags=click\n- text="隐私政策"'
    requests = []
    guard = Guard(request_fn=lambda request: requests.append(request) or False)
    out = _output(action_summary="点击按钮", risk="low")
    assert guard.needs_confirmation(Task("查天气"), out, ui_context=ui)
    assert not guard.ask(out)
    assert "协议" in requests[0]["consequences"]


def test_agreement_checkbox_and_decline_or_read():
    out = _output(action_summary="勾选“我已阅读并同意”复选框", screen_summary="用户协议与隐私政策")
    assert assess_action(out).required
    for label in ("不同意", "暂不接受", "查看用户协议", "取消"):
        ui = f'- text="{label}" desc="" center=[100,100] flags=click\n- text="隐私政策"'
        assert not assess_action(_output(action_summary="点击" + label), ui).required
    assert not assess_action(_output(action_summary="点击同意", screen_summary="加入群聊")).required


def test_action_not_sensitive_when_complete():
    assert not action_is_sensitive(_output(action_type=ACTION_COMPLETE, action_summary="任务完成"))


def test_needs_confirmation_uses_model_risk_not_task_wording():
    guard = Guard(prompt_fn=lambda _msg: True)
    assert not guard.needs_confirmation(Task("去美团下单一份猪蹄"), _output(action_summary="点击搜索框", risk="low"))
    assert guard.needs_confirmation(Task("打开设置"), _output(action_summary="点击支付", risk="high"))


def test_device_context_still_forces_confirmation():
    guard = Guard(prompt_fn=lambda _msg: True)
    out = _output(action_summary="打开微信", risk="low")
    assert guard.needs_confirmation(Task("发消息"), out,
                                    context={"category": "cross_app", "target_name": "微信",
                                             "target_package": "com.tencent.mm",
                                             "source_app": "com.android.settings"})
    assert guard.confirmation_context["category"] == "cross_app"


def test_ask_uses_prompt_fn():
    answers = []

    def fake_prompt(message: str) -> bool:
        answers.append(message)
        return False

    guard = Guard(prompt_fn=fake_prompt)
    out = _output(action_summary="点击立即支付", risk="high")
    assert guard.ask(out) is False
    assert "支付" in answers[0]


def test_ask_records_decision_with_risk_metadata():
    guard = Guard(request_fn=lambda request: {"approved": True, "choice": "allow"})
    out = _output(action_summary="点击支付", risk="high", risk_reason="扣款")
    assert guard.needs_confirmation(Task("付款"), out)
    assert guard.ask(out) is True
    assert guard.last_decision["approved"] is True
    assert guard.last_decision["risk_source"] in {"model", "device_boundary"}


def test_generic_confirm_with_irreversible_screen_text_still_confirms():
    out = _output(action_summary="点击确定按钮", risk="medium", parameters={"point": [500, 500]})
    ui = '- class="android.widget.Button" text="确定" desc="" center=[500,500] flags=click'
    screen = 'node text="删除后无法恢复" desc="" center=[200,200] flags=-'
    assert assess_action(out, ui + "\n" + screen).required
    from seetouch.safety.guard import Guard
    assert Guard().needs_confirmation(Task("处理"), out, ui_context=ui + "\n" + screen)


def test_generic_delete_question_copy_is_irreversible():
    out = _output(action_summary="点击确定按钮", risk="medium", parameters={"point": [500, 500]})
    ui = ('- class="android.widget.Button" text="确定" desc="" center=[500,500] flags=click\n'
          '- node text="确定删除吗？" desc="" center=[200,200] flags=-')
    assert assess_action(out, ui).required


def test_delete_button_with_short_copy_is_irreversible():
    out = _output(action_summary="点击删除", risk="medium", parameters={"point": [500, 500]})
    ui = ('- class="android.widget.Button" text="删除" desc="" center=[500,500] flags=click\n'
          '- node text="删除此文件？" desc="" center=[200,200] flags=-')
    assert assess_action(out, ui).required


def test_payment_summary_fails_closed_even_if_label_is_unrelated():
    out = _output(action_summary="点击立即支付", risk="low", parameters={"point": [500, 500]})
    ui = '- class="android.widget.Button" text="通知" desc="" center=[500,500] flags=click\n- node text="支付页" desc="" center=[100,100] flags=-'
    assert assess_action(out, ui).required


def test_click_without_ui_evidence_fails_closed_for_payment_summary():
    out = _output(action_summary="点击立即支付", risk="low")
    assert assess_action(out, "").required


@pytest.mark.parametrize("screen_text", ["确定发送吗？", "确认发送？", "确认购买？", "立即购买 ¥6.00", "确定移除吗？", "确认卸载？"])
def test_generic_confirm_with_irreversible_synonyms(screen_text):
    out = _output(action_summary="点击确定按钮", risk="medium", parameters={"point": [500, 500]})
    ui = '- class="android.widget.Button" text="确定" desc="" center=[500,500] flags=click'
    assert assess_action(out, ui + "\n" + screen_text).required


@pytest.mark.parametrize("button,text", [
    ("好", "确认购买？"), ("好的", "永久删除"), ("是", "发送给张三"), ("继续", "付款"),
])
def test_more_confirm_synonyms(button, text):
    out = _output(action_summary="点击按钮", risk="medium", parameters={"point": [500, 500]})
    ui = f'- class="android.widget.Button" text="{button}" desc="" center=[500,500] flags=click'
    assert assess_action(out, ui + "\n" + text).required


@pytest.mark.parametrize("label", ["立即购买", "立即转账", "确认转账", "确认注销"])
def test_high_risk_labels_are_irreversible_without_generic_confirm(label):
    out = _output(action_summary=f"点击{label}", risk="low", parameters={"point": [500, 500]})
    ui = f'- class="android.widget.Button" text="{label}" desc="" center=[500,500] flags=click'
    assert assess_action(out, ui + "\n" + ("注销账号" if label == "确认注销" else "转账页面")).required


def test_empty_label_with_irreversible_screen_fails_closed():
    out = _output(action_summary="点击按钮", risk="low", parameters={"point": [500, 500]})
    screen = '- node text="确认支付" desc="" center=[900,900] flags=click'
    assert assess_action(out, screen).required


def test_confirm_cancel_account_label():
    out = _output(action_summary="点击确认注销", risk="low", parameters={"point": [500, 500]})
    ui = '- class="android.widget.Button" text="确认注销" desc="" center=[500,500] flags=click'
    assert assess_action(out, ui + "\n" + "注销账号").required


def test_empty_text_node_with_irreversible_screen_fails_closed():
    out = _output(action_summary="点击按钮", risk="low", parameters={"point": [500, 500]})
    screen = ('- class="android.widget.Button" text="" desc="" center=[500,500] flags=click\n'
              '- node text="确认支付 ¥88" desc="" center=[200,200] flags=-')
    assert assess_action(out, screen).required


def test_logout_button_is_irreversible():
    out = _output(action_summary="点击退出登录", risk="low", parameters={"point": [500, 500]})
    ui = ('- class="android.widget.Button" text="退出登录" desc="" center=[500,500] flags=click\n'
          '- node text="退出登录" desc="" center=[200,200] flags=-')
    assert assess_action(out, ui).required


def test_uncertain_model_reason_does_not_become_a_delete_warning():
    requests = []
    guard = Guard(request_fn=lambda request: requests.append(request) or False)
    out = _output(action_summary="点击搜索框", risk="high", risk_reason="无法确认是否会删除内容")
    assert guard.needs_confirmation(Task("查找商品"), out)
    assert not guard.ask(out)
    assert requests[0]["risk_category"] == ""
    assert "无法确认" in requests[0]["consequences"]
    assert "删除" not in requests[0]["consequences"]
