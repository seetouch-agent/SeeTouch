"""常见弹窗识别与处置建议。

输入是设备层已有的 `ui_context()` 文本(PC 与 Android 格式一致),
输出是一个 `PopupCandidate`:类型、可点按钮、建议关闭目标和签名。

这里只做"识别 + 建议",不直接操作设备;是否自动关闭由 Runner 决定。
识别规则刻意保持窄范围:
  - 自动关闭只接受语义明确的"稍后/跳过/我知道了"类按钮;
  - 权限弹窗永不自动同意,只把按钮和坐标交给模型;
  - 低置信度页面一律不识别,避免把正常界面的"关闭"开关点掉。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

POPUP_PERMISSION = "permission"
POPUP_UPDATE = "update"
POPUP_RATING = "rating"
POPUP_AD = "ad"
POPUP_NOTICE = "notice"

KIND_LABELS = {
    POPUP_PERMISSION: "权限",
    POPUP_UPDATE: "应用更新",
    POPUP_RATING: "评分/评价",
    POPUP_AD: "广告",
    POPUP_NOTICE: "系统提示",
}

_LINE_RE = re.compile(
    r'^- text="(?P<text>.*?)" desc="(?P<desc>.*?)" id="(?P<node_id>.*?)" '
    r'(?:hint="(?P<hint>.*?)" )?'
    r'class="(?P<klass>.*?)" center=\[(?P<cx>-?\d+),(?P<cy>-?\d+)\] '
    r'bounds=\[(?P<x1>-?\d+),(?P<y1>-?\d+),(?P<x2>-?\d+),(?P<y2>-?\d+)\] '
    r'(?:hint="[^"]*" )?'
    r"flags=(?P<flags>.*)$"
)

_PERMISSION_ALLOW = {"允许", "仅在使用中允许", "始终允许", "允许一次", "仅此一次"}
_PERMISSION_DENY = {"拒绝", "不允许", "禁止", "拒绝一次"}

_UPDATE_CONTEXT = re.compile(r"更新|升级|新版本|版本更新")
_UPDATE_DISMISS = ("暂不更新", "以后再说", "稍后再说", "稍后", "下次再说")

_RATING_CONTEXT = re.compile(r"评分|评价|喜欢.*应用|五星|反馈|体验")
_RATING_DISMISS = ("以后再说", "不再提醒", "暂不评价", "下次再说", "跳过")

_AD_DISMISS = ("跳过广告", "关闭广告", "跳过")

_NOTICE_DISMISS = ("我知道了", "知道了")

# 任务本身就在处理弹窗时,不要抢答
_TASK_POPUP_WORDS = (
    "弹窗", "更新", "升级", "评分", "评价", "广告",
    "权限", "允许", "拒绝", "授权", "跳过", "教程", "引导",
)


@dataclass
class UiNode:
    text: str
    desc: str
    node_id: str
    klass: str
    center: tuple[int, int]
    bounds: tuple[int, int, int, int]
    flags: tuple[str, ...]

    @property
    def label(self) -> str:
        return (self.text or self.desc).strip()

    @property
    def clickable(self) -> bool:
        return "click" in self.flags


@dataclass
class PopupCandidate:
    kind: str
    signature: str
    package: str | None
    buttons: list[UiNode]
    dismiss: UiNode | None

    @property
    def is_permission(self) -> bool:
        return self.kind == POPUP_PERMISSION


def parse_ui_nodes(ui_context: str) -> list[UiNode]:
    nodes: list[UiNode] = []
    for line in (ui_context or "").splitlines():
        match = _LINE_RE.match(line.strip())
        if not match:
            continue
        flags = tuple(f for f in match.group("flags").split(",") if f and f != "-")
        nodes.append(
            UiNode(
                text=match.group("text"),
                desc=match.group("desc"),
                node_id=match.group("node_id"),
                klass=match.group("klass"),
                center=(int(match.group("cx")), int(match.group("cy"))),
                bounds=(
                    int(match.group("x1")), int(match.group("y1")),
                    int(match.group("x2")), int(match.group("y2")),
                ),
                flags=flags,
            )
        )
    return nodes


def _clickable_nodes(nodes: list[UiNode]) -> list[UiNode]:
    seen: set[tuple[str, tuple[int, int]]] = set()
    out: list[UiNode] = []
    for node in nodes:
        label = node.label
        if not node.clickable or not label:
            continue
        key = (label, node.center)
        if key in seen:
            continue
        seen.add(key)
        out.append(node)
    return out


def splash_countdown_seconds(ui_context: str, package: str | None) -> int | None:
    """Bilibili's launch overlay covers a live, already actionable home page."""
    if package != "tv.danmaku.bili" or 'id="count_down"' not in ui_context:
        return None
    nodes = parse_ui_nodes(ui_context)
    skip = next((n for n in nodes if n.node_id == "count_down" and n.clickable
                 and n.klass.rsplit(".", 1)[-1] == "TextView"), None)
    if skip is None:
        return None
    timer = re.fullmatch(r"跳过\s*([0-9]{1,2})\s*(?:秒|s)?", skip.label)
    if timer is None:
        return None
    left, top, right, bottom = skip.bounds
    overlay = any(n.node_id == "splash_layout" and n.clickable
                  and n.bounds[0] <= left < right <= n.bounds[2]
                  and n.bounds[1] <= top < bottom <= n.bounds[3] for n in nodes)
    return int(timer.group(1)) if overlay else None


def _pick(nodes: list[UiNode], labels: tuple[str, ...]) -> UiNode | None:
    for label in labels:
        for node in nodes:
            if node.label == label:
                return node
    return None


def _signature(kind: str, package: str | None, nodes: list[UiNode]) -> str:
    material = "|".join(
        [kind, package or ""] + sorted({n.label[:40] for n in nodes})
    )
    return hashlib.sha1(material.encode("utf-8")).hexdigest()[:12]


def _candidate(
    kind: str,
    package: str | None,
    nodes: list[UiNode],
    clickable: list[UiNode],
    dismiss: UiNode | None,
) -> PopupCandidate:
    buttons = clickable[:6]
    return PopupCandidate(
        kind=kind,
        signature=_signature(kind, package, nodes),
        package=package,
        buttons=buttons,
        dismiss=dismiss,
    )


def detect_popup(ui_context: str, package: str | None = None) -> PopupCandidate | None:
    """从 UI 树文本识别高置信度弹窗;识别不到返回 None。"""
    nodes = parse_ui_nodes(ui_context)
    if not nodes:
        return None
    clickable = _clickable_nodes(nodes)
    if not clickable:
        return None
    joined = " ".join(n.label for n in nodes if n.label)

    # 1. 权限弹窗:包名或"允许 + 拒绝 + 权限语境",永不自动同意
    perm_pkg = bool(package and "permissioncontroller" in package.lower())
    labels = {n.label for n in clickable}
    has_allow = bool(labels & _PERMISSION_ALLOW)
    has_deny = bool(labels & _PERMISSION_DENY)
    perm_context = re.search(r"权限|访问|请求|想要", joined) is not None
    if perm_pkg or (has_allow and has_deny and perm_context):
        return _candidate(POPUP_PERMISSION, package, nodes, clickable, None)

    # 2. 广告:跳过/关闭广告,语义最明确
    ad = _pick(clickable, _AD_DISMISS)
    if ad is not None:
        return _candidate(POPUP_AD, package, nodes, clickable, ad)

    # 3. 更新提示
    if _UPDATE_CONTEXT.search(joined):
        dismiss = _pick(clickable, _UPDATE_DISMISS)
        if dismiss is not None:
            return _candidate(POPUP_UPDATE, package, nodes, clickable, dismiss)

    # 4. 评分/评价
    if _RATING_CONTEXT.search(joined):
        dismiss = _pick(clickable, _RATING_DISMISS)
        if dismiss is not None:
            return _candidate(POPUP_RATING, package, nodes, clickable, dismiss)

    # 5. 普通提示
    notice = _pick(clickable, _NOTICE_DISMISS)
    if notice is not None:
        return _candidate(POPUP_NOTICE, package, nodes, clickable, notice)

    return None


def task_targets_popup(instruction: str) -> bool:
    """任务本身可能在处理弹窗/更新/权限时,不自动关闭。"""
    text = instruction or ""
    return any(word in text for word in _TASK_POPUP_WORDS)


def popup_hint(popup: PopupCandidate) -> str:
    """给模型的提示(带按钮归一化坐标)。"""
    kind = KIND_LABELS.get(popup.kind, popup.kind)
    lines = [
        f"系统检测到疑似{kind}弹窗（{popup.package or '未知应用'}），请先处理再继续："
    ]
    for node in popup.buttons[:5]:
        label = node.label.replace('"', "'")[:24]
        lines.append(f"- 按钮「{label}」 center=[{node.center[0]},{node.center[1]}]")
    if popup.is_permission:
        lines.append("不要为了推进任务随意授权；按任务需要选择允许或拒绝。")
    else:
        lines.append("与本任务无关时优先关闭或稍后处理。")
    return "\n".join(lines)


def should_auto_dismiss(popup: PopupCandidate, instruction: str) -> bool:
    return (
        popup.dismiss is not None
        and not popup.is_permission
        and not task_targets_popup(instruction)
    )
