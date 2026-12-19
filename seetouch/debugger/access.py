"""Process-local, single-use bootstrap and expiring browser authorization."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit


def parse_origins(values: list[str]) -> list[str]:
    result = []
    for value in values:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.netloc
                or parsed.username or parsed.password or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment or "*" in value):
            raise ValueError("CORS origins must be explicit http(s) origins")
        result.append(f"{parsed.scheme}://{parsed.netloc}")
    return result


class DebuggerAccess:
    def __init__(self, audit_path: Path, *, token: str | None = None,
                 bootstrap_ttl: float = 600, session_ttl: float = 28800):
        self.bootstrap_token = token or secrets.token_urlsafe(32)
        self._digest = hashlib.sha256(self.bootstrap_token.encode()).digest()
        self._expires = time.monotonic() + bootstrap_ttl
        self._used = False
        self._ttl = session_ttl
        self._sessions: dict[str, float] = {}
        self._lock = threading.RLock()
        self.audit_path = audit_path

    def audit(self, event: str, allowed: bool, authorization_id: str | None = None):
        # Never accept arbitrary payloads, URLs, cookies, SIDs or token values here.
        entry = {"type": "debugger_access", "event": event, "allowed": allowed,
                 "at": time.time(), "authorization_id": authorization_id}
        with self._lock:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry) + "\n")

    def exchange(self, token: object) -> str | None:
        with self._lock:
            valid = (isinstance(token, str) and len(token) <= 512 and not self._used
                     and time.monotonic() < self._expires
                     and hmac.compare_digest(hashlib.sha256(token.encode()).digest(), self._digest))
            identifier = secrets.token_hex(16) if valid else None
            self.audit("bootstrap", bool(valid), identifier)
            if valid:
                self._used = True
                self.bootstrap_token = ""  # no reusable credential retained after exchange
                self._sessions[identifier] = time.monotonic() + self._ttl
            return identifier

    def valid(self, identifier: object) -> bool:
        with self._lock:
            return isinstance(identifier, str) and time.monotonic() < self._sessions.get(identifier, 0)

    def remaining(self, identifier: str) -> float:
        with self._lock:
            return max(0, self._sessions.get(identifier, 0) - time.monotonic())
