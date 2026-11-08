const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../../seetouch/debugger/static/auth.js'), 'utf8');

function page(hash, ok = true, networkError = false) {
    const events = [], fields = {accessToken: {value: ''}, authStatus: {textContent: ''}, authForm: {}};
    fields.authForm.addEventListener = (_, callback) => {fields.authForm.submit = callback;};
    vm.runInNewContext(source, {
        URLSearchParams,
        document: {getElementById: id => fields[id]},
        location: {hash, pathname: '/auth', replace: url => events.push(['redirect', url])},
        history: {replaceState: (_, __, url) => events.push(['clear', url])},
        fetch: async (url, options) => {
            events.push(['fetch', url, options]);
            if (networkError) throw Error('offline');
            return {ok};
        }
    });
    return {events, fields};
}
const settled = () => new Promise(resolve => setImmediate(resolve));

test('clear fragment before POST, then enter authenticated page', async () => {
    const p = page('#token=synthetic-one-time-credential');
    await settled();
    assert.equal(p.events[0][0], 'clear');
    const request = p.events[1];
    assert.equal(request[1], '/api/auth');
    assert.equal(request[2].method, 'POST');
    assert.equal(request[2].credentials, 'same-origin');
    assert.equal(JSON.parse(request[2].body).token, 'synthetic-one-time-credential');
    assert.deepEqual(p.events[2], ['redirect', '/']);
    assert.equal(p.fields.accessToken.value, '');
});

test('manual submission clears password and does not redirect on invalid token', async () => {
    const p = page('', false);
    assert.equal(p.events.length, 1);
    p.fields.accessToken.value = 'wrong-secret';
    p.fields.authForm.submit({preventDefault() {}});
    await settled();
    assert.equal(p.fields.accessToken.value, '');
    assert.equal(p.events.some(e => e[0] === 'redirect'), false);
    assert.match(p.fields.authStatus.textContent, /令牌无效/);
});

test('network error shows fixed text without exposing credential', async () => {
    const p = page('#token=synthetic-sensitive-value', true, true);
    await settled();
    assert.equal(p.events.some(e => e[0] === 'redirect'), false);
    assert.match(p.fields.authStatus.textContent, /连接失败/);
    assert.equal(p.fields.authStatus.textContent.includes('synthetic'), false);
});
