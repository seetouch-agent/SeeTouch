"""A self-contained, read-only HTML viewer for an exported local task."""
from __future__ import annotations

import base64
import hashlib
import json


_SCRIPT = r"""
'use strict';
const history = JSON.parse(document.getElementById('history-data').textContent);
const task = history.task || {};
const steps = history.steps || [];
const shots = history.screenshots || [];
const events = history.events || [];
const labels = {COMPLETED:'已完成',STOPPED:'已终止',ABORTED:'任务中止',ERROR:'执行出错',
  INTERRUPTED:'执行已中断',RUNNING:'执行中',PAUSED:'已暂停',WAITING_USER:'等待回答',TAKEOVER:'人工接管中'};
const actionLabels = {CLICK:'点击',TAP:'点击',LONG_PRESS:'长按',SCROLL:'滑动',SWIPE:'滑动',TYPE:'输入',
  ENTER:'提交输入',OPEN:'打开应用',OPEN_APP:'打开应用',BACK:'返回',HOME:'回到桌面',WAIT:'等待',COMPLETE:'完成',
  ANSWER:'返回查询结果',FAIL:'结束任务',ASK_USER:'向用户提问',TAKE_OVER:'人工接管'};
const byId = id => document.getElementById(id);
const value = x => x === undefined || x === null ? '' : String(x);
function text(id, x) { byId(id).textContent = value(x); }
function timeLabel(x) { return Number(x) > 0 ? new Date(Number(x)*1000).toLocaleString() : '未记录'; }
text('title', task.instruction || '任务回放');
text('status', labels[task.status] || '状态未记录');
text('meta', '开始：' + timeLabel(task.started_at) + '　步骤：' + (task.total_steps || steps.length));
text('answer', task.answer || task.terminal_reason || '没有保存答案');
let index = 0, playback = null, imageRequest = 0;
function stop() { if (playback !== null) clearInterval(playback); playback = null; text('play', '开始播放'); }
function safeImage(path) {
  return typeof path === 'string' && /^screenshots\/step_\d+(?:_retry_\d+)?\.(?:png|jpg|jpeg|webp)$/i.test(path) ? path : null;
}
function point(p) { return Array.isArray(p) && p.length === 2 && p.every(n => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 1000) ? p : null; }
function svgElement(tag, attributes) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, val] of Object.entries(attributes)) element.setAttribute(key, value(val));
  return element;
}
function drawAction(step) {
  const overlay = byId('overlay'); overlay.replaceChildren();
  const parameters = step.parameters || {}, action = value(step.action_type).toUpperCase();
  const p = point(parameters.point), start = point(parameters.start_point), end = point(parameters.end_point);
  if (['CLICK','TAP','LONG_PRESS'].includes(action) && p) {
    overlay.appendChild(svgElement('circle', {cx:p[0],cy:p[1],r:28,fill:'none',stroke:'#e34836','stroke-width':7}));
    overlay.appendChild(svgElement('circle', {cx:p[0],cy:p[1],r:5,fill:'#e34836'}));
  } else if (['SCROLL','SWIPE'].includes(action) && start && end) {
    overlay.appendChild(svgElement('line', {x1:start[0],y1:start[1],x2:end[0],y2:end[1],stroke:'#e34836','stroke-width':9}));
    overlay.appendChild(svgElement('circle', {cx:start[0],cy:start[1],r:13,fill:'#e34836'}));
    overlay.appendChild(svgElement('circle', {cx:end[0],cy:end[1],r:25,fill:'none',stroke:'#e34836','stroke-width':7}));
  }
}
function showImage(path, step, expired) {
  const image = byId('image'), missing = byId('missing'), valid = safeImage(path);
  const request = ++imageRequest;
  image.onload = null; image.onerror = null;
  image.hidden = true; byId('overlay').hidden = true; missing.hidden = false;
  image.removeAttribute('src');
  text('missing', !history.includes_screenshots ? '此导出未包含截图，仍可查看步骤文字。' :
    expired ? '截图已过保留期，步骤文字仍保留。' : '此步骤没有可用截图，仍可查看步骤文字。');
  if (!valid) return;
  text('missing', '正在加载本步骤截图…');
  image.onload = () => {
    if (request !== imageRequest) return;
    image.hidden = false; missing.hidden = true; byId('overlay').hidden = false; drawAction(step);
  };
  image.onerror = () => {
    if (request !== imageRequest) return;
    image.hidden = true; byId('overlay').hidden = true; missing.hidden = false;
    text('missing','截图文件缺失或无法读取。');
  };
  image.src = valid;
}
function eventText(event) {
  const kind = value(event.type).toLowerCase();
  if (kind === 'model_decision') return null;
  if (kind === 'app_switch') return '切换应用：' + value(event.from_label || event.from) + ' → ' + value(event.to_label || event.to);
  if (['ask_user','question','interaction_requested'].includes(kind)) return '向用户提问：' + value(event.question);
  if (['user_answer','answer','interaction_answer'].includes(kind)) return '用户回答：' + value(event.answer);
  if (kind === 'confirmation_redirect') return '已补充新指示，将重新观察页面' + (value(event.note).trim() ? '：' + value(event.note).slice(0,1000) : '');
  if (kind === 'unexpected_foreground') return '观察到任务以外的应用，执行器已提示模型核对目标';
  if (kind === 'takeover_unresolved') return '多次人工接管后界面仍未恢复，自动执行已停止';
  if (kind === 'confirmation' && event.approved === false && event.choice !== 'interrupted' && value(event.note).trim())
    return '你已拒绝本次操作并补充新指示，将重新观察页面';
  if (kind === 'confirmation_invalidated') return '敏感操作确认已取消';
  if (kind === 'confirmation_reused') return '敏感操作确认：复用上次批准';
  if (kind === 'confirmation_interrupted') return '敏感操作确认被系统打断，稍后重试';
  if (kind.startsWith('confirmation')) {
    switch (event.choice || event.decision) {
      case 'interrupted': return '敏感操作确认被系统打断，未收到用户决定';
      case 'timeout': return '敏感操作确认：等待超时';
      case 'unavailable': return '敏感操作确认：确认功能不可用';
      case 'allow': return '敏感操作确认：允许本次';
      case 'deny': return '敏感操作确认：拒绝';
      default: return '敏感操作确认：' + (event.approved === true ? '允许本次' : event.approved === false ? '拒绝' : '等待确认');
    }
  }
  if (kind.startsWith('takeover') || kind === 'take_over') return '人工接管：' + value(event.reason || (kind.endsWith('end') ? '结束' : '开始'));
  const names = {paused:'已暂停',running:'继续执行',stopped:'已终止',user_stopped:'用户终止',
    waiting_user:'等待用户回答',model_retry:'模型请求重试',task_timeout:'任务超时',
    recovery_pause:'异常暂停',recovery_resumed:'恢复执行',recovery_failed:'异常处理未完成',
    device_recovery_attempt:'检查设备连接',target_app_reopen:'重新打开目标应用',interrupted:'执行已中断'};
  return names[kind] ? names[kind] + (event.reason ? '：' + value(event.reason) : '') : null;
}
function renderEvents(id, items) {
  const target = byId(id); target.replaceChildren();
  for (const event of items) {
    const summary = eventText(event); if (!summary) continue;
    const item = document.createElement('li'); item.textContent = summary; target.appendChild(item);
  }
}
function render() {
  const step = steps[index];
  byId('previous').disabled = !step || index === 0;
  byId('next').disabled = !step || index === steps.length-1;
  byId('play').disabled = steps.length < 2;
  text('counter', steps.length ? (index+1) + ' / ' + steps.length : '没有保存步骤');
  const selector = byId('shots'); selector.replaceChildren();
  byId('events').replaceChildren();
  if (!step) { text('action','没有保存步骤'); showImage(null, {}, false); return; }
  const action = value(step.action_type).toUpperCase();
  text('action', '第 ' + step.step + ' 步 · ' + (actionLabels[action] || '操作'));
  text('description', step.action_summary || '没有保存动作说明');
  text('screen', step.screen_summary || '没有保存界面摘要');
  const execution = step.execution || {};
  const succeeded = step.execution_success;
  text('execution', execution.error ? '执行结果：' + value(execution.error) :
    succeeded === true ? '执行结果：已执行' : succeeded === false ? '执行结果：未成功' : '执行结果：未记录');
  text('duration', '思考 ' + value(step.reasoning_time || 0) + ' 秒 · 执行 ' + value(step.execution_time || 0) + ' 秒');
  const available = shots.filter(shot => shot.step === step.step);
  if (!available.length) available.push({path:step.screenshot,attempt:0});
  available.forEach((shot, n) => {
    const option = document.createElement('option'); option.value = n;
    option.textContent = (shot.attempt ? '重试 ' + shot.attempt : '首次观察') + (shot.expired ? '（已过期）' : shot.missing ? '（缺失）' : '');
    selector.appendChild(option);
  });
  const recorded = available.findIndex(shot => shot.path && shot.path === step.screenshot);
  const attempt = available.findIndex(shot => shot.attempt === step.screenshot_attempt);
  const chosen = recorded >= 0 ? recorded : Math.max(0, attempt);
  selector.value = chosen; selector.hidden = available.length < 2;
  selector.onchange = () => { stop(); const shot = available[Number(selector.value)]; showImage(shot.path, step, shot.expired); };
  showImage(available[chosen].path, step, available[chosen].expired);
  renderEvents('events', events.filter(item => item.step === step.step));
}
byId('previous').onclick = () => { stop(); if (index > 0) { index--; render(); } };
byId('next').onclick = () => { stop(); if (index < steps.length-1) { index++; render(); } };
byId('play').onclick = () => {
  if (playback !== null) { stop(); return; }
  if (index >= steps.length-1) { index=0; render(); }
  text('play','暂停播放');
  playback = setInterval(() => { if (index >= steps.length-1) { stop(); return; } index++; render(); }, 1800);
};
document.addEventListener('keydown', event => {
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !steps.length) return;
  const target = event.target;
  if (target && (target.isContentEditable || ['INPUT','TEXTAREA','SELECT','BUTTON'].includes(target.tagName))) return;
  let next = index;
  if (event.key === 'ArrowLeft') next = Math.max(0, index-1);
  else if (event.key === 'ArrowRight') next = Math.min(steps.length-1, index+1);
  else if (event.key === 'Home') next = 0;
  else if (event.key === 'End') next = steps.length-1;
  else return;
  event.preventDefault(); stop();
  if (next !== index) { index = next; render(); }
});
document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
const recordedSteps = new Set(steps.map(step => step.step));
renderEvents('task-events', events.filter(event => !recordedSteps.has(event.step)));
byId('task-event-section').hidden = byId('task-events').children.length === 0;
render();
"""


def replay_html(manifest: dict) -> str:
    """Embed sanitized data as inert JSON. Never concatenate user content into HTML."""
    payload = json.dumps(manifest, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for char, escaped in (("&", "\\u0026"), ("<", "\\u003c"), (">", "\\u003e"),
                          ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        payload = payload.replace(char, escaped)
    digest = base64.b64encode(hashlib.sha256(_SCRIPT.encode("utf-8")).digest()).decode("ascii")
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; script-src 'sha256-""" + digest + """'; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'">
<title>SeeTouch 任务回放</title><style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#202936;font:16px/1.65 system-ui,sans-serif}
main{max-width:960px;margin:auto;padding:24px}section{background:white;border:1px solid #dce2e8;border-radius:12px;padding:20px;margin:16px 0}
h1{font-size:25px;line-height:1.4;overflow-wrap:anywhere}h2{font-size:20px;margin-top:0}p{white-space:pre-wrap;overflow-wrap:anywhere}
.muted{color:#59697b}.controls{display:flex;gap:10px;align-items:center;flex-wrap:wrap}button,select{font:inherit;min-height:44px;border:1px solid #b9c7d5;border-radius:8px;background:white;padding:6px 14px;cursor:pointer}
button:disabled{opacity:.45;cursor:default}button:focus-visible,select:focus-visible{outline:3px solid #2f66c8;outline-offset:2px}
.image-area{text-align:center;background:#edf1f5;padding:12px;border-radius:8px;margin:14px 0}.stage{position:relative;display:inline-block;max-width:100%;vertical-align:top}.stage img{display:block;max-width:100%;max-height:65vh}.stage svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
[hidden]{display:none!important}li{white-space:pre-wrap;overflow-wrap:anywhere}footer{font-size:14px;color:#59697b}
</style></head><body><main><h1 id="title"></h1><p id="status"></p><p class="muted" id="meta"></p>
<section><h2>任务结果</h2><p id="answer"></p></section>
<section id="task-event-section" hidden><h2>任务过程</h2><ul id="task-events"></ul></section>
<section><div class="controls">
<button id="previous" type="button">上一步</button><span id="counter" aria-live="polite"></span><button id="next" type="button">下一步</button><button id="play" type="button">开始播放</button>
</div><p class="muted">键盘：← / → 切换步骤，Home / End 跳到首尾；手动切换会暂停播放。</p><h2 id="action"></h2><p id="description"></p><p class="muted" id="screen"></p><p id="execution"></p><p class="muted" id="duration"></p>
<select id="shots" aria-label="选择当前步骤截图"></select><div class="image-area"><div class="stage"><img id="image" alt="本步骤保存的截图" hidden><svg id="overlay" viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true" hidden></svg></div><p id="missing"></p></div>
<h2>确认与交互</h2><ul id="events"></ul></section><footer>这是保存的任务记录。播放只切换步骤，不调用模型、不操作手机。请解压整个压缩包后打开本页，保留 screenshots 文件夹的相对位置。</footer>
<noscript><p>请允许本地页面运行 JavaScript 以查看逐步回放；原始数据可在 manifest.json、trace.jsonl 和 summary.json 中查看。</p></noscript>
<script id="history-data" type="application/json">""" + payload + """</script><script>""" + _SCRIPT + """</script></main></body></html>"""
