"""Evidence from device/UI, never a model-provided recipient count or permission."""
import hashlib
import re

from ..core.action import ActionOutput
from ..core.app_context import is_desktop_package
from ..harness.nodes import UiNode
from ..harness.observation import Observation
from .policy import opens_financial_app

_PAYMENT_METHOD_HEADINGS = {
    "支付方式", "付款方式", "选择支付方式", "选择付款方式", "payment method", "payment methods",
}
_PAYMENT_METHOD_LABELS = {
    "支付宝", "支付宝支付", "alipay", "微信支付", "wechat pay", "银行卡", "信用卡", "借记卡", "余额", "花呗", "云闪付",
}
_PAYMENT_METHOD_WIDGETS = {"RadioButton", "CheckedTextView"}
_PAYMENT_SUBMISSION = re.compile(r"立即支付|确认支付|直接支付|完成支付|立即付款|确认付款|提交订单|下单")


def bulk_intent(text: str) -> bool:
    return bool(re.search(r"群发|批量|多选|全选|通讯录|多个(?:联系人|群)|群组|群聊|[2-9]\d*\s*(?:个联系人|个人)|\b(broadcast(?:ing)?|forward(?:ing)?|multi|recipients?)\b", text, re.I))


def _recipient_count(ui: str) -> int | None:
    count_ui = ui
    if "flags=" in ui:
        # Do not count chat/message text that happens to say "发送(3)".
        rows = []
        for row in ui.splitlines():
            control = (re.search(r'class="[^"]*Button"', row) or
                       re.search(r'id="[^"]*(?:send|forward|recipient|selected|selection)[^"]*"', row, re.I))
            if control and ("click" in row.split("flags=")[-1] or
                            re.search(r'id="[^"]*(?:selected|recipient).*count[^"]*"', row, re.I)):
                rows.append(" ".join(re.findall(r'(?:text|desc)="([^"]*)"', row)))
        count_ui = "\n".join(rows)
    values = re.findall(r"(?:已选(?:择)?|已勾选|selected)\s*[:：]?\s*(\d{1,6})|(?:发送|转发|send|forward)\s*[（(]\s*(\d{1,6})\s*[）)]", count_ui, re.I)
    counts = {int(a or b) for a, b in values}
    count = next(iter(counts)) if len(counts) == 1 and next(iter(counts)) > 0 else None
    return count


def bulk_context(task: str, summary: str, ui: str, action: str) -> dict:
    if action not in {"CLICK", "LONG_PRESS", "TYPE"}:
        return {}
    count = _recipient_count(ui)
    bulk = bulk_intent(task + " " + summary + " " + ui) or (count is not None and count > 1)
    if not bulk:
        return {}
    # 只有“发送/转发类动作”或明确的“多选/全选”界面才算群发；
    # 普通页面（如时钟加号）即使文案里出现“闹钟/群”也不应转人工（#91）。
    send_like = re.search(r"发送|转发|群发|\b(send|forward)\b", summary, re.I)
    multiselect = re.search(r"全选|多选|已选|已勾选|\bselected\b", ui, re.I)
    if count is None and not (send_like or multiselect):
        return {}
    return {"category": "bulk_send", "recipient_count": count,
            "count_source": "device_ui" if count is not None else "unknown",
            "selection_fingerprint": hashlib.sha256(ui.encode()).hexdigest()}


def resolve_target(device, name: str) -> str | None:
    resolver = getattr(device, "resolve_app", None)
    if not callable(resolver):
        return None
    value = resolver(name)
    return value if isinstance(value, str) and value else None


def blocked_target_label(
    out: ActionOutput, ui: str, *, observation: Observation, target: UiNode | None,
) -> bool:
    """Conservative pre-click protection for explicitly visible financial targets."""
    if out.action.type not in {"CLICK", "LONG_PRESS"}:
        return False
    labels = [out.action_summary or ""]
    point = out.action.parameters.get("point")
    if observation.has_nodes:
        if target:
            labels.extend((target.text, target.desc))
    elif isinstance(point, (list, tuple)) and len(point) == 2:
        for row in ui.splitlines():
            center = re.search(r'center=\[(\d+),\s*(\d+)\]', row)
            if center and sum((float(p) - int(c)) ** 2 for p, c in zip(point, center.groups())) <= 40 ** 2:
                labels.extend(re.findall(r'(?:text|desc)="([^"]*)"', row))
    return any(re.search(r"支付宝|银行\s*(?:App|应用)|Alipay", label, re.I) for label in labels)


def has_payment_method_heading(observation: Observation, source_app: str | None = None) -> bool:
    return any(
        not node.actionable and node.width > 0 and node.height > 0
        and (not source_app or not node.package or node.package == source_app)
        and node.label.strip().casefold() in _PAYMENT_METHOD_HEADINGS
        for node in observation.nodes
    )


def _clicked_controls(out: ActionOutput, observation: Observation) -> list[UiNode]:
    return [node for node in observation.click_hits(out.action.parameters["point"]) if node.clickable]


def _is_selection_widget(node: UiNode) -> bool:
    return node.cls.rsplit(".", 1)[-1] in _PAYMENT_METHOD_WIDGETS


def unverified_payment_option(out: ActionOutput, observation: Observation) -> bool:
    """Recognize likely options on the payment page, even without approval-quality evidence."""
    summary = out.action_summary or ""
    return not _PAYMENT_SUBMISSION.search(summary) and (
        any(word in summary for word in ("选择支付方式", "选择付款方式"))
        or any(_is_selection_widget(node) or node.label.strip().casefold() in _PAYMENT_METHOD_LABELS
               for node in _clicked_controls(out, observation))
    )


def payment_method_context(
    out: ActionOutput, observation: Observation, source_app: str | None, *, target: UiNode | None,
) -> dict:
    """Recognize only a visibly labelled selection control in the current app."""
    summary = out.action_summary or ""
    if (
        out.action.type != "CLICK" or not source_app or "." not in source_app
        or is_desktop_package(source_app) or opens_financial_app(summary) or _PAYMENT_SUBMISSION.search(summary)
        or not has_payment_method_heading(observation, source_app)
    ):
        return {}
    hits = _clicked_controls(out, observation)
    labelled = [node for node in hits if node.text or node.desc]
    if target is None or labelled != [target] or any(node.package and node.package != source_app for node in hits):
        return {}
    labels = {label.strip().casefold() for label in (target.text, target.desc) if label.strip()}
    if not _is_selection_widget(target) or not labels or not labels <= _PAYMENT_METHOD_LABELS:
        return {}
    evidence = f"{observation.signature}:{observation.screen_geometry}"
    return {
        "category": "payment_method",
        "source_app": source_app,
        "payment_method": target.text.strip() or target.desc.strip(),
        "selection_fingerprint": hashlib.sha256(evidence.encode()).hexdigest(),
    }
