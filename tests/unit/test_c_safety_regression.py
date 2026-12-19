"""Member C regressions: dispatch decisions, one-shot human input and privacy."""
import json
import threading
import time
from unittest.mock import Mock

import pytest
from PIL import Image

from seetouch.core.action import Action, ActionOutput
from seetouch.core.control import ExecutionControl
from seetouch.core.runner import Runner
from seetouch.core.session import Session
from seetouch.core.task import Task
from seetouch.debugger.interaction import HumanInteraction
from seetouch.safety.guard import Guard
from seetouch.safety.privacy import CredentialRedactor, credential_screen_reason


@pytest.mark.parametrize("action,summary", [("BACK", "返回支付页面"), ("CLICK", "点击搜索框"),
    ("SCROLL", "浏览订单"), ("ANSWER", "支付方式介绍"), ("COMPLETE", "完成")])
def test_payment_elsewhere_does_not_make_unrelated_action_sensitive(action, summary):
    out = ActionOutput(Action(action, {"point": [100, 100]}), screen_summary="此页有支付按钮",
                       action_summary=summary)
    assert not Guard().needs_confirmation(Task("下单"), out,
        ui_context='- text="支付" center=[900,900] flags=click')


def make_runner(tmp_path, outputs, *, guard=None, interaction=None, control=None):
    device = Mock()
    device.screenshot.side_effect = lambda: Image.new("RGB", (100, 200), "white")
    device.takeover_reason.return_value = None
    iterator = iter(outputs)
    model = Mock(predict=Mock(side_effect=lambda *_: next(iterator)))
    return Runner(device, model, guard=guard, runs_dir=tmp_path, interaction=interaction,
                  control=control, action_settle_seconds=0), device, model


def test_two_sensitive_actions_require_two_distinct_decisions(tmp_path):
    replies = iter([{"approved": True}, {"approved": False}])
    confirm = Mock(side_effect=lambda _: next(replies))
    outputs = [ActionOutput(Action("CLICK", {"point": [500, 200]}), action_summary="发送消息", risk="high") for _ in range(2)]
    runner, device, _ = make_runner(tmp_path, outputs, guard=Guard(request_fn=confirm))
    result = runner.run(Task("跟张三说明天开会"))
    assert not result.completed and result.aborted_reason == "user_denied"
    assert confirm.call_count == 2 and device.click.call_count == 1


def test_changed_ui_invalidates_approval_and_forces_new_observation(tmp_path):
    runner, device, model = make_runner(tmp_path, [
        ActionOutput(Action("CLICK", {"point": [500, 500]}), action_summary="发送消息", risk="high"),
        ActionOutput(Action("COMPLETE"))], guard=Guard(request_fn=lambda _: {"approved": True}))
    device.ui_context.side_effect = ["old target", "changed target", "changed target"]
    result = runner.run(Task("处理一下"))
    assert result.completed and model.predict.call_count == 2
    device.click.assert_not_called()
    events = (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8")
    assert "confirmation_invalidated" in events


def test_task_credentials_never_reach_model_trace_or_logs(tmp_path, caplog):
    interaction = Mock(return_value={"status": "resumed"})
    runner, device, model = make_runner(tmp_path, [ActionOutput(Action("COMPLETE"))], interaction=interaction)
    def require_manual_before_capture(request):
        device.screenshot.assert_not_called()
        assert request["type"] == "TAKE_OVER"
        return {"status": "resumed"}
    interaction.side_effect = require_manual_before_capture
    with caplog.at_level("INFO"):
        runner.run(Task("登录密码=Secret-Example，验证码=765432"))
    texts = [str(model.predict.call_args), caplog.text]
    texts.extend(p.read_text(encoding="utf-8") for p in runner.session.dir.glob("*.json*"))
    assert all("Secret-Example" not in text and "765432" not in text for text in texts)


def test_credential_type_is_replaced_with_takeover_without_device_input(tmp_path):
    out = ActionOutput(Action("TYPE", {"text": "Pass123"}), action_summary="输入密码 Pass123",
                       raw_output="secret Pass123")
    interact = Mock(return_value={"status": "resumed"})
    runner, device, _ = make_runner(tmp_path, [out], interaction=interact)
    runner.start(Task("完成登录"))
    result = runner.step()
    assert result.action.type == "TAKE_OVER"
    device.type_text.assert_not_called()
    assert interact.call_args.args[0]["type"] == "TAKE_OVER"
    for path in runner.session.dir.glob("*.json*"):
        assert "Pass123" not in path.read_text(encoding="utf-8")


def test_repeated_takeover_of_same_screen_stops_instead_of_looping(tmp_path):
    """同一块敏感界面反复出现时必须终止,否则会无限"继续→重观察"并写爆历史库。"""
    interact = Mock(return_value={"status": "resumed"})
    runner, device, _ = make_runner(tmp_path, [ActionOutput(Action("WAIT"))], interaction=interact)
    device.takeover_reason.return_value = "检测到密码输入框"
    result = runner.run(Task("查看页面"))
    assert result.terminal_reason == "screen_safety_unresolved"
    assert interact.call_count == runner.max_takeovers_per_step
    events = (runner.session.dir / "interactions.jsonl").read_text(encoding="utf-8")
    assert "takeover_unresolved" in events


def test_persistence_redacts_nested_events_and_bare_echoes(tmp_path):
    session = Session(Task("密码=TestSecret"), tmp_path)
    session.record_interaction({"type": "user_answer", "answer": "验证码:654321", "nested": ["TestSecret"]})
    session.record_interaction({"type": "held_decision", "raw_output": "TestSecret 654321"})
    session.mark_completed()
    session.summarize()
    for path in session.dir.glob("*.json*"):
        text = path.read_text(encoding="utf-8")
        assert "TestSecret" not in text and "654321" not in text
        for line in text.splitlines() if path.suffix == ".jsonl" else [text]:
            json.loads(line)


def test_structured_credential_fields_redact_earlier_echoes_without_changing_metrics():
    privacy = CredentialRedactor()
    safe = privacy.clean({"echo": "FieldSecret 654321", "step": 654321,
                          "nested": {"password": "FieldSecret", "otp": 654321, "is_password": True}})
    assert "FieldSecret" not in json.dumps(safe)
    assert safe["nested"]["password"] == "[已隐藏]"
    assert safe["nested"]["otp"] == "[已隐藏]"
    assert safe["echo"] == "[已隐藏] [已隐藏]" and safe["step"] == 654321
    assert safe["nested"]["is_password"] is True


def test_redaction_is_independent_of_field_order():
    safe = CredentialRedactor().clean({"raw_output": "LaterSecret", "note": "密码=LaterSecret"})
    assert safe["raw_output"] == "[已隐藏]"


def test_settings_label_and_short_credential_leave_checkpoint_addressable(tmp_path):
    session = Session(Task("查看 Android 版本"), tmp_path)
    label = "Passwords & accounts"
    assert session.privacy.text(label) == label
    assert session.privacy.text("task_settings") == "task_settings"
    session.privacy.text("password=s")
    assert session.privacy.text("s") == "[已隐藏]"
    assert session.checkpoint("PAUSED", "s")
    checkpoint = json.loads((session.dir / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["task_id"] == session.task.task_id
    assert checkpoint["status"] == "PAUSED" and checkpoint["reason"] == "[已隐藏]"


def test_output_collects_all_fields_before_exposing_raw_text():
    out = ActionOutput(Action("WAIT"), raw_output="PromptSecret", prompt_text="password: PromptSecret")
    assert CredentialRedactor().output(out).raw_output == "[已隐藏]"


def test_concurrent_events_are_complete_json_lines(tmp_path):
    session = Session(Task("处理任务"), tmp_path)
    workers = [threading.Thread(target=lambda n=n: [session.record_interaction({"type": "paused", "n": n, "i": i})
                for i in range(20)]) for n in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(2)
        assert not worker.is_alive()
    records = [json.loads(line) for line in (session.dir / "interactions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len({(record["n"], record["i"]) for record in records}) == 80


def test_worker_sdk_logs_are_redacted_including_exception(caplog):
    import logging
    privacy = CredentialRedactor("密码=LogSecret")
    with caplog.at_level(logging.INFO), privacy.logs():
        logging.getLogger("fake.sdk").info("echo %s", "LogSecret")
        try:
            raise ValueError("password=TraceSecret")
        except ValueError:
            logging.getLogger("fake.sdk").exception("failure")
    assert "LogSecret" not in caplog.text and "TraceSecret" not in caplog.text


@pytest.mark.parametrize("node", [{"password": "true"}, {"text": "输入验证码"},
    {"text": "请使用指纹验证身份"}, {"text": "请先登录"}, {"text": "slide to verify"},
    {"text": "登录", "class": "android.widget.EditText"}])
def test_device_credential_detection_returns_no_field_values(node):
    assert credential_screen_reason([node])


def test_browsing_is_not_credential_screen():
    assert credential_screen_reason([{"text": "搜索教程", "class": "android.widget.EditText"}]) is None
    assert CredentialRedactor().text("任务 123456 完成") == "任务 123456 完成"


def test_qr_login_requires_takeover_before_any_input():
    code = {"content-desc": "二维码"}
    for alternative in ("其他方式登录", "其他登录方式", "切换登录方式"):
        assert credential_screen_reason([code, {"text": alternative}]) == "需要用户完成登录"
    assert credential_screen_reason([{"text": "扫码登录", "hint": "其他登录方式"}]) == "需要用户完成登录"
    for prompt in ("请扫码登录", "请使用手机淘宝扫描二维码登录。"):
        assert credential_screen_reason([{"text": prompt}]) == "需要用户完成登录"
    assert credential_screen_reason([code, {"text": "其他方式登录"}, {"password": "true"}]) == "检测到密码输入，请手动完成"


def test_ordinary_qr_code_login_links_and_articles_do_not_trigger_takeover():
    for labels in (("二维码",), ("二维码", "登录"), ("扫码登录",),
                   ("如何扫码登录", "其他登录方式"), ("二维码", "切换登录方式教程"), ("请扫码登录的常见问题",)):
        assert credential_screen_reason([{"text": label} for label in labels]) is None


@pytest.mark.parametrize("label", ["生物识别和密码", "指纹解锁", "面容识别", "使用指纹验证设置",
    "开启指纹验证", "Fingerprint unlock", "Face ID & Passcode", "Use fingerprint to verify settings"])
def test_biometric_settings_menu_does_not_request_takeover(label):
    nodes = [{"text": "声音和振动"}, {"text": label}, {"text": "取消"}]
    assert credential_screen_reason(nodes) is None


@pytest.mark.parametrize("field,prompt", [
    ("text", "请使用指纹验证身份。"), ("content-desc", "请完成人脸验证"),
    ("text", "请将手指放在指纹传感器上"), ("text", "请将面部对准摄像头"),
    ("hint", "Use your fingerprint to verify your identity."),
    ("text", "Touch the fingerprint sensor"), ("text", "Verify your identity with Face ID"),
])
def test_biometric_challenge_requests_takeover(field, prompt):
    nodes = [{"text": "生物识别和密码"}, {field: prompt}]
    assert credential_screen_reason(nodes) == "需要用户完成生物识别"


def test_biometric_challenge_cannot_be_constructed_from_unrelated_labels():
    assert credential_screen_reason([{"text": "请使用"}, {"text": "指纹验证身份"}]) is None
    assert credential_screen_reason([{"text": "请使用", "hint": "指纹验证身份"}]) is None


def start_interaction(kind="CONFIRM", **kwargs):
    control = ExecutionControl()
    emitted, results = [], []
    ready = threading.Event()
    def emit(data):
        emitted.append(data)
        if not data.get("closed"):
            ready.set()
    human = HumanInteraction(control, emit, "owner", **kwargs)
    worker = threading.Thread(target=lambda: results.append(human.request({"type": kind, "question": "选什么？"})), daemon=True)
    worker.start()
    assert ready.wait(1)
    return human, control, emitted, results, worker


def test_confirmation_owner_id_boolean_and_single_consumption():
    human, _, _, results, worker = start_interaction()
    try:
        reply = {"id": human.pending["id"], "approved": True}
        assert not human.respond("other", reply)
        assert not human.respond("owner", {**reply, "id": "previous"})
        assert not human.respond("owner", {**reply, "approved": "true"})
        assert human.respond("owner", reply)
        assert not human.respond("owner", reply)
        worker.join(1)
        assert results[0]["approved"] is True
    finally:
        human.cancel()
        worker.join(1)


def test_confirmation_timeout_denies_without_human_input():
    human, _, _, results, worker = start_interaction(confirmation_timeout=0.03)
    worker.join(1)
    assert not worker.is_alive() and results[0]["choice"] == "timeout"
    assert not human.respond("owner", {"id": "old", "approved": True})


@pytest.mark.parametrize("stop", [False, True])
def test_pause_or_stop_invalidates_pending_confirmation(stop):
    human, control, _, results, worker = start_interaction()
    reply = {"id": human.pending["id"], "approved": True}
    control.set_mode("stopped" if stop else "paused")
    human.cancel(stopped=stop)
    worker.join(1)
    assert not results[0]["approved"]
    assert not human.respond("owner", reply)


def test_question_timeout_pauses_then_answer_resumes_original_wait():
    human, control, _, results, worker = start_interaction("ASK_USER", question_timeout=0.02)
    try:
        deadline = time.monotonic() + 1
        while control.snapshot()[0] != "paused":
            assert time.monotonic() < deadline
            time.sleep(0.005)
        assert worker.is_alive()
        assert human.respond("owner", {"id": human.pending["id"], "answer": "选 A"})
        worker.join(1)
        assert control.snapshot()[0] == "running" and results[0]["answer"] == "选 A"
    finally:
        human.cancel()
        worker.join(1)


def test_takeover_requires_explicit_resume_and_stopped_reply_cannot_resume():
    human, control, _, results, worker = start_interaction("TAKE_OVER")
    reply = {"id": human.pending["id"], "resume": True}
    assert control.snapshot()[0] == "takeover"
    assert not human.respond("owner", {"id": reply["id"], "approved": True})
    human.cancel()
    worker.join(1)
    assert results[0]["status"] == "stopped"
    assert not human.respond("owner", reply)


def test_explicit_pause_of_question_survives_timeout_and_answer():
    human, control, emitted, results, worker = start_interaction("ASK_USER", question_timeout=0.03)
    try:
        control.set_mode("paused")
        human.cancel(stopped=False)
        deadline = time.monotonic() + 1
        while not any(event.get("timed_out") for event in emitted):
            assert time.monotonic() < deadline
            time.sleep(0.005)
        assert human.respond("owner", {"id": human.pending["id"], "answer": "A"})
        worker.join(1)
        assert results[0]["status"] == "answered" and control.snapshot()[0] == "paused"
    finally:
        human.cancel()
        worker.join(1)
