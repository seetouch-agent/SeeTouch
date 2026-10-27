"""Local C UI demonstration with explicitly mocked device and model.

Run from repository root: python -m scripts.demo_member_c --port 5056
This does not prove real-device or real-agent task success.
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from seetouch.config import AppSettings
from seetouch.core.action import Action, ActionOutput
from seetouch.debugger import app as debugger


class DemoDevice:
    def screenshot(self):
        image = Image.new("RGB", (400, 720), "#eef2f7")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=20)
        draw.rounded_rectangle((24, 34, 376, 650), radius=20, fill="white")
        draw.text((48, 62), "MOCK / MEMBER C", fill="#315579", font=font)
        draw.text((48, 140), "Message preview", fill="#172b44", font=font)
        draw.text((48, 190), "Meeting at 10:00", fill="#172b44", font=font)
        draw.rounded_rectangle((80, 520, 320, 600), radius=12, fill="#315579")
        draw.text((172, 546), "SEND", fill="white", font=font)
        return image

    def takeover_reason(self):
        return None

    def ui_context(self):
        return '- text="发送" center=[500,778] bounds=[80,520,320,600] flags=click'

    def click(self, *_):
        pass

    def current_app(self):
        return "mock.messages"


class DemoReasoner:
    def __init__(self):
        self.index = 0

    def predict(self, *_):
        sequence = [
            ActionOutput(Action("ASK_USER", {"question": "这条通知发给谁？", "options": ["项目小组", "课程助教"]})),
            ActionOutput(Action("TAKE_OVER", {"reason": "演示人工完成身份验证；完成后点击继续"})),
            ActionOutput(Action("CLICK", {"point": [500, 778]}), action_summary="发送会议通知"),
            ActionOutput(Action("COMPLETE", {"answer": "Mock 交互演示已结束；未连接真实设备或模型"})),
        ]
        result = sequence[min(self.index, len(sequence) - 1)]
        self.index += 1
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5056)
    parser.add_argument("--runs-dir", type=Path, default=Path("runs/mock-member-c"))
    args = parser.parse_args()
    debugger.AndroidController = lambda **_: DemoDevice()
    debugger.create_reasoner = lambda *_: DemoReasoner()
    app, socket = debugger.create_app(AppSettings(None, args.runs_dir, 20, "INFO"))
    print(f"MOCK ONLY: http://127.0.0.1:{args.port} — no model/device connected", flush=True)
    socket.run(app, host="127.0.0.1", port=args.port, allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()
