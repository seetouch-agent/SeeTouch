"""Evidence from device/UI, never a model-provided recipient count or permission."""
import hashlib
import re


def bulk_intent(text: str) -> bool:
    return bool(re.search(r"群发|批量|多选|全选|通讯录|多个(?:联系人|群)|群组|群聊|[2-9]\d*\s*(?:个联系人|个人)|\b(broadcast(?:ing)?|forward(?:ing)?|multi|recipients?)\b", text, re.I))


def bulk_context(task: str, summary: str, ui: str, action: str) -> dict:
    if action not in {"CLICK", "LONG_PRESS", "TYPE"}:
        return {}
    bulk = bulk_intent(task + " " + summary + " " + ui)
    if not bulk:
        return {}
    # A task-level risk does not authorize any action; uncertain clicks in a bulk
    # workflow are conservatively inspected as well as explicit send/forward.
    if not (re.search(r"发送|转发|全选|多选|群发|\b(send|forward|select)\b", summary + " " + ui, re.I)):
        return {}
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
    return {"category": "bulk_send", "recipient_count": count,
            "count_source": "device_ui" if count is not None else "unknown",
            "selection_fingerprint": hashlib.sha256(ui.encode()).hexdigest()}


def resolve_target(device, name: str) -> str | None:
    resolver = getattr(device, "resolve_app", None)
    if not callable(resolver):
        return None
    value = resolver(name)
    return value if isinstance(value, str) and value else None


def blocked_target_label(out, ui: str) -> bool:
    """Conservative pre-click protection for explicitly visible financial targets."""
    if out.action.type not in {"CLICK", "LONG_PRESS"}:
        return False
    labels = [out.action_summary or ""]
    point = out.action.parameters.get("point")
    if isinstance(point, (list, tuple)) and len(point) == 2:
        for row in ui.splitlines():
            center = re.search(r'center=\[(\d+),\s*(\d+)\]', row)
            if center and sum((float(p) - int(c)) ** 2 for p, c in zip(point, center.groups())) <= 40 ** 2:
                labels.extend(re.findall(r'(?:text|desc)="([^"]*)"', row))
    return any(re.search(r"支付宝|银行\s*(?:App|应用)|Alipay", label, re.I) for label in labels)
