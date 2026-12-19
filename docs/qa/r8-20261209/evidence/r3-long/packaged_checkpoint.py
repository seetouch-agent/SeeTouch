"""Exercise the candidate's compiled engine against the Settings label from step 17."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

build = Path(sys.argv[1]).resolve()
apk = build / "outputs/apk/debug/app-debug.apk"
sha = hashlib.sha256(apk.read_bytes()).hexdigest()
assert sha == json.loads((build / "verification.json").read_text(encoding="utf-8-sig"))["application"]["sha256"]
with tempfile.TemporaryDirectory() as tmp:
    archive = Path(tmp) / "app.zip"
    with ZipFile(apk) as zip_file:
        archive.write_bytes(zip_file.read("assets/chaquopy/app.imy"))
    sys.path.insert(0, str(archive))
    from seetouch.core.action import Action
    from seetouch.core.session import Session
    from seetouch.core.task import Task
    from seetouch.safety import privacy
    assert str(archive) in privacy.__file__ and str(archive) in sys.modules[Session.__module__].__file__
    session = Session(Task("Check the Settings submenu"), Path(tmp) / "runs")
    assert session.privacy.text("Passwords & accounts") == "Passwords & accounts"
    assert session.privacy.text("Settings") == "Settings"
    session.dispatch_started(Action("SCROLL"))
    assert session.dispatch_finished() and not session.checkpoint_failed
    session.privacy.text("password=s")
    assert session.checkpoint("PAUSED", "s")
    saved = json.loads((session.dir / "checkpoint.json").read_text(encoding="utf-8"))
    assert saved["task_id"] == session.task.task_id and saved["reason"] == "[已隐藏]"
    assert saved["status"] == "PAUSED"
    session.close_history()
receipt = {"apk_sha256": sha, "settings_label": "preserved", "dispatch_checkpoint": "saved",
           "single_character_secret": "masked", "task_id": "preserved"}
(build / "checkpoint-label.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
print(json.dumps(receipt))
