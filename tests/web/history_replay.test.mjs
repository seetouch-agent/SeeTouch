import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

// Execute the actual embedded viewer, with only the browser DOM and clock stubbed.
const python = readFileSync(new URL('../../seetouch/history/replay.py', import.meta.url), 'utf8');
const script = python.match(/_SCRIPT = r"""\r?\n([\s\S]*?)\r?\n"""/)[1];
function viewer(empty = false, retry = false) {
  const elements = new Map(), listeners = new Map();
  let cancelled = 0;
  function element() {
    return {children: [], hidden: false, textContent: '',
      appendChild(child) {this.children.push(child);},
      replaceChildren() {this.children = [];},
      setAttribute(key, value) {this[key] = value;},
      removeAttribute(key) {delete this[key];}};
  }
  const get = id => {if (!elements.has(id)) elements.set(id, element()); return elements.get(id);};
  get('history-data').textContent = JSON.stringify({task: {}, includes_screenshots: true,
    steps: empty ? [] : [1,2,3].map(step => ({step, action_type:'CLICK', parameters:{point:[100,200]},
      screenshot:step === 3 ? null : `screenshots/step_00${step}.png`})), events: [],
    screenshots:retry ? [{step:1,attempt:0,path:'screenshots/step_001.png'},
      {step:1,attempt:1,path:'screenshots/step_001_retry_1.png'}] : []});
  const document = {getElementById:get, createElement:element, createElementNS:element,
    addEventListener:(name, callback) => listeners.set(name, callback)};
  const context = vm.createContext({document, setInterval:() => 1, clearInterval:() => cancelled++});
  vm.runInContext(script, context);
  return {get, cancelled:() => cancelled, key(key, target = {}, flags = {}) {
    let prevented = false;
    listeners.get('keydown')({key, target, preventDefault() {prevented = true;}, ...flags});
    return prevented;
  }};
}
test('keyboard changes steps, clamps boundaries and stops autoplay', () => {
  const v=viewer();
  v.get('play').onclick();
  assert.equal(v.key('ArrowRight'), true);
  assert.equal(v.get('counter').textContent, '2 / 3');
  assert.equal(v.cancelled(), 1);
  assert.equal(v.get('play').textContent, '开始播放');
  v.key('End'); assert.equal(v.get('counter').textContent, '3 / 3');
  v.key('ArrowRight'); assert.equal(v.get('counter').textContent, '3 / 3');
  v.key('Home'); assert.equal(v.get('counter').textContent, '1 / 3');
  v.key('ArrowLeft'); assert.equal(v.get('counter').textContent, '1 / 3');
});
test('keyboard preserves form controls, editing, shortcuts and handled events', () => {
  const v=viewer();
  for (const tagName of ['SELECT','INPUT','TEXTAREA','BUTTON']) assert.equal(v.key('End',{tagName}),false);
  assert.equal(v.key('End',{isContentEditable:true}),false);
  for (const flag of ['ctrlKey','altKey','metaKey','shiftKey','defaultPrevented'])
    assert.equal(v.key('End',{}, {[flag]:true}),false);
  assert.equal(v.key('x'),false);
  assert.equal(v.get('counter').textContent, '1 / 3');
});
test('empty task does not consume navigation keys', () => {
  const v=viewer(true);
  assert.equal(v.key('ArrowRight'),false);
  assert.equal(v.get('counter').textContent, '没有保存步骤');
});
test('selecting a retry screenshot stops playback without changing the step', () => {
  const v=viewer(false,true);
  v.get('play').onclick();
  v.get('shots').value=1; v.get('shots').onchange();
  assert.equal(v.cancelled(),1);
  assert.equal(v.get('counter').textContent,'1 / 3');
  assert.equal(v.get('image').src,'screenshots/step_001_retry_1.png');
});
test('loading has its own message and current image draws the action', () => {
  const v=viewer();
  assert.equal(v.get('missing').textContent,'正在加载本步骤截图…');
  v.get('image').onload();
  assert.equal(v.get('image').hidden,false);
  assert.equal(v.get('overlay').children.length,2);
});
test('late image success cannot replace the next missing-image state', () => {
  const v=viewer(), oldLoad=v.get('image').onload;
  v.key('End'); oldLoad();
  assert.equal(v.get('image').onload,null);
  assert.equal(v.get('image').hidden,true);
  assert.equal(v.get('overlay').hidden,true);
  assert.match(v.get('missing').textContent,/没有可用截图/);
});
test('late error cannot hide a newer successfully loaded screenshot', () => {
  const v=viewer(), oldError=v.get('image').onerror;
  v.key('ArrowRight'); v.get('image').onload(); oldError();
  assert.equal(v.get('image').src,'screenshots/step_002.png');
  assert.equal(v.get('image').hidden,false);
  assert.equal(v.get('missing').hidden,true);
});
