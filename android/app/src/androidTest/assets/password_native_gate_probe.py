"""Exercise the real TaskController/native dispatch gate without a model service."""
import json
import seetouchapp.task_entry as entry
from seetouch.device.android_native.controller import NativeAndroidController

original_entry = entry.run_task
gate_result = "{}"


def gate_probe(*_):
    global gate_result
    device = NativeAndroidController()
    operations = [device.screenshot, lambda: device.click(500, 500),
                  lambda: device.type_text("must-not-be-entered"),
                  lambda: device.long_press(500, 500),
                  lambda: device.scroll((500, 800), (500, 200)),
                  device.back, device.go_home, lambda: device._start_app("com.android.settings")]
    if native_probe_mode == "home":
        operations = [device.go_home]
    blocked = 0
    for operation in operations:
        try:
            operation()
        except Exception:
            blocked += 1
    gate_result = json.dumps({"blocked": blocked, "allowed": len(operations) - blocked})
    return json.dumps({"status": "aborted", "aborted_reason": "fixture_finished", "total_steps": 0})


entry.run_task = gate_probe
