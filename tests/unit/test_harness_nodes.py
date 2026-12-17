"""UI 节点模型：多来源归一化、渲染与签名。"""

import json

from seetouch.harness.nodes import (
    UiNode,
    node_from_element,
    nodes_from_elements,
    nodes_from_rows,
    nodes_from_xml,
    nodes_signature,
    render_nodes,
)
from seetouch.core.popups import parse_ui_nodes

XML = """<?xml version="1.0"?>
<hierarchy rotation="0">
  <node package="com.android.systemui" text="12:00" class="android.widget.TextView"
        clickable="false" scrollable="false" focused="false" bounds="[0,0][100,50]" />
  <node package="com.android.settings" text="深色主题" class="android.widget.TextView"
        clickable="true" scrollable="false" focused="false" bounds="[100,200][900,300]" />
  <node package="com.android.settings" text="" class="android.widget.EditText"
        clickable="true" scrollable="false" focused="true" bounds="[100,400][900,500]" />
  <node package="com.android.settings" text="" class="android.widget.FrameLayout"
        clickable="false" scrollable="false" focused="false" bounds="[0,0][0,0]" />
</hierarchy>
"""


def test_nodes_from_xml_normalises_bounds_and_flags():
    nodes = nodes_from_xml(XML, screen=(1000, 1000))
    assert [n.text for n in nodes] == ["深色主题", ""]
    first, second = nodes
    assert first.center((1000, 1000)) == (500, 250)
    assert first.clickable and not first.editable
    assert second.editable and second.focused
    assert second.center((1000, 1000)) == (500, 450)


def test_nodes_from_xml_skips_system_ui_and_zero_size():
    nodes = nodes_from_xml(XML, screen=(1000, 1000))
    assert all("12:00" != n.text for n in nodes)
    assert all(n.width > 0 and n.height > 0 for n in nodes)


def test_nodes_from_elements_accepts_flags_string_and_bools():
    nodes = nodes_from_elements([
        {"text": " 确定 ", "flags": "click,focus", "bounds": (0, 100, 200, 200)},
        {"text": "搜索", "clickable": True, "editable": True, "bounds": [0, 300, 200, 400]},
    ], screen=(1000, 1000))
    assert nodes[0].text == "确定" and nodes[0].clickable and nodes[0].focused
    assert nodes[1].clickable and nodes[1].editable


def test_node_cleans_quotes_and_collapses_whitespace():
    node = node_from_element({"text": 'a\n"b"   c', "bounds": [0, 0, 10, 10]})
    assert node.text == "a 'b' c"


def test_nodes_from_rows_reads_bridge_format():
    nodes = nodes_from_rows([
        "深色主题\t\tswitch_widget\tSwitch\t100\t200\t900\t300\tclick,scroll",
        "搜索\t\tsearch\tEditText\t100\t400\t900\t500\tedit,focus",
        "broken-row",
    ], screen=(1000, 1000))
    assert len(nodes) == 2
    assert nodes[0].center((1000, 1000)) == (500, 250)
    assert nodes[1].editable and nodes[1].focused


def test_render_nodes_respects_limits():
    nodes = [UiNode(text=f"项{i}", bounds=(0, i * 10, 100, i * 10 + 10)) for i in range(20)]
    text = render_nodes(nodes, (1000, 1000), limit=5)
    assert len(text.splitlines()) == 5
    assert "项0" in text and "项5" not in text

    truncated = render_nodes(nodes, (1000, 1000), limit=20, max_chars=40)
    assert len(truncated) == 40


def test_visible_hint_is_separate_from_identical_entered_text_and_passwords():
    row = "ai外网\t\tquery\tEditText\t0\t0\t600\t90\tclick,edit,focus"
    empty, = nodes_from_rows([row + ",hint"])
    filled, = nodes_from_rows([row])
    assert (empty.text, empty.shown_hint, empty.label) == ("", "ai外网", "ai外网")
    assert (filled.text, filled.shown_hint) == ("ai外网", "")
    assert nodes_signature([empty]) != nodes_signature([filled])
    line = render_nodes([empty], (1080, 1920))
    assert 'text=""' in line and 'hint="ai外网"' in line
    assert parse_ui_nodes(line)[0].flags == ("click", "edit", "focus")
    secret, = nodes_from_rows([row + ",hint,password"])
    assert secret.password and not secret.text and not secret.shown_hint
    assert "ai外网" not in secret.to_line((1080, 1920))


def test_native_checkbox_and_disabled_button_change_observation():
    from seetouch.device.android_native.controller import NativeAndroidController
    from seetouch.harness.observation import build_observation

    class Bridge:
        def uiNodes(self):
            return self.rows

    class Device:
        _b = Bridge()
        def refresh_screen_geometry(self):
            return (440, 782, 0)

    device = Device()
    def observe(box, button):
        device._b.rows = [
            f"\t\tagreement\tCheckBox\t12\t400\t48\t436\t{box}",
            f"同意\t\tsubmit\tButton\t40\t460\t400\t530\t{button}",
        ]
        return build_observation(elements=NativeAndroidController.ui_elements(device), screen_size=(440, 782))

    before = observe("unchecked", "click,disabled")
    after = observe("checked", "click")
    assert before.nodes[0].checked is False and after.nodes[0].checked is True
    assert not before.nodes[1].actionable and after.nodes[1].actionable
    assert "flags=unchecked" in before.render() and "flags=disabled" in before.render()
    assert "flags=checked" in after.render() and "flags=click" in after.render()
    assert before.signature != observe("checked", "click,disabled").signature
    assert before.signature != observe("unchecked", "click").signature


def test_selected_state_is_distinct_from_focus_and_check_state():
    row = "城市\t\ttab\tTextView\t0\t0\t200\t40\tclick"
    normal, focused, selected = [nodes_from_rows([row + flag])[0] for flag in ("", ",focus", ",selected")]
    assert normal.checked is None and selected.checked is None
    assert normal.stable_key() == focused.stable_key() != selected.stable_key()
    assert "flags=click,selected" in selected.to_line((440, 782))


def test_render_nodes_keeps_legacy_line_format():
    node = UiNode(text="设置", bounds=(100, 200, 900, 300), clickable=True)
    line = node.to_line((1000, 1000))
    assert line.startswith('- text="设置"')
    assert "center=[500,250]" in line
    assert "flags=click" in line


def test_signature_ignores_focus_but_tracks_content():
    base = UiNode(text="设置", bounds=(0, 0, 100, 100), clickable=True)
    focused = UiNode(text="设置", bounds=(0, 0, 100, 100), clickable=True, focused=True)
    other = UiNode(text="蓝牙", bounds=(0, 0, 100, 100), clickable=True)
    assert nodes_signature([base]) == nodes_signature([focused])
    assert nodes_signature([base]) != nodes_signature([other])
    assert nodes_signature([]) == ""


def test_bili_title_round_trips_without_changing_punctuation_or_truncating():
    from seetouch.safety.privacy import CredentialRedactor
    from seetouch.device.android_native.controller import NativeAndroidController
    full = '这段包含  两个空格、“AI”，及 "GPU"！' + "长" * 93
    preview = full.replace('"', "'")[:80]
    fields = [preview, "", "title", "TextView", "1", "2", "21", "42", "-"]
    result = ["video", json.dumps(full, ensure_ascii=False), "true"]

    class Bridge:
        def __init__(self, row):
            self.row = row

        def uiNodes(self):
            return [self.row]

    class Device:
        def __init__(self, row):
            self._b = Bridge(row)

        def refresh_screen_geometry(self):
            return (1080, 1920, 0)

    for hint_column in ([], [""]):
        row = "\t".join(fields + hint_column + result)
        elements = NativeAndroidController.ui_elements(Device(row))
        observed, = nodes_from_elements(CredentialRedactor().clean(elements))
        assert (observed.result_role, observed.result_title, observed.result_list_start) == ("video", full, True)
        assert len(observed.text) <= 80
        sensitive = full + " " + "sk-test12345678912345"
        elements[0]["result_title"] = sensitive
        redacted, = nodes_from_elements(CredentialRedactor().clean(elements))
        assert not redacted.result_title


def test_invalid_or_protected_bili_title_metadata_keeps_legacy_observation():
    row = "普通标题\t\ttitle\tTextView\t1\t2\t21\t42\t-"
    for suffix in ('', '\tvideo\tbroken@@@\ttrue', '\tvideo\t"另外一条"\ttrue',
                   '\tlive\t"普通标题"\ttrue', '\tvideo\t"普通标题"\t1'):
        n, = nodes_from_rows([row + suffix])
        assert n.text == "普通标题" and not n.result_role and not n.result_title and not n.result_list_start
    secret, = nodes_from_rows([row[:-1] + 'password\tvideo\t"普通标题"\ttrue'])
    assert secret.password and not secret.text and not secret.result_title
    n = node_from_element(dict(text="普通标题", resource="title", **{"class": "TextView"}, package="other",
                               result_role="video", result_title="普通标题", result_list_start=True))
    assert not n.result_role


def test_bili_expanded_description_preserves_only_bound_detail_title():
    full = '原生视频，带 "逗号" 与标点！' + '长' * 87
    desc = ('互动视频，' + full + '，展开').replace('"', "'")[:80]
    base = ['', desc, '', 'ViewGroup', '0', '8', '60', '42', 'click']
    marked = ['detail', json.dumps(full, ensure_ascii=False), 'false']

    def row(values):
        return nodes_from_rows(['\t'.join(values)])[0]

    detail = row(base + marked)
    assert (detail.result_role, detail.result_title, detail.result_list_start) == ('detail', full, False)
    assert not row(base[:-1] + ['-'] + marked).result_role
    assert not row(base + ['video'] + marked[1:]).result_role
    assert not row(base + marked[:2] + ['true']).result_role
    assert not row(base + ['detail', '"other"', 'false']).result_role


def test_nodes_from_rows_accepts_ten_column_rows_with_hint():
    nodes = nodes_from_rows([
        "\t\tphone\tEditText\t100\t400\t900\t500\tedit\t请输入手机号",
        "\t\tsearch\tEditText\t100\t600\t900\t700\tedit,focus",
    ], screen=(1000, 1000))
    assert len(nodes) == 2
    assert nodes[0].hint == "请输入手机号"
    assert nodes[0].label == "请输入手机号"
    assert nodes[1].hint == ""


def test_node_state_flags_parse_from_rows_and_elements():
    (switch,) = nodes_from_rows([
        "WLAN\t\tswitch_widget\tSwitch\t100\t200\t900\t300\tclick,checked",
    ], screen=(1000, 1000))
    assert switch.checked and switch.enabled

    node = node_from_element({
        "text": "深色主题", "bounds": (100, 200, 900, 300),
        "flags": "click,selected,disabled",
    })
    assert node.selected and not node.enabled and not node.actionable


def test_hint_renders_only_when_present():
    empty = UiNode(hint="搜索", bounds=(100, 400, 900, 500), editable=True)
    line = empty.to_line((1000, 1000))
    assert 'hint="搜索"' in line
    assert "edit" in line.split("flags=")[-1]

    node = UiNode(text="设置", bounds=(100, 200, 900, 300))
    assert "hint=" not in node.to_line((1000, 1000))


def test_password_node_hides_hint_and_state():
    node = UiNode(hint="密码", password=True)
    assert node.hint == ""


def test_signature_tracks_checked_state():
    off = UiNode(text="WLAN", bounds=(0, 0, 100, 100), clickable=True)
    on = UiNode(text="WLAN", bounds=(0, 0, 100, 100), clickable=True, checked=True)
    assert nodes_signature([off]) != nodes_signature([on])
