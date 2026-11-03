"""Conservative text redaction at task, UI and persistence boundaries.

This is not an OCR detector. Credential screens must be blocked by the device
before capture; unknown, unlabelled strings cannot reliably be classified.
"""
from __future__ import annotations

import re
import threading
import logging
import traceback
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

from ..core.action import Action

LABEL = r"(?:支付密码|登录密码|密码|验证码|动态口令|password|passcode|otp|api[_ -]?key|access[_ -]?token)"
LABELLED = re.compile(
    rf'({LABEL}(?:[\s"\']*[:：=是为][\s"\']*|[\s"\']+|(?=[A-Za-z0-9])))([^\s,，。;；"\'<>}}{{]+)', re.I)
KEY = re.compile(r'\b(?:sk-[A-Za-z0-9_-]{12,}|glpat-[A-Za-z0-9_-]{10,})\b')
CREDENTIAL_INPUT = re.compile(r"密码|验证码|口令|凭据|password|passcode|\botp\b", re.I)
SECRET_FIELD = re.compile(rf"(?:{LABEL}|payment_password|verification_code|pin)", re.I)


class CredentialRedactor:
    def __init__(self, initial: str = ""):
        self._known: set[str] = set()
        self._lock = threading.RLock()
        self.text(initial)

    def remember(self, value: str) -> None:
        if value:
            with self._lock:
                self._known.add(value)

    def text(self, value: str) -> str:
        with self._lock:
            return self._text(value)

    def _text(self, value: str) -> str:
        def mask(match):
            secret = match.group(2)
            if secret != "[已隐藏]":
                self._known.add(secret)
            return match.group(1) + "[已隐藏]"
        value = LABELLED.sub(mask, value)
        value = KEY.sub("[已隐藏]", value)
        for secret in sorted(self._known, key=len, reverse=True):
            if secret:
                value = value.replace(secret, "[已隐藏]")
        return value

    def clean(self, value: Any) -> Any:
        # Discover secrets across the entire payload before returning any field:
        # a raw echo may precede the label/key which identifies it as a secret.
        with self._lock:
            self._collect(value)
            return self._clean(value)

    def _collect_secret(self, value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                self._collect_secret(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                self._collect_secret(child)
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            self.remember(str(value))

    def _collect(self, value: Any) -> None:
        if isinstance(value, str):
            self.text(value)
        elif isinstance(value, dict):
            for key, child in value.items():
                if SECRET_FIELD.fullmatch(str(key)):
                    self._collect_secret(child)
                self._collect(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                self._collect(child)

    def _clean(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {k: "[已隐藏]" if SECRET_FIELD.fullmatch(str(k)) and v is not None and
                    not isinstance(v, bool) else self._clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._clean(v) for v in value]
        return value

    @contextmanager
    def logs(self):
        """Mask SDK diagnostics on this worker without changing other tasks' logs."""
        privacy, thread_id = self, threading.get_ident()
        class Redact(logging.Filter):
            def filter(self, record):
                if record.thread == thread_id:
                    record.msg, record.args = privacy.text(record.getMessage()), ()
                    if record.exc_info:
                        record.exc_text = privacy.text("".join(traceback.format_exception(*record.exc_info)))
                        record.exc_info = None
                return True
        active = [logging.getLogger()] + [logger for logger in logging.Logger.manager.loggerDict.values()
                                         if isinstance(logger, logging.Logger)]
        handlers = {handler for logger in active for handler in logger.handlers}
        redaction = Redact()
        for handler in handlers:
            handler.addFilter(redaction)
        try:
            yield
        finally:
            for handler in handlers:
                handler.removeFilter(redaction)

    def output(self, out):
        safe = self.clean({"parameters": out.action.parameters, "raw_output": out.raw_output,
                           "prompt_text": out.prompt_text, "reasoning_content": out.reasoning_content,
                           "screen_summary": out.screen_summary, "action_summary": out.action_summary})
        params = safe.pop("parameters")
        return replace(out, action=Action(out.action.type, params), **safe)


def requires_credential_takeover(out) -> bool:
    if out.action.type != "TYPE":
        return False
    return bool(CREDENTIAL_INPUT.search(" ".join((out.action_summary, out.screen_summary))) or
                any(LABELLED.search(str(v)) or KEY.search(str(v)) for v in out.action.parameters.values()))


def has_explicit_credentials(text: str) -> bool:
    return bool(LABELLED.search(text) or KEY.search(text))


def credential_screen_reason(nodes: list[dict]) -> str | None:
    if any(str(node.get("password", "")).strip().lower() in {"true", "1", "yes"} for node in nodes):
        return "检测到密码输入，请手动完成"
    text = " ".join(str(node.get(key, "")) for node in nodes
                    for key in ("text", "content-desc", "hint")).lower()
    for words, reason in (
        (("支付密码", "payment password", "pay password"), "需要用户输入支付密码"),
        (("验证码", "verification code", "one-time", "验证短信", "otp"), "需要用户完成验证码验证"),
        (("指纹", "面容", "人脸识别", "biometric", "fingerprint", "face id"), "需要用户完成生物识别"),
        (("滑块", "captcha", "slide to verify"), "需要用户完成人机验证"),
        (("请先登录", "登录后继续", "sign in to continue", "log in to continue"), "需要用户完成登录"),
    ):
        if any(word in text for word in words):
            return reason
    editable = any(node.get("editable") == "true" or node.get("class", "").endswith("EditText") for node in nodes)
    if editable and any(word in text for word in ("登录", "登陆", "sign in", "log in")) and (
            any(word in text for word in ("手机号", "用户名", "账号", "邮箱", "email", "username")) or
            not any(word in text for word in ("搜索", "search"))):
        return "需要用户完成登录"
    return None
