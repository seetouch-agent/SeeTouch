"""CI bootstrap must reject external SDK locations before any network/write."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "bootstrap_android_ci", Path(__file__).resolve().parents[2] / "scripts/bootstrap_android_ci.py")
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


@pytest.mark.parametrize("target", ["outside", "project_root"])
def test_bootstrap_never_modifies_user_or_project_root_as_sdk(tmp_path, monkeypatch, target):
    project = tmp_path / "project"
    script = project / "scripts/bootstrap_android_ci.py"
    monkeypatch.setattr(bootstrap, "__file__", str(script))
    destination = tmp_path / "user-android-sdk" if target == "outside" else project
    monkeypatch.setenv("ANDROID_HOME", str(destination))
    monkeypatch.setattr(bootstrap.urllib.request, "urlopen", lambda *args, **kwargs: pytest.fail("network must not start"))
    with pytest.raises(SystemExit, match="refusing to modify"):
        bootstrap.main()
    assert not destination.exists()
