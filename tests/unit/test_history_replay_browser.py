"""Run the offline viewer's JavaScript behavior checks when Node is available."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


def test_offline_replay_browser_behaviors():
    node = os.environ.get("SEETOUCH_NODE") or shutil.which("node")
    if not node:
        pytest.skip("Offline viewer behavior checks require Node.js (or SEETOUCH_NODE)")
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [node, "--test", str(root / "tests/web/history_replay.test.mjs")],
        cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
