"""托管账号端到端：登录 → PKCE 换 token → 额度 → relay 视觉请求 → 额度扣减。

需要 headless 浏览器（可选依赖）：
    pip install playwright && python -m playwright install chromium
运行：
    python e2e/host_login_e2e.py --username <账号> --password <密码>
账号可用 Casdoor 登录页注册；本脚本只验证登录之后的链路。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import urllib.parse
import urllib.request

CLIENT_ID = "fd793a54a9f20e1de081"
REDIRECT = "https://id.gradence.com.cn/cb"
AUTHORIZE = "https://id.gradence.com.cn/login/oauth/authorize"
TOKEN = "https://id.gradence.com.cn/api/login/oauth/access_token"
USAGE = "https://relay.gradence.com.cn/account/usage"
RELAY = "https://relay.gradence.com.cn/v1/chat/completions"
MODEL = "deepseek-flash"


def _post_form(url: str, fields: dict[str, str]) -> dict:
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data, headers={"content-type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode())


def _usage(token: str) -> dict:
    req = urllib.request.Request(USAGE, headers={"authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.loads(response.read().decode())["data"]["plan"]


def _vision(token: str) -> dict:
    red = base64.b64encode(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753"
            "de0000000c4944415408d763f8cfc000000301010018dd8db00000000049454e44ae426082"
        )
    ).decode()
    body = {
        "model": MODEL,
        "max_tokens": 16,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": "这张图是什么颜色？只回答颜色。"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{red}"}},
        ]}],
    }
    req = urllib.request.Request(
        RELAY, data=json.dumps(body).encode(),
        headers={"authorization": f"Bearer {token}", "content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.loads(response.read().decode())


def login(username: str, password: str) -> dict:
    from playwright.sync_api import sync_playwright

    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    url = (
        f"{AUTHORIZE}?client_id={CLIENT_ID}&response_type=code&redirect_uri={urllib.parse.quote(REDIRECT)}"
        f"&scope=openid%20profile%20model%3Ainvoke&state=e2e&code_challenge={challenge}"
        "&code_challenge_method=S256&organization=gradence"
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(url, wait_until="networkidle", timeout=30000)
        page.fill('input[placeholder="Username or email"]', username)
        page.fill("#normal_login_password", password)
        page.click("button:has-text('Sign In')")
        page.wait_for_timeout(6000)
        final = page.url
        browser.close()
    code = urllib.parse.parse_qs(urllib.parse.urlparse(final).query).get("code", [None])[0]
    if not code:
        raise SystemExit(f"登录未返回授权码：{final}")
    return _post_form(TOKEN, {
        "grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code,
        "redirect_uri": REDIRECT, "code_verifier": verifier,
    })


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", default=os.environ.get("ST_E2E_USER", ""))
    parser.add_argument("--password", default=os.environ.get("ST_E2E_PASSWORD", ""))
    args = parser.parse_args(argv)
    if not args.username or not args.password:
        parser.error("需要 --username/--password 或 ST_E2E_USER/ST_E2E_PASSWORD")

    token = login(args.username, args.password)["access_token"]
    claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
    before = _usage(token)
    answer = _vision(token)
    after = _usage(token)
    print(json.dumps({
        "sub": claims.get("sub"),
        "scope": claims.get("scope"),
        "plan_before": before,
        "relay_usage": answer.get("usage"),
        "plan_after": after,
        "charged": after["used_tokens"] - before["used_tokens"],
    }, ensure_ascii=False, indent=2))
    return 0 if after["used_tokens"] > before["used_tokens"] else 1


if __name__ == "__main__":
    sys.exit(main())
