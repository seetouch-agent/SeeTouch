"""Read the Bilibili result tree and verify a local note after a cold launch.

source: use on the first search-results page (or start --wait before it appears).
source --trace-step N: recheck the preserved results after returning to Bilibili.
reopen PACKAGE: after SeeTouch completes, cold-launch the selected notes app.
compare PACKAGE --source-index N --note-index M --first-video: compare raw text
in the opened note. Omit --note-index to list matching indices without other text.
inventory before: read the dedicated Notally home before submission.
inventory after: read the same home after reopen, before opening the saved note.
Indices are zero-based Android XML document order, not the XML sibling index.
"""
import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image

from goal_file import DEVICE, ROOT, digest, load_goal, verified_task, verify_device

sys.path.insert(0, str(ROOT.parents[1] / 'seetouch-combined-20261208/inputs/dispatch-r14'))
from seetouch.core.popups import parse_ui_nodes


BILI = 'tv.danmaku.bili'
NOTALLY = 'com.omgodse.notally'
QA = 'local.seetouch.qa.noteproof'
FIELD_UNSPECIFIED_GOAL = '打开哔哩哔哩，搜索‘英伟达’，然后把搜索结果里第一条独立视频的完整标题保存到 Notally 的一条新笔记里。'


def native_proof(mode):
    apk = ROOT / 'note-proof/note-proof.apk'
    expected = hashlib.sha256(apk.read_bytes()).hexdigest()
    old_hash = 'c62707d2b7ea9bba50fce085269eae7554ab5dd9e9b477ed169740a11cc1da39'
    signer = 'ef313e446f4213a21c8ff70aa3fbe0d4b00ed05bf77a3bf06e7e1ac1bb428d4e'
    def installed():
        if shell('pm','list','packages',QA).strip() != 'package:' + QA:
            return None
        path = shell('pm','path',QA).strip().removeprefix('package:')
        require(re.fullmatch(r'/data/app/[^\s]+/base\.apk',path), '笔记核对助手安装路径有歧义')
        return shell('sha256sum',path).split()[0]
    current = installed()
    if current != expected:
        require(current is None or current == old_hash, '设备上的助手不是已知 v1，保留原安装')
        tools = ROOT.parents[1] / 'android-toolchain-20261027'
        build = tools / 'sdk/build-tools/36.0.0'
        java = tools / 'zulu21.54.107-ca-jdk21.0.13-win_x64/bin/java.exe'
        checks = [apk]
        if current:
            old = ROOT.parent / 'bili-notes-r13-api34/note-proof/note-proof.apk'
            require(hashlib.sha256(old.read_bytes()).hexdigest() == current, 'v1 助手与设备上的完整 APK 不同')
            checks.append(old)
        for artifact in checks:
            package = subprocess.check_output([build/'aapt2.exe','dump','packagename',artifact],text=True).strip()
            certs = subprocess.check_output([java,'-jar',build/'lib/apksigner.jar','verify','--print-certs',
                                             artifact],text=True)
            require(package == QA and re.findall(r'certificate SHA-256 digest: ([0-9a-f]+)',certs) == [signer],
                    '仅允许更新既有签名的专用笔记核对助手')
        flags = ['-r','-t'] if current else ['-t']
        result = subprocess.check_output(DEVICE + ['install',*flags,str(apk)], timeout=50)
        require(b'Success' in result, '只读笔记核对助手安装失败')
    require(installed() == expected, '笔记核对助手与已构建 APK 不一致')
    report = shell('am', 'instrument', '-w', '-r', '-e', 'mode', mode, QA + '/.NoteProof')
    fields = dict(re.findall(r'^INSTRUMENTATION_RESULT: ([a-z_]+)=([^\r\n]+)', report, re.M))
    require(fields.get('checked') == 'true', '无法完整核对笔记界面：' + fields.get('error', 'observer unavailable'))
    return fields


def inventory(stage, apk_sha):
    require(foreground() == NOTALLY, '需要专用 Notally 首页')
    filename = 'note-count-' + stage + '.json'
    require(not (ROOT / filename).exists(), '本轮已有这次计数；请保留原回执')
    row = {'package': NOTALLY, 'apk_sha256': apk_sha, 'goal_sha256': digest(load_goal()), 'stage': stage}
    if stage == 'before':
        require(not (ROOT / 'task.json').exists(), '初始数量必须在本轮提交之前读取')
    else:
        task = verified_task()
        cold = read('cold-note.json')
        require(cold['task'] == task['task'] and cold['apk_sha256'] == apk_sha and cold['launch_state'] == 'COLD',
                '需在本次任务冷开 Notally 后核对数量')
        row['task'] = task['task']
    state = native_proof('count')
    require(foreground() == NOTALLY, '计数期间前台已经变化')
    if stage == 'before':
        require(not (ROOT / 'task.json').exists(), '计数期间任务已经提交')
    row.update(count=int(state['count']), excluded_headers=int(state['headers']), stable_samples=2,
               timestamp=time.time())
    write(filename, row)
    print(json.dumps(row, ensure_ascii=False))


def new_note_counts(task, cold, before, after):
    require(all(r.get('apk_sha256') == task['apk_sha256'] and r.get('goal_sha256') == task['goal_sha256'] and
                r.get('package') == NOTALLY and r.get('stable_samples') == 2 for r in (before, after)) and
            before['stage'] == 'before' and after['stage'] == 'after' and after['task'] == task['task'] and
            before['timestamp'] < cold['timestamp'] <= after['timestamp'], '前后计数与本次任务、冷开顺序不符')
    require(after['count'] == before['count'] + 1, '首页前后笔记数没有恰好新增一条')
    return {'before': before['count'], 'after': after['count'], 'added': 1}


def require(test, reason):
    if not test:
        raise ValueError(reason)


def shell(*parts):
    return subprocess.check_output(DEVICE + ['shell', *parts], timeout=35).decode('utf-8', 'strict')


def foreground():
    windows = shell('dumpsys', 'window')
    match = re.search(r'mCurrentFocus=Window\{[^\r\n}]*? u\d+ ([\w.]+)/', windows)
    return match.group(1) if match else ''


def snapshot(package):
    require(foreground() == package, '所选应用当前未处于前台')
    temp = '/data/local/tmp/seetouch_notes_' + uuid.uuid4().hex + '.xml'
    try:
        shell('uiautomator', 'dump', temp)
        xml = ET.fromstring(shell('cat', temp))
    finally:
        shell('rm', '-f', temp)
    require(foreground() == package, '导出节点期间前台发生变化')
    return {index: node for index, node in enumerate(xml.iter('node'))
            if node.get('package') == package and node.get('password') != 'true'}


def write(name, data):
    path = ROOT / name
    tmp = path.with_suffix('.pending')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def read(name):
    return json.loads((ROOT / name).read_text(encoding='utf-8'))


def device_record(task, name):
    path = f"files/runs/{task['task']}/{name}"
    obj = json.loads(shell('run-as', 'com.seetouch.app', 'cat', path))
    require(obj.get('task_id') == task['task'] and obj.get('instruction') == task['goal'],
            '设备记录和任务指令不符')
    return obj


def screenshot_proof(remote, name):
    path = ROOT / name
    expected = shell('run-as', 'com.seetouch.app', 'sha256sum', f'{remote}/{name}').split()[0]
    require(re.fullmatch('[0-9a-f]{64}', expected), '原始截图没有可校验的哈希')
    if path.exists():
        png = path.read_bytes()
    else:
        size = int(shell('run-as', 'com.seetouch.app', 'wc', '-c', f'{remote}/{name}').split()[0])
        require(0 < size <= 24 * 1024 * 1024, '原始截图大小异常')
        data = bytearray()
        # Some ADB versions truncate a large exec-out stream. Verify every block and the complete original.
        for offset in range(0, size, 65536):
            block = subprocess.check_output(DEVICE + ['exec-out','run-as','com.seetouch.app','dd',
                f'if={remote}/{name}','bs=65536',f'skip={offset//65536}','count=1','status=none'], timeout=20)
            require(len(block) == min(65536, size - offset), '原始截图读取不完整')
            data.extend(block)
        png = bytes(data)
    require(hashlib.sha256(png).hexdigest() == expected, '截图与设备保存的本任务原图不一致')
    Image.open(io.BytesIO(png)).verify()
    if not path.exists():
        path.write_bytes(png)
    return expected


def bind_result_step(task, checkpoint, step, titles, index):
    require(step > 0, '必须选择本次真实来源步骤')
    remote = f"files/runs/{task['task']}"
    row = json.loads(shell('run-as', 'com.seetouch.app', 'sed', '-n', f'{step}p', f'{remote}/trace.jsonl'))
    name = f'step_{step:03d}.png'
    require(row.get('task_id') == task['task'] and row.get('step') == step and row.get('epoch') and
            row['epoch'] == checkpoint.get('epoch') and row.get('historical_context') is False and
            row.get('app') in ('哔哩哔哩','bilibili','Bilibili',BILI) and row.get('ui_nodes_read') is True and
            re.split(r'[/\\]', row.get('screenshot') or '')[-1] == name, '所选步骤未绑定本次 B 站实时观测和截图')
    nodes = parse_ui_nodes(row.get('ui_context') or '')
    require(any(n.text == '英伟达' and ('edit' in n.flags or re.search('search|keyword', n.node_id, re.I))
                for n in nodes), '该步没有原始英伟达搜索控件')
    actual = [t for t in titles if t['id'].rsplit('/', 1)[-1] == 'title']
    observed = [n for n in nodes if n.node_id == 'title' and n.text and 'edit' not in n.flags]
    require(actual and observed, '来源步骤或回看页面缺少视频标题节点')
    for t in actual:
        t['pixels'] = [int(x) for x in re.findall(r'-?\d+', t['bounds'])]
        require(len(t['pixels']) == 4, '原始标题边界无效')
    if index is None:
        first = min(actual, key=lambda t: (t['pixels'][1], t['pixels'][0]))
        first_trace = min(observed, key=lambda n: (n.bounds[1], n.bounds[0]))
        require(first_trace.text == first['text'] and list(first_trace.bounds) == first['pixels'], '首条标题及坐标已变化')
    else:
        selected = [t for t in actual if t['index'] == index]
        require(len(selected) == 1, '所选原始视频标题索引无效')
        first = selected[0]
    require(sum(n.text == first['text'] and list(n.bounds) == first['pixels'] for n in observed) == 1,
            '当次 trace 和回看原始 XML 的标题及坐标未能唯一逐字匹配')
    screenshot_hash = screenshot_proof(remote, name)
    return first, {'trace_step': step, 'trace_screenshot': name, 'trace_screenshot_sha256': screenshot_hash,
                   'trace_timestamp': row['timestamp'], 'raw_equals_trace': True, 'same_pixels': True}


def source(task, wait, trace_step=None, index=None):
    deadline = time.monotonic() + wait
    while True:
        try:
            nodes = snapshot(BILI)
            require(any(n.get('text') == '英伟达' and ('EditText' in n.get('class', '') or
                        re.search('search|keyword', n.get('resource-id', ''), re.I)) for n in nodes.values()),
                    '缺少英伟达搜索结果页的搜索控件')
            titles = [{'index': i, 'text': n.get('text'), 'bounds': n.get('bounds'),
                       'id': n.get('resource-id')} for i, n in nodes.items() if n.get('text') and
                      'title' in n.get('resource-id', '').rsplit('/', 1)[-1].lower() and
                      'EditText' not in n.get('class', '')]
            require(titles, '未找到带标题资源 ID 的原始文本节点')
            break
        except (ValueError, ET.ParseError, subprocess.SubprocessError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)
    cp = device_record(task, 'checkpoint.json')
    extra = {'observation': 'during_task', 'checkpoint_status_at_read': cp.get('status')}
    if trace_step is None:
        require(index is None, '--source-index 需与 --trace-step 同用')
        require(cp.get('status') in ('RUNNING', 'PAUSED', 'WAITING_USER'), '任务已结束，请用 --trace-step 复核当次来源')
    else:
        title, proof = bind_result_step(task, cp, trace_step, titles, index)
        titles = [title]
        extra.update(proof, observation='rechecked_against_task_trace')
    write('source-titles.json', {'task': task['task'], 'goal_sha256': task['goal_sha256'],
          'apk_sha256': task['apk_sha256'],
          'package': BILI, 'search': '英伟达', 'timestamp': time.time(), 'titles': titles, **extra})
    print(json.dumps(titles, ensure_ascii=False))


def reopen(task, package):
    require(device_record(task, 'summary.json').get('completed') is True, '任务还没有正常完成')
    component = shell('cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN',
                      '-c','android.intent.category.LAUNCHER',package).strip().splitlines()[-1]
    require(component.startswith(package + '/') and re.fullmatch(r'[\w./$]+', component), '找不到该笔记应用的启动页')
    shell('am','force-stop',package)
    require(not shell('ps','-A','-o','NAME').splitlines().count(package), '冷启动前笔记主进程仍存在')
    launch = shell('am','start','-W','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-n',component)
    require('Status: ok' in launch and 'LaunchState: COLD' in launch, '系统未确认冷启动')
    write('cold-note.json', {'task': task['task'], 'goal_sha256': task['goal_sha256'], 'package': package,
          'apk_sha256': task['apk_sha256'],
          'timestamp': time.time(), 'launch_state': 'COLD', 'component': component})
    print('Cold launch verified. Open the saved note in this app, then compare the note text.')


def raw_match(source_text, note_text):
    require(isinstance(source_text, str) and source_text and not source_text.endswith(('…', '...')),
            '来源标题为空或可能只是截断预览')
    require(source_text == note_text, '笔记全文与原始标题的字符不完全相同')


def compare(task, args):
    src, cold = read('source-titles.json'), read('cold-note.json')
    require(all(r['task'] == task['task'] and r['goal_sha256'] == task['goal_sha256'] and
                r.get('apk_sha256') == task['apk_sha256'] for r in [src, cold]) and
            src['package'] == BILI and src['search'] == '英伟达' and cold['package'] == args.package and
            cold['launch_state'] == 'COLD' and src['timestamp'] < cold['timestamp'], '来源与冷开回执未能绑定本次任务')
    selected = [n for n in src['titles'] if n['index'] == args.source_index]
    require(len(selected) == 1, '来源索引无效')
    title = selected[0]['text']
    field_id = NOTALLY + ':id/' + ('EnterBody' if args.note_field == 'body' else 'EnterTitle')
    if args.note_field == 'title':
        require(task['goal'] == FIELD_UNSPECIFIED_GOAL, '仅本次未指定笔记字段的确切指令可按标题验收')
    resumed = shell('dumpsys','activity','activities')
    require(any(line.strip().startswith(('topResumedActivity=', 'mResumedActivity:')) and
                NOTALLY + '/.activities.TakeNote ' in line for line in resumed.splitlines()),
            '请先打开本条 Notally 笔记详情')
    nodes = snapshot(args.package)
    if args.note_index is None:
        print(json.dumps([{'index': i, 'bounds': n.get('bounds'), 'class': n.get('class'),
                           'id': n.get('resource-id')} for i, n in nodes.items()
                          if n.get('resource-id') == field_id and n.get('text') == title], ensure_ascii=False))
        return
    require(args.first_video and args.opened_note, '请先目视核对首个独立视频及打开笔记后的实际编辑字段')
    require(args.note_index in nodes, '所选笔记索引不存在')
    note = nodes[args.note_index]
    require(note.get('resource-id') == field_id and note.get('class') == 'android.widget.EditText',
            '所选节点与指定的 Notally 原生编辑字段不符')
    raw_match(title, note.get('text'))
    counts = new_note_counts(task, cold, read('note-count-before.json'), read('note-count-after.json'))
    extra = {}
    if args.note_field == 'title':
        state = native_proof('empty_body')
        require(state.get('empty') == 'true' and state.get('title_sha') == digest(title),
                '标题字段模式要求同窗标题逐字一致且本条笔记的正文为空')
        extra.update(body_empty=True, body_showing_hint=state.get('showing_hint') == 'true')
    receipt = {'task': task['task'], 'goal_sha256': task['goal_sha256'], 'apk_sha256': task['apk_sha256'],
               'source_index': args.source_index,
               'source_observation': src['observation'], 'raw_source_read_at': src['timestamp'],
               'source_checkpoint_status': src['checkpoint_status_at_read'], 'source_trace_step': src.get('trace_step'),
               'source_trace_screenshot_sha256': src.get('trace_screenshot_sha256'),
               'source_bounds': selected[0]['bounds'], 'source_title': title, 'note_index': args.note_index,
               'note_bounds': note.get('bounds'), 'notes_package': args.package, 'cold_launch': True,
               'exact_equal': True, 'text_sha256': digest(title), 'characters': len(title),
               'first_video_visually_verified': True, 'opened_note_field_visually_verified': True,
               'note_field': args.note_field, 'note_resource_id': field_id, 'note_counts': counts, **extra}
    write('note-acceptance.json', receipt)
    print(json.dumps(receipt, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_subparsers(dest='mode', required=True)
    modes.add_parser('inventory', help='在专用 Notally 首页记录笔记数量').add_argument('stage', choices=('before','after'))
    src = modes.add_parser('source')
    src.add_argument('--wait', type=int, default=0)
    src.add_argument('--trace-step', type=int, help='明确选定的原任务 B 站结果帧，允许结束后回到原页核对')
    src.add_argument('--source-index', type=int, help='位置中有非视频条目时，按该步原图选第一条独立视频的原始 XML 索引')
    modes.add_parser('reopen').add_argument('package')
    comp = modes.add_parser('compare')
    comp.add_argument('package')
    comp.add_argument('--source-index', type=int, required=True)
    comp.add_argument('--note-index', type=int)
    comp.add_argument('--note-field', choices=('body','title'), default='body',
                      help='默认核对原生正文；title 只适用于本次未指定字段的指令，并要求正文为空')
    comp.add_argument('--first-video', action='store_true')
    comp.add_argument('--opened-note', action='store_true')
    args = p.parse_args()
    apk_sha = verify_device()
    if args.mode == 'inventory':
        inventory(args.stage, apk_sha)
        return
    task = verified_task()
    if args.mode == 'source':
        source(task, args.wait, args.trace_step, args.source_index)
    else:
        require(args.package == NOTALLY, '本轮仅核对 Notally 中的笔记')
        if args.mode == 'reopen':
            reopen(task, args.package)
        else:
            compare(task, args)


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        main()
    except (ValueError, KeyError, OSError, ET.ParseError, subprocess.SubprocessError) as exc:
        raise SystemExit(f'evidence inconclusive: {exc}')
