"""Ground the AOSP stopwatch's split display and its destructive Reset control."""
import re

from .observation import Observation
from .nodes import UiNode


STOPPED_LAPS = ("系统时钟的秒表已停止，圈速记录仍在。每按一次 LAP 就分出一段，"
                "最新的一行还显示最后一次记圈到停止之间的时间。例如按一次 LAP 后看到 #1 和 #2 是正常结果。")


def stopped_laps_reset(package: str | None, observation: Observation) -> UiNode | None:
    if package != "com.android.deskclock":
        return None
    controls = {node.resource.rsplit("/", 1)[-1]: node for node in observation.nodes}
    if not {"stopwatch_time_wrapper", "lap_number", "lap_time", "lap_total"} <= controls.keys():
        return None
    reset, start = controls.get("left_button"), controls.get("fab")
    if (reset and reset.clickable and (reset.desc or reset.text).casefold() in {"reset", "重置", "复位"}
            and start and start.clickable and start.desc.casefold() in {"start", "启动", "开始"}):
        return reset
    return None


def keep_laps(instruction: str) -> bool:
    # A requested reset remains available. Only protect a positively requested
    # retained record or an explicit prohibition on clearing the stopwatch.
    if re.search(r"(?:\b(?:do not|don't|never)\s+(?:reset|clear)\b|(?:不要|不得|别)(?:重置|清零|清除))", instruction, re.I):
        return True
    if re.search(r"\b(?:reset|clear)\b|重置|清零|清除", instruction, re.I):
        return False
    return bool(re.search(r"\b(?:keep|leave|retain|preserve)\b[^.!?\n]{0,65}\b(?:laps?|splits?|records?)\b"
                          r"|(?:保留|留下|保存)[^。！？\n]{0,25}(?:圈|计时记录|计次记录)", instruction, re.I))
