"""弹窗识别:高置信度规则、自动关闭边界、任务相关性保护。"""

from seetouch.core.popups import (
    POPUP_AD,
    POPUP_NOTICE,
    POPUP_PERMISSION,
    POPUP_RATING,
    POPUP_UPDATE,
    UiNode,
    detect_popup,
    parse_ui_nodes,
    popup_hint,
    should_auto_dismiss,
    task_targets_popup,
)


def node(text="", desc="", node_id="", klass="android.widget.Button",
         center=(500, 800), flags="click") -> str:
    x, y = center
    return (
        f'- text="{text}" desc="{desc}" id="{node_id}" class="{klass}" '
        f"center=[{x},{y}] bounds=[{x - 50},{y - 20},{x + 50},{y + 20}] flags={flags}"
    )


PERMISSION_CTX = "\n".join([
    node("允许「Chrome」访问相机？", klass="TextView", flags="-"),
    node("允许", center=(300, 900)),
    node("拒绝", center=(700, 900)),
])

UPDATE_CTX = "\n".join([
    node("发现新版本 12.0.1", klass="TextView", flags="-"),
    node("立即更新", center=(300, 900)),
    node("以后再说", center=(700, 900)),
])

RATING_CTX = "\n".join([
    node("喜欢这个应用吗？", klass="TextView", flags="-"),
    node("去评分", center=(300, 900)),
    node("以后再说", center=(700, 900)),
])

AD_CTX = "\n".join([
    node("广告", klass="TextView", flags="-"),
    node("跳过广告", center=(900, 200)),
])

NOTICE_CTX = "\n".join([
    node("已保存到相册", klass="TextView", flags="-"),
    node("我知道了", center=(500, 900)),
])

NORMAL_CTX = "\n".join([
    node("搜索设置", center=(500, 200)),
    node("蓝牙", klass="TextView", flags="-"),
    node("关闭", klass="android.widget.Switch", center=(900, 600)),
    node("WLAN", klass="TextView", flags="-"),
])

UPDATE_PAGE_NO_DISMISS = "\n".join([
    node("系统更新", klass="TextView", flags="-"),
    node("检查更新", center=(500, 600)),
])


def test_parse_ui_nodes_extracts_fields():
    nodes = parse_ui_nodes(PERMISSION_CTX)
    assert len(nodes) == 3
    allow = nodes[1]
    assert isinstance(allow, UiNode)
    assert allow.label == "允许"
    assert allow.center == (300, 900)
    assert allow.clickable is True
    assert nodes[0].clickable is False


def test_permission_popup_detected_but_never_auto_dismissed():
    popup = detect_popup(PERMISSION_CTX, "com.google.android.permissioncontroller")
    assert popup is not None
    assert popup.kind == POPUP_PERMISSION
    assert popup.dismiss is None
    assert should_auto_dismiss(popup, "打开蓝牙") is False
    hint = popup_hint(popup)
    assert "权限" in hint
    assert "center=[300,900]" in hint
    assert "不要为了推进任务随意授权" in hint


def test_update_popup_picks_safe_dismiss_button():
    popup = detect_popup(UPDATE_CTX, "com.example.app")
    assert popup is not None
    assert popup.kind == POPUP_UPDATE
    assert popup.dismiss is not None
    assert popup.dismiss.label == "以后再说"
    assert should_auto_dismiss(popup, "打开蓝牙") is True


def test_rating_popup_detected():
    popup = detect_popup(RATING_CTX, "com.example.app")
    assert popup is not None
    assert popup.kind == POPUP_RATING
    assert popup.dismiss.label == "以后再说"


def test_ad_popup_uses_skip_button():
    popup = detect_popup(AD_CTX, "com.example.game")
    assert popup is not None
    assert popup.kind == POPUP_AD
    assert popup.dismiss.label == "跳过广告"


def test_notice_popup_detected():
    popup = detect_popup(NOTICE_CTX, "com.example.app")
    assert popup is not None
    assert popup.kind == POPUP_NOTICE
    assert popup.dismiss.label == "我知道了"


def test_normal_page_not_detected():
    assert detect_popup(NORMAL_CTX, "com.android.settings") is None


def test_update_page_without_dismiss_button_not_detected():
    assert detect_popup(UPDATE_PAGE_NO_DISMISS, "com.android.settings") is None


def test_bare_close_button_is_not_auto_dismissed():
    ctx = "\n".join([
        node("确定要退出吗？", klass="TextView", flags="-"),
        node("关闭", center=(300, 900)),
        node("确定", center=(700, 900)),
    ])
    assert detect_popup(ctx, "com.example.app") is None


def test_task_mentions_popup_blocks_auto_dismiss():
    popup = detect_popup(UPDATE_CTX, "com.example.app")
    assert popup is not None
    for instruction in ("关闭更新提示", "给这个应用评分", "跳过广告", "处理权限弹窗"):
        assert task_targets_popup(instruction) is True
        assert should_auto_dismiss(popup, instruction) is False


def test_signature_ignores_coordinates_but_tracks_kind():
    moved = UPDATE_CTX.replace("center=[700,900]", "center=[720,920]")
    first = detect_popup(UPDATE_CTX, "com.example.app")
    second = detect_popup(moved, "com.example.app")
    other = detect_popup(RATING_CTX, "com.example.app")
    assert first.signature == second.signature
    assert first.signature != other.signature


def test_empty_context_detects_nothing():
    assert detect_popup("", "com.example.app") is None
    assert detect_popup("not a ui tree", "com.example.app") is None
