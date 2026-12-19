"""Install a pinned Linux SDK in a project-local directory; never touch user SDKs."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import urllib.request
import zipfile


URL = "https://dl.google.com/android/repository/commandlinetools-linux-16111833_latest.zip"
SIZE = 181052239
SHA1 = "e025545c62a8e64c7559119566a569fb1dec5f60"


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    sdk = Path(os.environ.get("ANDROID_HOME", root / ".android-sdk")).resolve()
    if sdk == root.resolve() or not sdk.is_relative_to(root.resolve()):
        raise SystemExit("CI SDK must be a dedicated directory inside the project; refusing to modify an external/user SDK")
    archive = root / ".cache" / "android-commandlinetools-23.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        temp = archive.with_suffix(".partial")
        with urllib.request.urlopen(URL, timeout=60) as response, temp.open("wb") as target:
            shutil.copyfileobj(response, target)
        if temp.stat().st_size != SIZE or hashlib.sha1(temp.read_bytes()).hexdigest() != SHA1:
            raise SystemExit("Official SDK archive size/checksum mismatch; not installing")
        temp.replace(archive)
    if archive.stat().st_size != SIZE or hashlib.sha1(archive.read_bytes()).hexdigest() != SHA1:
        raise SystemExit("Cached SDK archive failed integrity check")
    tools = sdk / "cmdline-tools" / "23.0"
    if not (tools / "bin" / "sdkmanager").exists():
        tools.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as package:
            for entry in package.infolist():
                parts = Path(entry.filename).parts
                if not parts or parts[0] != "cmdline-tools" or ".." in parts:
                    raise SystemExit("Unexpected SDK archive member")
                target = tools.joinpath(*parts[1:])
                if not target.is_relative_to(tools):
                    raise SystemExit("SDK archive path outside destination")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(package.read(entry))
                    if len(parts) > 2 and parts[1] == "bin":
                        target.chmod(0o755)
    manager = tools / "bin" / "sdkmanager"
    env = dict(os.environ, ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk))
    subprocess.run([str(manager), f"--sdk_root={sdk}", "--licenses"], input="y\n" * 100,
                   text=True, env=env, check=True)
    subprocess.run([str(manager), f"--sdk_root={sdk}", "platforms;android-36.1",
                    "build-tools;36.0.0", "platform-tools"], env=env, check=True)
    print(f"SDK installed and archive verified: {sdk}")


if __name__ == "__main__":
    main()
