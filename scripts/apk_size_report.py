"""统计 APK 体积构成，按类别与 ABI 汇总。

优化体积前先要看清钱花在哪：Chaquopy 的 Python 运行时、原生库、dex、
资源各占多少，双 ABI 又各占多少。本脚本只读 ZIP 中央目录，不解压文件。

用法:
  python scripts/apk_size_report.py app-release.apk
  python scripts/apk_size_report.py app-release.apk --json size.json --top 10
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

DEX_PATTERN = re.compile(r"classes\d*\.dex")
CHAQUOPY_PREFIX = "assets/chaquopy/"


def human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def categorize(name: str) -> tuple[str, str]:
    """把 APK 内条目归到 (大类, 细分) 二元组。"""
    parts = name.split("/")
    if name.startswith("lib/") and len(parts) >= 3:
        return "native", parts[1]
    if name.startswith(CHAQUOPY_PREFIX):
        rest = name[len(CHAQUOPY_PREFIX):]
        if rest.endswith(".so"):
            return "chaquopy", "原生 .so"
        if rest.endswith(".imy"):
            return "chaquopy", rest
        return "chaquopy", "其他"
    if DEX_PATTERN.fullmatch(name):
        return "dex", name
    if name.startswith("res/"):
        return "res", "资源"
    if name.startswith("assets/"):
        return "assets", "其他 assets"
    if name in ("AndroidManifest.xml", "resources.arsc"):
        return "manifest", name
    if name.startswith("META-INF/"):
        return "签名", "META-INF"
    return "其他", "其他"


def collect(apk: Path) -> tuple[list[dict], int]:
    rows: list[dict] = []
    with zipfile.ZipFile(apk) as package:
        for info in package.infolist():
            if info.is_dir():
                continue
            category, detail = categorize(info.filename)
            rows.append({
                "name": info.filename,
                "category": category,
                "detail": detail,
                "bytes": info.file_size,
                "compressed": info.compress_size,
            })
    return rows, sum(row["bytes"] for row in rows)


def summarize(rows: list[dict]) -> list[dict]:
    grouped: dict[str, dict[str, dict[str, int]]] = defaultdict(
        lambda: defaultdict(lambda: {"count": 0, "bytes": 0})
    )
    for row in rows:
        bucket = grouped[row["category"]][row["detail"]]
        bucket["count"] += 1
        bucket["bytes"] += row["bytes"]
    result = []
    for category, details in grouped.items():
        items = sorted(
            ({"detail": key, **value} for key, value in details.items()),
            key=lambda item: item["bytes"],
            reverse=True,
        )
        result.append({
            "category": category,
            "bytes": sum(item["bytes"] for item in items),
            "details": items,
        })
    return sorted(result, key=lambda item: item["bytes"], reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--json", type=Path, help="同时把结果写入 JSON")
    parser.add_argument("--top", type=int, default=0, help="额外列出体积最大的 N 个文件")
    args = parser.parse_args()

    if not args.apk.is_file():
        print(f"找不到 APK：{args.apk}", file=sys.stderr)
        return 1

    rows, total = collect(args.apk)
    summary = summarize(rows)

    print(f"\n{args.apk.name}  {human(total)}  ({total} 字节)  {len(rows)} 个条目\n")
    print(f"{'类别':<10}{'大小':>10}{'占比':>8}  细分")
    print("-" * 72)
    for item in summary:
        share = item["bytes"] / total * 100 if total else 0
        details = "、".join(
            f"{detail['detail']} {human(detail['bytes'])}"
            for detail in item["details"][:4]
        )
        print(f"{item['category']:<10}{human(item['bytes']):>10}{share:>7.1f}%  {details}")
        for detail in item["details"][4:]:
            print(f"{'':<10}{human(detail['bytes']):>10}{'':>8}  {detail['detail']}")

    if args.top:
        print(f"\n体积最大的 {args.top} 个文件：")
        for row in sorted(rows, key=lambda item: item["bytes"], reverse=True)[: args.top]:
            share = row["bytes"] / total * 100 if total else 0
            print(f"{human(row['bytes']):>10}{share:>7.1f}%  {row['name']}")

    if args.json:
        payload = {
            "apk": str(args.apk),
            "total_bytes": total,
            "categories": summary,
        }
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        print(f"\n已写入 {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
