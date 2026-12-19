"""PII belongs in the live task, not in persisted or shared text artifacts."""
import json
import sqlite3
import zipfile

from seetouch.core.action import Action, ActionOutput
from seetouch.core.session import Session
from seetouch.core.task import Task
from seetouch.history import HistoryStore
from seetouch.safety.privacy import CredentialRedactor


PHONE = "13800138000"
EMAIL = "alice@example.com"


def assert_no_contacts(text):
    assert PHONE not in text
    assert EMAIL not in text


def test_contact_redaction_is_storage_only_and_preserves_replay_references():
    redactor = CredentialRedactor()
    output = ActionOutput(Action("TYPE", {"text": f"{PHONE} {EMAIL}"}))
    assert redactor.output(output).action.parameters["text"] == f"{PHONE} {EMAIL}"
    assert redactor.text(f"输入{PHONE}并联系{EMAIL}") == f"输入{PHONE}并联系{EMAIL}"
    safe = redactor.artifact({
        "parameters": output.action.parameters,
        "note": f"电话+86 {PHONE}，邮箱{EMAIL}。",
        "task_id": f"task_{PHONE}", "screenshot": f"runs/{PHONE}/step_001.png",
        "timestamp": 1730000000000, "tokens": 13800138000,
        "reference": "ID13800138000X", "comment": "普通任务123456完成",
        "used_memory_ids": [PHONE], "learned_memory_id": EMAIL,
    })
    assert safe["parameters"]["text"] == "[已隐藏手机号] [已隐藏邮箱]"
    assert PHONE not in safe["note"] and EMAIL not in safe["note"]
    assert safe["task_id"] == f"task_{PHONE}"
    assert safe["screenshot"] == f"runs/{PHONE}/step_001.png"
    assert safe["timestamp"] == 1730000000000 and safe["tokens"] == 13800138000
    assert safe["reference"] == "ID13800138000X"
    assert safe["comment"] == "普通任务123456完成"
    assert safe["used_memory_ids"] == [PHONE] and safe["learned_memory_id"] == EMAIL


def test_session_sqlite_and_every_export_text_scrub_contacts(tmp_path):
    session = Session(Task(f"把手机号{PHONE}和邮箱{EMAIL}填写到联系人", task_id="contact_task"),
                      tmp_path / "runs")
    out = ActionOutput(Action("TYPE", {"text": PHONE}),
                       screen_summary=f"邮箱{EMAIL}", action_summary=f"填写电话{PHONE}")
    recorded = session.record_step(1, out, True)
    assert recorded.action.parameters["text"] == PHONE
    session.record_interaction({"type": "user_answer", "step": 1, "answer": f"联系{EMAIL}"})
    session.set_answer({"answer": f"已填写{PHONE}，邮箱{EMAIL}"}, 1)
    session.mark_completed()
    result = session.summarize()
    assert PHONE in result.instruction and EMAIL in result.answer
    for path in session.dir.glob("*.json*"):
        assert_no_contacts(path.read_text(encoding="utf-8"))
    store = HistoryStore(tmp_path / "runs")
    detail = store.get_detail("contact_task")
    assert_no_contacts(json.dumps(detail, ensure_ascii=False))
    with sqlite3.connect(store.db_path) as db:
        for row in db.execute("SELECT instruction,search_text,data FROM tasks"):
            assert_no_contacts(" ".join(row))
    exported = store.export_task("contact_task", tmp_path / "export")
    assert exported["ok"]
    with zipfile.ZipFile(exported["path"]) as archive:
        for name in ["manifest.json", "summary.json", "trace.jsonl", "interactions.jsonl", "replay.html"]:
            assert_no_contacts(archive.read(name).decode("utf-8"))


def test_existing_legacy_contacts_are_hidden_on_import_and_export(tmp_path):
    folder = tmp_path / "runs" / "legacy_contact"
    folder.mkdir(parents=True)
    summary = {"task_id": "legacy_contact", "instruction": f"联系{EMAIL}",
               "completed": True, "total_steps": 1, "answer": f"电话{PHONE}"}
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    (folder / "trace.jsonl").write_text(json.dumps({
        "step": 1, "action_type": "TYPE", "parameters": {"text": EMAIL},
        "screen_summary": PHONE}) + "\n", encoding="utf-8")
    store = HistoryStore(tmp_path / "runs")
    store.sync_legacy()
    assert_no_contacts(json.dumps(store.get_detail("legacy_contact")))
    exported = store.export_task("legacy_contact", tmp_path / "export")
    assert exported["ok"]
    with zipfile.ZipFile(exported["path"]) as archive:
        for name in archive.namelist():
            assert_no_contacts(archive.read(name).decode("utf-8"))
    # Importing must not silently rewrite the owner's original raw artifacts.
    assert EMAIL in (folder / "summary.json").read_text(encoding="utf-8")
