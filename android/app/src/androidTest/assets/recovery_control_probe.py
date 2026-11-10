"""Hold the real Kotlin control owner open without network/model calls or device actions."""
import json
import time
import seetouchapp.task_entry as recovery_entry

original_recovery_entry = recovery_entry.run_task
recovery_probe_entered = False


def recovery_hold(instruction, config, step_callback=None, confirm_callback=None,
                  progress_callback=None, control_callback=None, interaction_callback=None):
    global recovery_probe_entered
    recovery_probe_entered = True
    while True:
        value = json.loads(str(control_callback.invoke("{}")))
        if value["mode"] == "stopped":
            interrupted = value.get("restart_requested", False)
            return json.dumps({"status": "INTERRUPTED" if interrupted else "STOPPED",
                               "reason_code": "process_interrupted" if interrupted else "user_stopped",
                               "completed": False, "total_steps": 0})
        time.sleep(0.02)


recovery_entry.run_task = recovery_hold
