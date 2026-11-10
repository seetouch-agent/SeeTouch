"""Local checkpoint discovery. This module never starts a Runner or device action."""
from __future__ import annotations

import json
from pathlib import Path


def handle(files_dir: str, request_json: str = "{}") -> str:
    from seetouch.core.recovery import list_resume_checkpoints

    request = json.loads(request_json)
    if request.get("op", "list") != "list":
        raise ValueError("unsupported recovery operation")
    protected = {str(value) for value in request.get("protected_task_ids", [])}
    tasks = list_resume_checkpoints(str(Path(files_dir) / "runs"))
    return json.dumps({"tasks": [task for task in tasks if task["task_id"] not in protected]},
                      ensure_ascii=False)
