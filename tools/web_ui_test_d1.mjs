// Headless Chrome CDP end-to-end check for D1 长期记忆 in 设置 tab.
// Run: node tools/web_ui_test_d1.mjs
import { spawn } from 'node:child_process';
import { setTimeout as sleep } from 'node:timers/promises';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { pathToFileURL } from 'node:url';

const CHROME = process.env.CHROME || ({
  win32: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  darwin: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
}[process.platform] || 'google-chrome');
const PORT = 9336;
const BASE = 'http://127.0.0.1:8000';
const FILE_PAGE = pathToFileURL(path.resolve('server/web/index.html')).href;
const OUT = path.resolve('tools/ui_shots');
fs.mkdirSync(OUT, { recursive: true });
const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-d1-test-'));

const chrome = spawn(CHROME, [
  '--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${userDir}`,
  '--no-first-run', '--no-default-browser-check', '--disable-gpu', '--hide-scrollbars',
  '--window-size=1440,900', '--mute-audio', '--autoplay-policy=no-user-gesture-required',
  'about:blank'
], { stdio: 'ignore' });

let failed = 0;
function check(name, cond, detail) {
  if (cond) console.log('PASS', name, detail === undefined ? '' : detail);
  else { failed++; console.log('FAIL', name, detail === undefined ? '' : detail); }
}
const brain = async (p) => (await fetch(BASE + p, { cache: 'no-store' })).json();
const postJson = async (p, obj) => (await fetch(BASE + p, {
  method: 'POST', headers: { 'Content-Type': 'application/json; charset=utf-8' }, body: JSON.stringify(obj)
})).json();

let orig = null;
try { orig = await brain('/memory'); } catch (e) {}
const initIds = new Set(((orig && orig.items) || []).map((x) => x.id));
async function cleanupMem() {
  try {
    const j = await brain('/memory');
    for (const it of j.items || []) {
      if (!initIds.has(it.id)) await postJson('/memory/delete', { id: it.id });
    }
  } catch (e) {}
}

try {
  if (!orig) throw new Error('brain not reachable');
  let wsUrl = null;
  for (let i = 0; i < 60 && !wsUrl; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      wsUrl = (await r.json()).webSocketDebuggerUrl;
    } catch { await sleep(200); }
  }
  if (!wsUrl) throw new Error('chrome devtools not reachable');

  const ws = new WebSocket(wsUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let seq = 0;
  const pending = new Map();
  const listeners = [];
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const { res, rej } = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) rej(new Error(JSON.stringify(m.error))); else res(m.result);
    } else {
      for (const l of listeners) l(m);
    }
  };
  function send(method, params = {}, sessionId) {
    const id = ++seq;
    ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
    return new Promise((res, rej) => pending.set(id, { res, rej }));
  }
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
  const S = (m, p) => send(m, p, sessionId);
  await S('Page.enable'); await S('Runtime.enable'); await S('Log.enable');

  const pageErrors = [];
  listeners.push((m) => {
    if (m.method === 'Page.javascriptDialogOpening') {
      send('Page.handleJavaScriptDialog', { accept: true }, m.sessionId || sessionId).catch(() => {});
      console.log('  (dialog accepted:', m.params.message, ')');
    }
    if (m.method === 'Runtime.exceptionThrown') {
      pageErrors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    }
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
      pageErrors.push(m.params.args.map((a) => a.value ?? a.description).join(' '));
    }
  });

  async function ev(expr) {
    const r = await S('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error('eval: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result.value;
  }
  async function waitFor(desc, fn, timeout = 15000, interval = 200) {
    const t0 = Date.now();
    let last;
    while (Date.now() - t0 < timeout) {
      last = await fn();
      if (last) return last;
      await sleep(interval);
    }
    throw new Error('timeout waiting for ' + desc);
  }
  const probeFn = `() => {
    const $ = id => document.getElementById(id);
    const vis = (id) => { const e = document.getElementById(id); return !!e && !e.classList.contains('hidden'); };
    const val = id => ($(id) ? $(id).textContent.trim() : null);
    if (document.readyState !== 'complete' || !$('tabs') || !$('mem-list')) return { blank: true, views: {}, tabsBox: {} };
    return {
      tabOn: [...document.querySelectorAll('#tabs .tab.on')].map(b => b.dataset.tab),
      views: { chat: vis('view-chat'), control: vis('view-control'), status: vis('view-status'), ledger: vis('view-ledger'), settings: vis('view-settings') },
      mem: {
        note: val('mem-note'), count: val('mem-count'),
        kind: $('mem-kind').value, text: $('mem-text').value, addMsg: val('mem-add-msg'), listMsg: val('mem-msg'),
        empty: (() => { const e = document.querySelector('#mem-list .led-empty'); return e ? e.textContent.trim() : ''; })(),
        rows: [...document.querySelectorAll('#mem-list .mem-row')].map(r => ({
          kind: r.querySelector('.tag').textContent.trim(),
          tags: [...r.querySelectorAll('.tag')].map(t => t.textContent.trim()),
          text: r.querySelector('.mem-text').textContent.trim(),
          del: !!r.querySelector('[data-mem-del]')
        }))
      },
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
      vw: window.innerWidth,
      scripts: [...document.scripts].map(s => s.textContent || '').join('\\n')
    };
  }`;
  const probe = () => ev(`(${probeFn})()`);
  async function shot(name, full = true) {
    let params = { format: 'png' };
    if (full) {
      const m = await S('Page.getLayoutMetrics');
      const w = Math.ceil(m.cssContentSize.width), h = Math.ceil(m.cssContentSize.height);
      params = { format: 'png', clip: { x: 0, y: 0, width: w, height: h, scale: 1 }, captureBeyondViewport: true };
    }
    const r = await S('Page.captureScreenshot', params);
    fs.writeFileSync(path.join(OUT, name), Buffer.from(r.data, 'base64'));
    console.log('  shot ->', path.join('tools/ui_shots', name));
  }
  async function clickTab(name) {
    const ok = await ev(`(() => { const b = [...document.querySelectorAll('#tabs .tab')].find(x => x.textContent.trim() === ${JSON.stringify(name)}); if (!b) return false; b.click(); return true; })()`);
    if (!ok) throw new Error('tab not found: ' + name);
    await sleep(250);
  }
  const setVal = (id, v) => ev(`(() => { const e = document.getElementById(${JSON.stringify(id)}); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); return 1; })()`);

  // ============ 1. settings tab renders memory list ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('initial load', async () => { const p = await probe(); return !p.blank && p.tabOn.length === 1; }, 15000);
  await clickTab('设置');
  await waitFor('memory loaded', async () => {
    const p = await probe();
    return p.views.settings && p.mem.note === orig.items.length + ' 条' && p.mem.rows.length === orig.items.length;
  }, 10000);
  await sleep(300);
  let s = await probe();
  check('memory: note matches API count', s.mem.note === orig.items.length + ' 条', s.mem.note);
  check('memory: no embedded secrets', !/sk-[a-zA-Z0-9]{8,}/.test(s.scripts));
  check('memory: desktop no overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  await shot('d1_01_settings_desktop.png');

  // ============ 2. add via form ============
  await setVal('mem-kind', 'pref');
  await setVal('mem-text', 'D1测试 爱吃火锅');
  await ev(`(() => { document.getElementById('mem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('memory added', async () => /已记住/.test((await probe()).mem.addMsg), 8000);
  s = await probe();
  let api = await brain('/memory');
  let added = api.items.find((x) => x.text === 'D1测试 爱吃火锅');
  check('memory: add row in UI', s.mem.rows.some((r) => r.text === 'D1测试 爱吃火锅' && r.kind === '偏好' && r.del), JSON.stringify(s.mem.rows));
  check('memory: add persisted via API', !!added && added.kind === 'pref' && added.source === 'web', added && added.id);
  check('memory: text input cleared + msg', s.mem.text === '' && s.mem.addMsg.includes('爱吃火锅'), s.mem.addMsg);
  await shot('d1_02_settings_with_memory.png');

  // duplicate + local validation
  await setVal('mem-kind', 'date');
  await setVal('mem-text', 'D1测试 爱吃火锅');
  await ev(`(() => { document.getElementById('mem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('memory dup msg', async () => /已经记过/.test((await probe()).mem.addMsg), 8000);
  s = await probe();
  api = await brain('/memory');
  check('memory: duplicate not inserted twice', api.items.filter((x) => x.text === 'D1测试 爱吃火锅').length === 1 && s.mem.addMsg.includes('已经记过'), s.mem.addMsg);
  await setVal('mem-text', '');
  await ev(`(() => { document.getElementById('mem-add-form').requestSubmit(); return 1; })()`);
  await sleep(300);
  s = await probe();
  check('memory: empty text rejected locally', s.mem.addMsg.includes('先填'), s.mem.addMsg);

  // add date item
  await setVal('mem-kind', 'date');
  await setVal('mem-text', 'D1测试 生日是5月20号');
  await ev(`(() => { document.getElementById('mem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('date memory added', async () => (await probe()).mem.rows.some((r) => r.text === 'D1测试 生日是5月20号'), 8000);
  s = await probe();
  check('memory: date kind tag', s.mem.rows.some((r) => r.text === 'D1测试 生日是5月20号' && r.kind === '重要日期'), JSON.stringify(s.mem.rows.map((r) => r.kind)));

  // ============ 3. delete via row button ============
  const beforeDel = (await brain('/memory')).count;
  await ev(`(() => { const row = [...document.querySelectorAll('#mem-list .mem-row')].find(r => r.querySelector('.mem-text').textContent === 'D1测试 生日是5月20号'); if (!row) return 0; row.querySelector('[data-mem-del]').click(); return 1; })()`);
  await waitFor('memory deleted', async () => /忘掉/.test((await probe()).mem.listMsg) && !(await probe()).mem.rows.some((r) => r.text === 'D1测试 生日是5月20号'), 8000);
  api = await brain('/memory');
  check('memory: delete removed via API', api.count === beforeDel - 1 && !api.items.some((x) => x.text === 'D1测试 生日是5月20号'), api.count);

  // ============ 4. mobile 390px ============
  await S('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('mobile load', async () => { const p = await probe(); return !p.blank && p.tabOn.length === 1; }, 15000);
  await clickTab('设置');
  await waitFor('mobile memory loaded', async () => (await probe()).mem.rows.length === (await brain('/memory')).count, 10000);
  await sleep(300);
  s = await probe();
  check('memory mobile: no horizontal overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  check('memory mobile: rows visible with delete', s.mem.rows.length >= 1 && s.mem.rows.every((r) => r.del && r.text.length > 0), JSON.stringify(s.mem.rows));
  await shot('d1_03_mobile_settings.png');
  await S('Emulation.clearDeviceMetricsOverride');

  // ============ 5. file:// offline ============
  await S('Page.navigate', { url: FILE_PAGE });
  await waitFor('file load', async () => { const p = await probe(); return !p.blank && p.tabOn.length === 1; }, 15000);
  await clickTab('设置');
  await sleep(600);
  s = await probe();
  check('memory file://: offline hint, no crash', s.mem.rows.length === 0 && s.mem.empty.includes('本地服务未启动') && s.mem.note === '未加载', s.mem.empty + ' | ' + s.mem.note);

  check('no page errors', pageErrors.length === 0, JSON.stringify(pageErrors));
} catch (e) {
  failed++;
  console.log('TEST ABORTED:', e && e.stack || e);
} finally {
  await cleanupMem();
  try { chrome.kill(); } catch {}
  await sleep(300);
  try { fs.rmSync(userDir, { recursive: true, force: true }); } catch {}
  console.log(failed ? `\nRESULT: ${failed} FAILED` : '\nRESULT: ALL PASSED');
  process.exit(failed ? 1 : 0);
}
