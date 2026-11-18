"""把已校验的 release APK 上传到蒲公英，输出安装页与二维码地址。

API Key 只从环境变量 PGYER_API_KEY 读取，不接受命令行参数，避免进入 shell
历史或进程列表，也不写入任何文件。

用法:
  PGYER_API_KEY=... python scripts/upload_pgyer.py \
      artifacts/release/SeeTouch-1.7.1-release.apk --description 1.7.1
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import urllib.error
import urllib.request

UPLOAD_URL = "https://www.pgyer.com/apiv2/app/upload"
INSTALL_URL = "https://www.pgyer.com/{shortcut}"
QRCODE_URL = "https://www.pgyer.com/app/qrcode/{shortcut}"
TIMEOUT_SECONDS = 300


class UploadError(RuntimeError):
    """蒲公英拒绝了上传，或返回了无法解析的响应。"""


def multipart_body(fields: dict[str, str], apk: Path) -> tuple[bytes, str]:
    boundary = "----SeeTouch" + secrets.token_hex(16)
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{apk.name}"\r\n'
        "Content-Type: application/vnd.android.package-archive\r\n\r\n".encode("utf-8")
    )
    chunks.append(apk.read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def upload(apk: Path, api_key: str, description: str) -> dict:
    if not api_key.strip():
        raise UploadError("PGYER_API_KEY is empty")
    body, content_type = multipart_body(
        {"_api_key": api_key, "buildUpdateDescription": description}, apk)
    request = urllib.request.Request(
        UPLOAD_URL, data=body, headers={"Content-Type": content_type}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise UploadError(f"Pgyer upload request failed: {exc}") from exc
    if payload.get("code") != 0:
        raise UploadError(f"Pgyer rejected upload: {payload.get('message') or payload}")
    return payload["data"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--description", default="", help="版本更新说明")
    parser.add_argument("--output", type=Path, help="把结果写入 JSON（不含 API Key）")
    args = parser.parse_args()

    if not args.apk.is_file():
        print(f"找不到 APK：{args.apk}", file=sys.stderr)
        return 1
    key = os.environ.get("PGYER_API_KEY", "")
    try:
        data = upload(args.apk, key, args.description)
    except UploadError as exc:
        print(f"UPLOAD FAILED: {exc}", file=sys.stderr)
        return 1

    shortcut = data.get("buildShortcutUrl") or data.get("buildShortcutUrlAlias") or ""
    result = {
        "apk": args.apk.name,
        "bytes": args.apk.stat().st_size,
        "build_key": data.get("buildKey", ""),
        "version": data.get("buildVersion", ""),
        "build_version_no": data.get("buildVersionNo", ""),
        "shortcut": shortcut,
        "install_url": INSTALL_URL.format(shortcut=shortcut) if shortcut else "",
        "qrcode_url": QRCODE_URL.format(shortcut=shortcut) if shortcut else "",
        "updated_at": data.get("buildUpdated", ""),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
