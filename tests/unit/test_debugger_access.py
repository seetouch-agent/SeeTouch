"""#22 access gates. No real device, model, browser or credentials."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from seetouch.config import AppSettings
from seetouch.debugger.app import create_app
from seetouch.debugger.access import DebuggerAccess


TOKEN = "Synthetic-bootstrap-secret-22-not-a-real-token"


def server(tmp_path, **kwargs):
    return create_app(AppSettings(None, tmp_path, 45, "INFO"), access_token=TOKEN, **kwargs)


def authenticate(app):
    http = app.test_client()
    assert http.post("/api/auth", json={"token": TOKEN}).status_code == 200
    return http


@pytest.mark.parametrize("path", ["/", "/api/status", "/static/app.js", "/static/interaction.js",
                                  "/socket.io/?EIO=4&transport=polling"])
def test_unauthenticated_http_is_401(tmp_path, path):
    app, _ = server(tmp_path)
    assert app.test_client().get(path).status_code == 401


def test_single_use_and_http_session(tmp_path):
    app, _ = server(tmp_path)
    http = app.test_client()
    assert http.post("/api/auth", json={"token": "wrong"}).status_code == 401
    exchange = http.post("/api/auth", json={"token": TOKEN})
    assert exchange.status_code == 200
    assert "HttpOnly" in exchange.headers["Set-Cookie"]
    assert "SameSite=Strict" in exchange.headers["Set-Cookie"]
    assert http.get("/").status_code == 200
    assert http.get("/api/status").json == {"state": "idle"}
    assert http.post("/api/auth", json={"token": TOKEN}).status_code == 401
    assert app.test_client().get("/").status_code == 401
    assert TOKEN.encode() not in http.get("/").data


def test_bootstrap_race_allows_exactly_one_exchange(tmp_path):
    access = DebuggerAccess(tmp_path / "interactions.jsonl", token=TOKEN)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(access.exchange, [TOKEN] * 5))
    assert sum(result is not None for result in results) == 1


def test_expiration_and_restart_reject_old_session(tmp_path, monkeypatch):
    app, socket = server(tmp_path)
    http = authenticate(app)
    client = socket.test_client(app, flask_test_client=http)
    assert client.is_connected()
    now = time.monotonic()
    monkeypatch.setattr("seetouch.debugger.access.time.monotonic", lambda: now + 30000)
    assert http.get("/api/status").status_code == 401
    client.emit("start", {"instruction": "must not run"})
    assert any(m["name"] == "error" for m in client.get_received())
    client.disconnect()
    restarted, _ = server(tmp_path)
    cookie = http.get_cookie("session")
    other = restarted.test_client()
    other.set_cookie("session", cookie.value)
    assert other.get("/api/status").status_code == 401
    expired = DebuggerAccess(tmp_path / "expired.jsonl", token=TOKEN, bootstrap_ttl=-1)
    assert expired.exchange(TOKEN) is None


def test_socket_auth_and_origins(tmp_path):
    app, socket = server(tmp_path, allowed_origins=["https://trusted.example"])
    assert not socket.test_client(app).is_connected()
    http = authenticate(app)
    assert http.get("/api/status", headers={"Origin": "https://evil.example"}).status_code == 403
    response = http.get("/api/status", headers={"Origin": "https://trusted.example"})
    assert response.headers["Access-Control-Allow-Origin"] == "https://trusted.example"
    preflight = app.test_client().options("/api/auth", headers={"Origin": "https://trusted.example"})
    assert preflight.status_code == 204
    assert not socket.test_client(app, flask_test_client=http, headers={"Origin": "https://evil.example"}).is_connected()
    for origin in ["http://localhost", "https://trusted.example"]:
        client = socket.test_client(app, flask_test_client=http, headers={"Origin": origin})
        assert client.is_connected()
        client.disconnect()
    assert http.get("/socket.io/?EIO=4&transport=polling", headers={"Origin": "https://evil.example"}).status_code == 403


@pytest.mark.parametrize("origin", ["*", "null", "https://ok.example/path", "https://x:y@ok.example", "https://ok.example?token=x"])
def test_invalid_origin_config_is_rejected(tmp_path, origin):
    with pytest.raises(ValueError):
        server(tmp_path, allowed_origins=[origin])


def test_bootstrap_origin_and_invalid_payloads_do_not_authenticate(tmp_path):
    app, _ = server(tmp_path)
    http = app.test_client()
    assert http.post("/api/auth", json={"token": TOKEN}, headers={"Origin": "https://evil.example"}).status_code == 403
    for payload in [None, [], {"token": True}, {"token": TOKEN + "x"}]:
        assert http.post("/api/auth", json=payload).status_code == 401
    assert http.get("/api/status?token=" + TOKEN).status_code == 401
    assert http.post("/api/auth", json={"token": TOKEN}).status_code == 200


def test_transport_polling_authenticated_and_no_secret_in_audit(tmp_path, caplog):
    app, socket = server(tmp_path)
    http = authenticate(app)
    response = http.get("/socket.io/?EIO=4&transport=polling")
    assert response.status_code == 200 and response.data.startswith(b"0")
    client = socket.test_client(app, flask_test_client=http)
    client.emit("get_history")
    client.disconnect()
    events = (tmp_path / "debugger-access/interactions.jsonl").read_text("utf-8")
    assert TOKEN not in events + caplog.text
    assert TOKEN[:10] not in events + caplog.text
    assert any(e["event"] == "bootstrap" and e["allowed"] for e in map(json.loads, events.splitlines()))


def test_unauthorized_attempts_do_not_initialize_device_or_model(tmp_path, monkeypatch):
    device, model = Mock(), Mock()
    monkeypatch.setattr("seetouch.debugger.app.AndroidController", device)
    monkeypatch.setattr("seetouch.debugger.app.create_reasoner", model)
    app, socket = server(tmp_path)
    assert not socket.test_client(app).is_connected()
    app.test_client().get("/")
    device.assert_not_called()
    model.assert_not_called()
