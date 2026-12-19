"""蒲公英上传脚本的请求体与错误处理回归。"""
import importlib.util
import io
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "upload_pgyer", Path(__file__).resolve().parents[2] / "scripts/upload_pgyer.py")
upload_pgyer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upload_pgyer)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_multipart_body_carries_fields_and_apk(tmp_path):
    apk = tmp_path / "SeeTouch-1.7.1-release.apk"
    apk.write_bytes(b"PK\x03\x04payload")
    body, content_type = upload_pgyer.multipart_body(
        {"_api_key": "k", "buildUpdateDescription": "1.7.1"}, apk)
    boundary = content_type.split("boundary=", 1)[1]
    assert content_type.startswith("multipart/form-data; boundary=")
    assert b'name="_api_key"\r\n\r\nk\r\n' in body
    assert b'filename="SeeTouch-1.7.1-release.apk"' in body
    assert b"PK\x03\x04payload" in body
    assert body.rstrip().endswith(f"--{boundary}--".encode())


def test_upload_rejects_empty_api_key(tmp_path):
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"x")
    with pytest.raises(upload_pgyer.UploadError, match="empty"):
        upload_pgyer.upload(apk, "  ", "")


def test_upload_surfaces_platform_error(tmp_path, monkeypatch):
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"x")
    monkeypatch.setattr(upload_pgyer.urllib.request, "urlopen",
                        lambda *args, **kwargs: FakeResponse(
                            json.dumps({"code": 1001, "message": "bad key"}).encode()))
    with pytest.raises(upload_pgyer.UploadError, match="bad key"):
        upload_pgyer.upload(apk, "k", "")


def test_upload_returns_install_and_qrcode_urls(tmp_path, monkeypatch):
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"x")
    payload = {"code": 0, "data": {"buildKey": "bk", "buildVersion": "1.7.1",
                                   "buildShortcutUrl": "seetouch"}}
    monkeypatch.setattr(upload_pgyer.urllib.request, "urlopen",
                        lambda *args, **kwargs: FakeResponse(json.dumps(payload).encode()))
    data = upload_pgyer.upload(apk, "k", "1.7.1")
    assert data["buildShortcutUrl"] == "seetouch"
    assert upload_pgyer.INSTALL_URL.format(shortcut="seetouch") == "https://www.pgyer.com/seetouch"
