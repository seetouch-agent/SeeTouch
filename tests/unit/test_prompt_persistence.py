"""系统提示词必须要求：完成前验证、清单任务翻到底、少转人工、别草草失败。"""
from seetouch.reasoning.prompts import static_system_prompt


def test_completion_requires_verification_not_just_matching_page():
    text = static_system_prompt()
    assert "全部**子目标" in text or "全部" in text
    assert "完成前自检" in text
    assert "仅仅“页面看起来相关”不算完成" in text


def test_enumeration_tasks_must_scroll_to_end_before_answer():
    text = static_system_prompt()
    assert "整理/汇总类任务必须完整采集" in text
    assert "滚动列表直到出现“没有更多/到底”" in text


def test_takeover_is_restricted_to_credentials_and_biometrics():
    text = static_system_prompt()
    assert "TAKE_OVER 只在真正无法由自动化完成时使用" in text
    assert "广告/弹窗/优惠券/权限弹窗" in text


def test_failure_requires_exhausting_alternatives():
    text = static_system_prompt()
    assert "不要草草结束，也不要轻易宣布失败" in text
    assert "不得因“不确定”“看起来不像”就放弃或转人工" in text
