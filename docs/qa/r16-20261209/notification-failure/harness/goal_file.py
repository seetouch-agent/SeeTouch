"""Bind local notes acceptance artifacts to the exact submitted task."""
import hashlib
import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parent
WORK = ROOT.parents[1]
AVD = 'seetouch_bili_wechat_r8'
DEVICE = [str(WORK / 'android-toolchain-20261027/sdk/platform-tools/adb.exe'), '-P', '5080', '-s', 'emulator-5580']
BUILD = WORK / 'seetouch-combined-20261208/build-output/dispatch-r16'
VERSION = '1.8.0-qa.90.99.r16'


def build_record():
    record = json.loads((BUILD / 'verification.json').read_text(encoding='utf-8-sig'))
    for name, package in [('application', 'com.seetouch.app'), ('instrumentation', 'com.seetouch.app.test')]:
        part = record[name]
        if part['package'] != package or not re.fullmatch(r'[a-f0-9]{64}', part['sha256']):
            raise ValueError('Invalid r16 APK verification manifest')
    if (record['application']['version_name'] != VERSION or
            record['instrumentation']['signer_sha256'] != record['application']['signer_sha256']):
        raise ValueError('APK version or signatures inconsistent with r16')
    return record


def build_sha():
    return build_record()['application']['sha256']


def verify_device():
    def shell(*cmd):
        return subprocess.check_output(DEVICE + ['shell', *cmd], timeout=40).decode('utf-8', 'strict').strip()
    if shell('getprop', 'ro.boot.qemu.avd_name') != AVD or shell('getprop', 'ro.build.version.sdk') != '34':
        raise ValueError('Expected dedicated Android 14 test emulator')
    path = shell('pm', 'path', 'com.seetouch.app').removeprefix('package:')
    if not re.fullmatch(r'/data/app/[^\s]+/base\.apk', path):
        raise ValueError('Expected one installed SeeTouch base APK')
    expected = build_sha()
    if shell('sha256sum', path).split()[0] != expected:
        raise ValueError('Installed SeeTouch APK differs from verified dispatch-r16')
    return expected


def load_goal():
    goal = (ROOT / 'goal.txt').read_text(encoding='utf-8-sig').removesuffix('\n')
    if not goal or '\n' in goal or goal != goal.strip():
        raise ValueError('goal.txt must contain one nonempty instruction, optionally followed by one newline')
    return goal


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def verified_task():
    task = json.loads((ROOT / 'task.json').read_text(encoding='utf-8'))
    goal = load_goal()
    if (not re.fullmatch(r'task_\d+_[0-9a-f]+', task['task']) or task['goal'] != goal or
            task['goal_sha256'] != digest(goal) or task.get('apk_sha256') != build_sha()):
        raise ValueError('Task receipt does not match goal.txt')
    return task


if __name__ == '__main__':
    # Offline preflight for the two build products, without creating a run or accessing ADB.
    record = build_record()
    for role, rel in [('application', 'outputs/apk/debug/app-debug.apk'),
                      ('instrumentation', 'outputs/apk/androidTest/debug/app-debug-androidTest.apk')]:
        with (BUILD / rel).open('rb') as apk:
            actual = hashlib.file_digest(apk, 'sha256').hexdigest()
        if actual != record[role]['sha256']:
            raise SystemExit(f'{role}: SHA-256 differs from r16 verification.json')
        print(f'{role}  {actual}')
