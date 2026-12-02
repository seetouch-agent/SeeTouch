"""PC 端模拟器验证:动作后自适应等待。

用 Chrome 渲染一个本地页面,每次点击按钮都会改变页面内容再稳定。
分别在自适应等待与固定 1 秒两种模式下执行同样的步骤,从 trace 读取
每步 ``phase_timings["settle"]`` 与 notes,对比平均等待并检查标记:

  1. 自适应模式下每步都有 ``settle: stable``,且平均等待短于固定 1 秒;
  2. 固定模式没有 ``settle:`` 标记,每步接近 1 秒;
  3. 页面确实响应了每次点击(计数递增),不是截到旧画面。

用法:
  python scripts/verify_settle.py
  python scripts/verify_settle.py --serial emulator-5554 --port 8766 --steps 4
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seetouch.core.action import ACTION_CLICK, ACTION_COMPLETE, Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.device.android.controller import AndroidController

PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  body { margin: 0; font-family: sans-serif; background: #fff; text-align: center; }
  button { position: fixed; left: 8%; right: 8%; top: 40%; height: 18%;
           font-size: 38px; border-radius: 14px; }
  #count { position: fixed; left: 0; right: 0; top: 70%; font-size: 34px; color: #222; }
</style>
<button onclick="next()">下一步</button>
<div id="count">计数：0</div>
<script>
function next() {
  const el = document.getElementById('count');
  const n = parseInt(el.textContent.split('：')[1], 10) + 1;
  el.textContent = '计数：' + n;
}
</script>
</html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if not self.path.startswith("/settle"):
            self.send_error(404)
            return
        data = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # 静默访问日志
        pass


class _CachedForeground:
    """把 current_app 固定为 Chrome。

    该脚本只测 settle 耗时;模拟器上 uiautomator2 的前台查询每次约 5 秒,
    会让两种模式都出现与等待无关的抖动,还容易把 adb 连接拖住。
    """

    def __init__(self, controller: AndroidController, package: str = "com.android.chrome"):
        self._controller = controller
        self._package = package

    def __getattr__(self, name):
        return getattr(self._controller, name)

    def current_app(self) -> str:
        return self._package


class ScriptedReasoner:
    def __init__(self, clicks: int, point: tuple[int, int]):
        self.actions = [Action(ACTION_CLICK, {"point": list(point)})] * clicks
        self.actions.append(Action(ACTION_COMPLETE, {}))

    def predict(self, instruction, screenshot, history):
        action = self.actions.pop(0) if self.actions else Action(ACTION_COMPLETE, {})
        return ActionOutput(action=action)


def open_page(controller: AndroidController, base: str) -> None:
    controller._d.shell(
        f"am start -a android.intent.action.VIEW "
        f"-d '{base}/settle.html?t={int(time.time())}' -p com.android.chrome"
    )
    time.sleep(5)


def button_point(controller: AndroidController) -> tuple[int, int]:
    context = controller.ui_context(limit=120)
    match = re.search(r'text="下一步"[^\n]*center=\[(\d+),(\d+)\]', context)
    if not match:
        raise SystemExit("找不到“下一步”按钮,Chrome 页面可能没加载完:\n" + context[:500])
    # ui_context 的 center 已经是 0–1000 归一化坐标,直接交给 Runner。
    return int(match.group(1)), int(match.group(2))


def read_trace(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def run_mode(controller, base, *, adaptive: bool, steps: int) -> dict:
    open_page(controller, base)
    point = button_point(controller)
    name = "adaptive" if adaptive else "fixed"
    runs = Path(tempfile.mkdtemp(prefix=f"verify_settle_{name}_"))
    runner = Runner(
        _CachedForeground(controller),
        ScriptedReasoner(steps, point),
        runs_dir=runs,
        action_settle_seconds=1.0,
        adaptive_settle=adaptive,
        # 同一个按钮连点,不要被“重复动作”保护提前终止。
        max_consecutive_identical_actions=steps + 2,
    )
    result = runner.run(Task("点击下一步", task_id=name))
    trace = read_trace(runs / name / "trace.jsonl")
    click_steps = [step for step in trace if step.get("action_type") == ACTION_CLICK]
    settles = [step["phase_timings"].get("settle") for step in click_steps]
    notes = [step.get("notes") or [] for step in click_steps]
    return {
        "completed": result.completed,
        "point": point,
        "settles": settles,
        "notes": notes,
        "texts": re.findall(r'text="([^"]+)"', controller.ui_context(limit=120)),
        "trace": str(runs / name / "trace.jsonl"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", default=None, help="adb serial;默认自动选择")
    parser.add_argument("--port", type=int, default=8766, help="本地测试页面端口")
    parser.add_argument("--steps", type=int, default=4, help="每个模式的点击步数")
    args = parser.parse_args()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://10.0.2.2:{args.port}"

    controller = AndroidController(args.serial)
    failures: list[str] = []

    def check(cond: bool, message: str) -> None:
        print(("PASS " if cond else "FAIL ") + message)
        if not cond:
            failures.append(message)

    adaptive = run_mode(controller, base, adaptive=True, steps=args.steps)
    fixed = run_mode(controller, base, adaptive=False, steps=args.steps)
    server.shutdown()

    print("\nadaptive settles:", [f"{value:.3f}s" for value in adaptive["settles"]])
    print("fixed settles:   ", [f"{value:.3f}s" for value in fixed["settles"]])
    print("adaptive trace:", adaptive["trace"])
    print("fixed trace:   ", fixed["trace"])

    check(adaptive["completed"], "adaptive: Runner completes")
    check(fixed["completed"], "fixed: Runner completes")
    check(
        f"计数：{args.steps}" in adaptive["texts"],
        "adaptive: page advanced by every click",
    )
    check(
        f"计数：{args.steps}" in fixed["texts"],
        "fixed: page advanced by every click",
    )
    check(len(adaptive["settles"]) == args.steps, "adaptive: one settle sample per click")
    check(
        all(note.startswith("settle: stable") for notes in adaptive["notes"] for note in notes),
        "adaptive: every click marked settle: stable",
    )
    check(
        not any(note.startswith("settle:") for notes in fixed["notes"] for note in notes),
        "fixed: no adaptive settle note",
    )
    adaptive_mean = sum(adaptive["settles"]) / len(adaptive["settles"]) if adaptive["settles"] else 0
    fixed_mean = sum(fixed["settles"]) / len(fixed["settles"]) if fixed["settles"] else 0
    print(f"\nmean settle: adaptive={adaptive_mean:.3f}s fixed={fixed_mean:.3f}s")
    check(adaptive_mean < fixed_mean, "adaptive mean settle is shorter than fixed 1s")
    check(
        all(value < 3.0 for value in adaptive["settles"]),
        "adaptive: no step hits the 3s cap on a stable page",
    )

    print("\nRESULT:", "ALL PASS" if not failures else f"{len(failures)} FAILED")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
