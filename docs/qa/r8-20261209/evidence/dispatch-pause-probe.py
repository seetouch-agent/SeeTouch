"""Controlled recovery-loop comparison, using the delivered APK's Python code."""
import hashlib
import json
import runpy
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

area = Path(__file__).resolve().parents[1]
apk = next((area.parents[1] / "团队项目/SeeTouch/演示/真机测试/安装包").glob("*qa.90.99-debug.apk"))
receipt = {"apk_sha256": hashlib.sha256(apk.read_bytes()).hexdigest(), "cases": {}}
assert receipt["apk_sha256"] == "e086c24606f44dfc069ca4034e6ca35baba9bace6bd2f90447a51881915885a2"
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    payload = root / "app.zip"
    with ZipFile(apk) as z:
        payload.write_bytes(z.read("assets/chaquopy/app.imy"))
    sys.path.insert(0, str(payload))
    suite = runpy.run_path(str(area / "inputs/combined/tests/unit/test_recovery.py"))
    from seetouch.device.android_native.controller import NativeAndroidController
    assert str(payload) in NativeAndroidController.type_text.__code__.co_filename or str(payload) in sys.modules[NativeAndroidController.__module__].__file__
    for name, predictions in (("repeat_type", ["TYPE","TYPE","COMPLETE"]), ("change_action", ["TYPE","COMPLETE"])):
        class Bridge:
            calls = 0
            def typeText(self, text):
                self.calls += 1
                return False  # e.g. no focused field, before any Android text write
            def screenSafety(self):
                return ["clear", ""]
        bridge = Bridge()
        native = object.__new__(NativeAndroidController)
        native._b = bridge
        device = suite["Device"]()
        device.type_text = native.type_text
        model = suite["Model"]([suite["output"](a, **({"text":"demo"} if a=="TYPE" else {})) for a in predictions])
        pauses = []
        result = suite["runner"](root / name, device, model, pauses).run(suite["Task"]("test"))
        case = {"model_predictions":len(model.histories),"bridge_type_calls":bridge.calls,
                "captures":device.captures,"completed":result.completed,"pause_count":len(pauses),
                "cards":[{"category":p["category"],"reason":p["reason"],"dispatch_unknown":p["dispatch_unknown"]} for p in pauses]}
        assert result.completed and len(pauses)==predictions.count("TYPE") and all(p["dispatch_unknown"] for p in pauses)
        receipt["cases"][name]=case
print(json.dumps(receipt, ensure_ascii=False, indent=2))
Path(__file__).with_suffix(".json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
