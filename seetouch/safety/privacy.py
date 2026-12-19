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

CN_LABEL = r"(?:支付密码|登录密码|密码|验证码|动态口令)"
EN_LABEL = r"(?:password|passcode|otp|api[_ -]?key|access[_ -]?token)"
LABEL = rf"(?:{CN_LABEL}|{EN_LABEL})"
LABELLED = re.compile(
    rf'((?:{CN_LABEL}|(?<![A-Za-z]){EN_LABEL}(?![A-Za-z]))'
    r'(?:[\s"\x27]*[:：=是为][\s"\x27]*|\s+is\s+|[\s"\x27]+|(?=[A-Za-z0-9])))'
    r'([^\s,，。;；"\x27<>{}]+)', re.I)
KEY = re.compile(r'\b(?:sk-[A-Za-z0-9_-]{12,}|glpat-[A-Za-z0-9_-]{10,})\b')
CREDENTIAL_INPUT = re.compile(r"密码|验证码|口令|凭据|password|passcode|\botp\b", re.I)
SECRET_FIELD = re.compile(rf"(?:{LABEL}|payment_password|verification_code|pin)", re.I)
EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+"
    r"(?![A-Za-z0-9_-])")
MOBILE = re.compile(r"(?<![A-Za-z0-9_])(?:\+?86[ -]?)?1[3-9][0-9]{9}(?![A-Za-z0-9_])")
# Keep references usable for replay, imports and deletion. These are structural
# identifiers/paths, not the user-facing text fields being scrubbed here.
_ARTIFACT_REFERENCES = frozenset({
    "task_id", "event_id", "screenshot", "path", "source_screenshot",
    "answer_screenshot", "runs_dir", "db_path",
    "memory_id", "used_memory_ids", "learned_memory_id",
})


def _personal_text(value: Any) -> Any:
    if isinstance(value, str):
        return MOBILE.sub("[已隐藏手机号]", EMAIL.sub("[已隐藏邮箱]", value))
    if isinstance(value, dict):
        return {key: child if str(key) in _ARTIFACT_REFERENCES else _personal_text(child)
                for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_personal_text(child) for child in value]
    return value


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

    def artifact(self, value: Any) -> Any:
        """Scrub phone/email text at storage boundaries without changing actions.

        Runtime text/output still needs the original contact data for legitimate
        tasks. Do not use artifact() for prompts or before device dispatch.
        Images, arbitrary names/addresses and pre-existing raw files are outside
        this text-only policy.
        """
        return _personal_text(self.clean(value))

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


# Match complete challenge labels, never a substring of a feature/menu label.
# Keep aligned with Android's SensitiveScreenDetector.
_BIOMETRIC_METHOD = r"(?:指纹|面容(?:识别)?|人脸(?:识别)?|生物识别)"
_BIOMETRIC_PROMPTS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"请(?:使用|通过){_BIOMETRIC_METHOD}(?:进行)?(?:身份验证|验证(?:身份)?|认证(?:身份)?|解锁)",
    rf"请(?:完成|进行){_BIOMETRIC_METHOD}(?:身份)?(?:验证|认证)",
    r"请(?:验证|确认)(?:您的?)?(?:指纹|面容|人脸)",
    r"(?:请)?(?:将|把)手指(?:放在|放到|放于)(?:屏幕上的?)?指纹(?:识别区(?:域)?|传感器)(?:上)?",
    r"(?:请)?(?:将|把)(?:面部|人脸)对准(?:前置)?摄像头",
    r"(?:please )?(?:use (?:your )?(?:fingerprint|face id|face recognition|biometrics) to (?:verify(?: your identity)?|authenticate|unlock)|verify your identity (?:with|using) (?:your )?(?:fingerprint|face id|face recognition|biometrics))",
    r"(?:please )?(?:touch (?:the |your )?fingerprint sensor|place your finger on (?:the )?(?:fingerprint )?sensor|look at (?:the|your) (?:screen|camera) to (?:verify your identity|unlock))",
))
_CREDENTIAL_LABEL_FIELDS = ("text", "content-desc", "hint")
_QR_LABELS = {"二维码", "登录二维码", "二维码登录", "扫码登录", "扫一扫登录", "扫描二维码登录"}
_LOGIN_ALTERNATIVES = {"其他方式登录", "其他登录方式", "切换登录方式"}
_QR_INSTRUCTION = re.compile(
    r"(?:请|(?:请)?(?:使用|用|打开)(?:手机淘宝|淘宝(?:App|客户端)?|手机|微信|支付宝)[，, ]?)"
    r"(?:扫码|扫一扫|扫描(?:下方|上方|此|该)?二维码)(?:以|完成)?登录", re.IGNORECASE)


def _is_qr_login_screen(labels: list[str]) -> bool:
    # Ordinary product/share codes need a separate login control to qualify.
    normalized = {label.strip().rstrip(".!。！") for label in labels}
    return (bool(normalized & _QR_LABELS and normalized & _LOGIN_ALTERNATIVES) or
            any(_QR_INSTRUCTION.fullmatch(label) for label in normalized))


def _is_biometric_prompt(label: str) -> bool:
    normalized = " ".join(label.split()).rstrip(".!。！")
    return any(pattern.fullmatch(normalized) for pattern in _BIOMETRIC_PROMPTS)


def credential_screen_reason(nodes: list[dict]) -> str | None:
    if any(str(node.get("password", "")).strip().lower() in {"true", "1", "yes"} for node in nodes):
        return "检测到密码输入，请手动完成"
    labels = [str(node.get(key, "")) for node in nodes for key in _CREDENTIAL_LABEL_FIELDS]
    text = " ".join(labels).lower()
    for words, reason in (
        (("支付密码", "payment password", "pay password"), "需要用户输入支付密码"),
        (("验证码", "verification code", "one-time", "验证短信", "otp"), "需要用户完成验证码验证"),
    ):
        if any(word in text for word in words):
            return reason
    if any(_is_biometric_prompt(label) for label in labels):
        return "需要用户完成生物识别"
    for words, reason in (
        (("滑块", "captcha", "slide to verify"), "需要用户完成人机验证"),
        (("请先登录", "登录后继续", "sign in to continue", "log in to continue"), "需要用户完成登录"),
    ):
        if any(word in text for word in words):
            return reason
    if _is_qr_login_screen(labels):
        return "需要用户完成登录"
    editable = any(node.get("editable") == "true" or node.get("class", "").endswith("EditText") for node in nodes)
    if editable and any(word in text for word in ("登录", "登陆", "sign in", "log in")) and (
            any(word in text for word in ("手机号", "用户名", "账号", "邮箱", "email", "username")) or
            not any(word in text for word in ("搜索", "search"))):
        return "需要用户完成登录"
    return None
