from seetouch.harness.observation import build_observation
from seetouch.safety.action_context import bulk_context
import pytest


@pytest.mark.parametrize("caption", ["更多选项", "更多选择", "安全选项", "More options"])
@pytest.mark.parametrize("action,summary", [("CLICK", "点击正文输入框"), ("TYPE", "输入标题"), ("CLICK", "发送")])
def test_menu_is_not_a_recipient_selection(caption, action, summary):
    screen = f'- text="" desc="{caption}" id="" class="ImageView" center=[951,71] flags=click'
    assert bulk_context("记录视频标题", summary, screen, action) == {}


@pytest.mark.parametrize("caption", ["多选", "全选", "选择联系人，按钮", "多选模式", "Select all"])
def test_actual_recipient_controls_still_require_count(caption):
    screen = f'- text="" desc="{caption}" id="" class="Button" center=[951,71] flags=click'
    assert bulk_context("发送给多个联系人", "点击发送", screen, "CLICK")["recipient_count"] is None


def test_setting_note_text_does_not_send_to_a_selection():
    editor = build_observation(elements=[
        {"class": "android.widget.EditText", "focused": True, "shown_hint": "笔记",
         "resource": "EnterBody", "bounds": [0, 200, 400, 600]},
        {"class": "android.widget.Button", "text": "全选", "clickable": True, "bounds": [0, 0, 140, 50]},
    ], screen_size=(400, 800))
    ui = editor.render()
    assert bulk_context("将标题保存为一条笔记", "输入完整标题", ui, "TYPE", observation=editor) == {}
    for action, summary, screen in [
        ("CLICK", "发送", ui), ("TYPE", "输入名称", ui + "\n选择联系人"),
    ]:
        assert bulk_context("继续", summary, screen, action, observation=editor)["category"] == "bulk_send"
    assert bulk_context("向多个联系人群发", "输入正文", ui, "TYPE", observation=editor)["recipient_count"] is None
