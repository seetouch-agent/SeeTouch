"""验证当前屏幕几何下的坐标换算与点击落点。

用于旋转/折叠/分屏/多分辨率验证:打印设备报告的几何、截图尺寸和 wm size,
对控件做"像素中心 -> 归一化 -> 像素"往返检查,并可选地真实点击一次。

用法:
  python scripts/verify_geometry.py --serial emulator-5554
  python scripts/verify_geometry.py --resource search_action_bar --click
  python scripts/verify_geometry.py --text 设置 --click
  python scripts/verify_geometry.py --list
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seetouch.device.android.controller import AndroidController
from seetouch.perception.screen import norm_to_pixel, pixel_to_norm


def _signature(controller: AndroidController) -> str:
    return hashlib.sha1(controller.ui_context().encode("utf-8")).hexdigest()


def _find(elements, text: str | None, resource: str | None):
    for element in elements:
        haystack = " ".join(
            str(element.get(key) or "") for key in ("text", "desc", "resource")
        )
        needle = text or resource
        if needle and needle in haystack:
            return element
    return None


def _center(element) -> tuple[int, int]:
    left, top, right, bottom = element["bounds"]
    return (left + right) // 2, (top + bottom) // 2


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", default=None, help="adb serial;默认自动选择")
    parser.add_argument("--text", default=None, help="按 text/desc 子串选择目标控件")
    parser.add_argument("--resource", default=None, help="按 resource-id 子串选择目标控件")
    parser.add_argument("--click", action="store_true", help="对选中控件真实点击一次")
    parser.add_argument("--list", action="store_true", help="列出可点击控件后退出")
    args = parser.parse_args()

    controller = AndroidController(args.serial)
    refreshed = controller.refresh_screen_geometry()
    screenshot = controller.screenshot()
    geometry = controller.screen_geometry()
    wm_size = str(controller._d.shell("wm size").output).strip().replace("\n", " | ")

    print(f"refreshed geometry : {refreshed}")
    print(f"screenshot size    : {screenshot.size}")
    print(f"active geometry    : {geometry}")
    print(f"wm size            : {wm_size}")
    if tuple(screenshot.size) != tuple(geometry[:2]):
        print("WARN: 截图尺寸与设备尺寸不一致,坐标空间可能错位")

    width, height = geometry[:2]
    elements = controller.ui_elements(limit=200)
    clickable = [element for element in elements if element.get("clickable")]

    if args.list:
        for element in clickable[:40]:
            cx, cy = _center(element)
            nx, ny = pixel_to_norm(cx, cy, (width, height))
            print(f"  ({cx:4d},{cy:4d}) -> ({nx:3d},{ny:3d})  "
                  f"{element.get('text') or element.get('desc') or element.get('resource')}")
        return 0

    max_error = 0
    for element in clickable:
        cx, cy = _center(element)
        nx, ny = pixel_to_norm(cx, cy, (width, height))
        px, py = norm_to_pixel(nx, ny, (width, height))
        max_error = max(max_error, abs(px - cx), abs(py - cy))
    print(f"clickable nodes    : {len(clickable)}")
    print(f"round-trip error   : {max_error} px (应 <= 1)")

    if not (args.text or args.resource):
        return 0

    target = _find(clickable, args.text, args.resource)
    if target is None:
        print("未找到目标控件;可用 --list 查看候选")
        return 1
    cx, cy = _center(target)
    nx, ny = pixel_to_norm(cx, cy, (width, height))
    px, py = norm_to_pixel(nx, ny, (width, height))
    label = target.get("text") or target.get("desc") or target.get("resource")
    print(f"target             : {label!r} bounds={target['bounds']}")
    print(f"target center      : ({cx},{cy}) -> norm=({nx},{ny}) -> ({px},{py})")
    print(f"dispatch offset    : {abs(px - cx)} px, {abs(py - cy)} px")

    if not args.click:
        return 0

    before_app = controller.current_app()
    before_sig = _signature(controller)
    controller.click(nx, ny)
    time.sleep(1.5)
    after_app = controller.current_app()
    after_sig = _signature(controller)
    print(f"foreground         : {before_app} -> {after_app}")
    print(f"screen changed     : {before_sig != after_sig}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
