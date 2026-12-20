// Headless Chrome CDP end-to-end check for A3/A4 主动关怀 / 定时提醒 in 设置 tab.
// Run: node tools/web_ui_test_a3a4.mjs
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
const PORT = 9335;
const BASE = 'http://127.0.0.1:8000';
const FILE_PAGE = pathToFileURL(path.resolve('server/web/index.html')).href;
const OUT = path.resolve('tools/ui_shots');
fs.mkdirSync(OUT, { recursive: true });
const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-a3a4-test-'));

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
try {
  orig = await brain('/reminders');
} catch (e) {}

async function restoreCare() {
  if (!orig) return;
  const byId = {};
  (orig.tasks || []).forEach((t) => { byId[t.id] = t; });
  const sed = byId.care_sedentary;
  const off = byId.care_offwork;
  try {
    if (sed) {
      await postJson('/reminders/update', { id: 'care_sedentary', enabled: false });
      await postJson('/reminders/update', {
        id: 'care_sedentary', enabled: !!sed.enabled, minutes: sed.minutes,
        start: sed.start || '', end: sed.end || ''
      });
    }
    if (off) {
      await postJson('/reminders/update', { id: 'care_offwork', enabled: false });
      await postJson('/reminders/update', { id: 'care_offwork', enabled: !!off.enabled, time: off.time });
    }
  } catch (e) {}
}
async function deleteCustom(nonBuiltinIds) {
  try {
    const j = await brain('/reminders');
    for (const t of j.tasks || []) {
      if (!t.builtin && !t.source_memory_id) await postJson('/reminders/delete', { id: t.id });
    }
  } catch (e) {}
}

try {
  if (!orig) throw new Error('brain not reachable');
  const origById = {};
  orig.tasks.forEach((t) => { origById[t.id] = t; });
  const sed0 = origById.care_sedentary;
  const off0 = origById.care_offwork;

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
    if (document.readyState !== 'complete' || !$('tabs') || !$('rem-list')) return { blank: true, views: {}, tabsBox: {} };
    return {
      tabOn: [...document.querySelectorAll('#tabs .tab.on')].map(b => b.dataset.tab),
      views: { chat: vis('view-chat'), control: vis('view-control'), status: vis('view-status'), ledger: vis('view-ledger'), settings: vis('view-settings') },
      rem: {
        note: val('rem-note'), count: val('rem-count'),
        sedState: val('rem-sed-state'), sedEnabled: $('rem-sed-enabled').checked, sedMin: $('rem-sed-min').value,
        sedStart: $('rem-sed-start').value, sedEnd: $('rem-sed-end').value,
        sedMsg: val('rem-sed-msg'), sedFireDisabled: $('rem-sed-fire').disabled,
        offState: val('rem-off-state'), offEnabled: $('rem-off-enabled').checked, offTime: $('rem-off-time').value,
        offMsg: val('rem-off-msg'), offDismissDisabled: $('rem-off-dismiss').disabled,
        kind: $('rem-kind').value,
        fieldVis: { msg: vis('rem-message-wrap'), num: vis('rem-num-wrap'), time: vis('rem-time-wrap'), start: vis('rem-start-wrap'), end: vis('rem-end-wrap'), rest: vis('rem-rest-wrap'), annual: vis('rem-annual-wrap') },
        numLabel: val('rem-num-label'), numVal: $('rem-num').value,
        addMsg: val('rem-add-msg'), listMsg: val('rem-msg'),
        cal: {
          month: val('mc-month'),
          cells: document.querySelectorAll('#mc-grid .mc-cell:not(.blank)').length,
          today: document.querySelectorAll('#mc-grid .mc-cell.today').length,
          rem: document.querySelectorAll('#mc-grid .mc-cell.has-rem').length,
          detail: val('mc-detail'),
          marks: [...document.querySelectorAll('#mc-grid .mc-cell.has-rem')].map(c => c.dataset.date + ':' + (c.querySelector('.mc-dot') ? c.querySelector('.mc-dot').className.replace('mc-dot', '').trim() : ''))
        },
        rows: [...document.querySelectorAll('#rem-list .led-row')].map(r => ({
          title: r.querySelector('.led-item').textContent.trim(),
          tags: [...r.querySelectorAll('.tag')].map(t => t.textContent.trim()),
          desc: r.querySelector('.led-date') ? r.querySelector('.led-date').textContent.trim() : '',
          acts: [...r.querySelectorAll('[data-rem-act]')].map(b => b.dataset.remAct + ':' + b.textContent.trim())
        }))
      },
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
      vw: window.innerWidth,
      tabsBox: (() => { const r = $('tabs').getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height), left: Math.round(r.left), right: Math.round(r.right) }; })(),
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
  const setChk = (id, v) => ev(`(() => { const e = document.getElementById(${JSON.stringify(id)}); e.checked = ${v ? 'true' : 'false'}; e.dispatchEvent(new Event('change', { bubbles: true })); return 1; })()`);

  // ============ 1. settings tab renders reminders ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('initial load', async () => { const p = await probe(); return !p.blank && p.tabOn.length === 1; }, 15000);
  await clickTab('设置');
  await waitFor('reminders loaded', async () => { const p = await probe(); return p.views.settings && p.rem.rows.length === orig.tasks.length && /共 \d+ 个/.test(p.rem.note || ''); }, 10000);
  await sleep(300);
  let s = await probe();
  check('reminders: note/count match API', s.rem.count === orig.tasks.length + ' 个' && s.rem.note.includes('共 ' + orig.tasks.length + ' 个'), s.rem.note + ' | ' + s.rem.count);
  check('reminders: sedentary form filled from API', s.rem.sedEnabled === !!sed0.enabled && s.rem.sedMin === String(sed0.minutes) && s.rem.sedStart === sed0.start && s.rem.sedEnd === sed0.end, JSON.stringify([s.rem.sedEnabled, s.rem.sedMin, s.rem.sedStart, s.rem.sedEnd]));
  check('reminders: offwork form filled from API', s.rem.offEnabled === !!off0.enabled && s.rem.offTime === off0.time, s.rem.offEnabled + ' / ' + s.rem.offTime);
  check('reminders: rows rendered with tags, no delete for builtin/synced', s.rem.rows.length === orig.tasks.length && s.rem.rows.every(r => !r.acts.some(a => a.startsWith('delete'))) && orig.tasks.every(t => s.rem.rows.some(r => r.title === t.title && (t.builtin ? r.tags.includes('内置') : r.tags.includes('记忆同步')))), JSON.stringify(s.rem.rows));
  {
    const ty = Number(orig.today.slice(0, 4));
    const tm = Number(orig.today.slice(5, 7));
    check('calendar: current month rendered with today marked', s.rem.cal.month === ty + '年' + tm + '月' && s.rem.cal.cells >= 28 && s.rem.cal.today === 1 && s.rem.cal.detail.length > 0, JSON.stringify(s.rem.cal));
  }
  check('reminders: no embedded secrets', !/sk-[a-zA-Z0-9]{8,}/.test(s.scripts));
  check('reminders: desktop no overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  await shot('a3a4_01_settings_desktop.png');

  // ============ 2. save sedentary (fail local then save + restore) ============
  await setChk('rem-sed-enabled', false);
  await setVal('rem-sed-min', '45');
  await setVal('rem-sed-start', '10:00');
  await setVal('rem-sed-end', '');
  await ev(`(() => { document.getElementById('rem-sed-save').click(); return 1; })()`);
  await sleep(300);
  s = await probe();
  check('sedentary: half window rejected locally', s.rem.sedMsg.includes('同时填写或同时留空'), s.rem.sedMsg);
  await setVal('rem-sed-end', '18:00');
  await ev(`(() => { document.getElementById('rem-sed-save').click(); return 1; })()`);
  await waitFor('sedentary saved', async () => /已保存/.test((await probe()).rem.sedMsg), 8000);
  let api = await brain('/reminders');
  let sed = api.tasks.find(t => t.id === 'care_sedentary');
  check('sedentary: API updated (45m off 10:00-18:00)', sed.minutes === 45 && sed.enabled === false && sed.start === '10:00' && sed.end === '18:00', JSON.stringify([sed.minutes, sed.enabled, sed.start, sed.end]));

  // restore via UI
  await setChk('rem-sed-enabled', !!sed0.enabled);
  await setVal('rem-sed-min', String(sed0.minutes));
  await setVal('rem-sed-start', sed0.start);
  await setVal('rem-sed-end', sed0.end);
  await ev(`(() => { document.getElementById('rem-sed-save').click(); return 1; })()`);
  await waitFor('sedentary restored ui', async () => /已保存/.test((await probe()).rem.sedMsg) && ((await brain('/reminders')).tasks.find(t => t.id === 'care_sedentary').minutes === sed0.minutes), 8000);
  s = await probe();
  check('sedentary: restored state shown', s.rem.sedState.startsWith('下次 ') || s.rem.sedState.includes('关闭'), s.rem.sedState);

  // ============ 3. offwork dismiss + restore ============
  s = await probe();
  check('offwork: dismiss button enabled when not dismissed', s.rem.offDismissDisabled === false && s.rem.offState.startsWith('每天 '), s.rem.offState);
  await ev(`(() => { document.getElementById('rem-off-dismiss').click(); return 1; })()`);
  await waitFor('offwork dismissed', async () => /今晚先不催/.test((await probe()).rem.offMsg), 8000);
  s = await probe();
  api = await brain('/reminders');
  const offD = api.tasks.find(t => t.id === 'care_offwork');
  const today = api.today;
  check('offwork: dismissed today via UI', offD.dismiss_date === today && s.rem.offState === '今晚已放过' && s.rem.offDismissDisabled === true, s.rem.offState + ' | ' + offD.dismiss_date);
  await restoreCare();
  await clickTab('设置');
  await waitFor('offwork restored reload', async () => { const p = await probe(); return !p.rem.offDismissDisabled && p.rem.offState.startsWith('每天 '); }, 8000);
  check('offwork: restored not-dismissed', true, (await probe()).rem.offState);

  // ============ 4. custom reminders via form ============
  await clickTab('设置');
  await sleep(500);
  await setVal('rem-kind', 'once');
  s = await probe();
  check('form: once fields visible', s.rem.fieldVis.msg && s.rem.fieldVis.num && !s.rem.fieldVis.time && !s.rem.fieldVis.start && !s.rem.fieldVis.rest && s.rem.numLabel === '几分钟后' && s.rem.numVal === '10', JSON.stringify(s.rem.fieldVis) + ' ' + s.rem.numLabel);
  await setVal('rem-title', '自动测试提醒');
  await setVal('rem-message', '该喝水啦');
  await setVal('rem-num', '3');
  await ev(`(() => { document.getElementById('rem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('custom once added', async () => /添加成功/.test((await probe()).rem.addMsg) && (await probe()).rem.rows.length === orig.tasks.length + 1, 8000);
  s = await probe();
  api = await brain('/reminders');
  const cOnce = api.tasks.find(t => !t.builtin && t.kind === 'once');
  check('form: once task created', !!cOnce && cOnce.message === '该喝水啦' && cOnce.title === '自动测试提醒' && cOnce.at > Date.now() / 1000 + 120 && cOnce.at < Date.now() / 1000 + 240, JSON.stringify(cOnce && [cOnce.title, cOnce.message, Math.round(cOnce.at - Date.now() / 1000)]));
  check('form: once row shows custom buttons', s.rem.rows.some(r => r.title === '自动测试提醒' && r.acts.some(a => a.startsWith('delete:'))), JSON.stringify(s.rem.rows.find(r => r.title === '自动测试提醒')));

  await setVal('rem-kind', 'daily');
  s = await probe();
  check('form: daily fields visible', s.rem.fieldVis.msg && !s.rem.fieldVis.num && s.rem.fieldVis.time && !s.rem.fieldVis.start && !s.rem.fieldVis.rest, JSON.stringify(s.rem.fieldVis));
  await setVal('rem-time', '09:15');
  await setVal('rem-title', '自动每天');
  await setVal('rem-message', '每天测试播报');
  await ev(`(() => { document.getElementById('rem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('custom daily added', async () => { const p = await probe(); return p.rem.rows.length === orig.tasks.length + 2 && /自动每天/.test(p.rem.addMsg); }, 8000);
  api = await brain('/reminders');
  const cDaily = api.tasks.find(t => !t.builtin && t.kind === 'daily');
  check('form: daily task created', !!cDaily && cDaily.time === '09:15' && cDaily.message === '每天测试播报', JSON.stringify(cDaily && [cDaily.time, cDaily.message]));

  await setVal('rem-kind', 'interval');
  s = await probe();
  check('form: interval fields visible', s.rem.fieldVis.msg && s.rem.fieldVis.num && !s.rem.fieldVis.time && s.rem.fieldVis.start && s.rem.fieldVis.end && s.rem.numLabel === '间隔分钟', JSON.stringify(s.rem.fieldVis) + ' ' + s.rem.numLabel);
  await setVal('rem-title', '自动间隔');
  await setVal('rem-num', '30');
  await setVal('rem-message', '起来活动一下');
  await ev(`(() => { document.getElementById('rem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('custom interval added', async () => { const p = await probe(); return p.rem.rows.length === orig.tasks.length + 3 && /自动间隔/.test(p.rem.addMsg); }, 8000);

  await setVal('rem-kind', 'pomodoro');
  s = await probe();
  check('form: pomodoro fields visible', !s.rem.fieldVis.msg && s.rem.fieldVis.num && !s.rem.fieldVis.time && !s.rem.fieldVis.start && s.rem.fieldVis.rest && s.rem.numLabel === '专注分钟', JSON.stringify(s.rem.fieldVis) + ' ' + s.rem.numLabel);
  await setVal('rem-title', '自动番茄');
  await setVal('rem-num', '20');
  await setVal('rem-rest', '7');
  await ev(`(() => { document.getElementById('rem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('custom pomodoro added', async () => { const p = await probe(); return p.rem.rows.length === orig.tasks.length + 4 && /自动番茄/.test(p.rem.addMsg); }, 8000);
  api = await brain('/reminders');
  const cPom = api.tasks.find(t => !t.builtin && t.kind === 'pomodoro');
  check('form: pomodoro task created', !!cPom && cPom.minutes === 20 && cPom.rest === 7 && cPom.phase === 'work', JSON.stringify(cPom && [cPom.minutes, cPom.rest, cPom.phase]));

  // annual (birthday) via form + mini calendar mark
  await setVal('rem-kind', 'annual');
  s = await probe();
  check('form: annual fields visible', s.rem.fieldVis.msg && !s.rem.fieldVis.num && s.rem.fieldVis.time && s.rem.fieldVis.annual && !s.rem.fieldVis.start && !s.rem.fieldVis.rest, JSON.stringify(s.rem.fieldVis));
  await setVal('rem-occasion', 'birthday');
  await setVal('rem-month', '2');
  await setVal('rem-day', '12');
  await setChk('rem-lunar', false);
  await setVal('rem-time', '09:00');
  await setVal('rem-title', '自动生日');
  await setVal('rem-message', '');
  await ev(`(() => { document.getElementById('rem-add-form').requestSubmit(); return 1; })()`);
  await waitFor('custom annual added', async () => { const p = await probe(); return p.rem.rows.length === orig.tasks.length + 5 && /自动生日/.test(p.rem.addMsg); }, 8000);
  api = await brain('/reminders');
  const cAnn = api.tasks.find(t => t.title === '自动生日');
  check('form: annual task created (gregorian default)', !!cAnn && cAnn.kind === 'annual' && cAnn.month === 2 && cAnn.day === 12 && cAnn.lunar === false && cAnn.occasion === 'birthday' && cAnn.screen === 'birthday' && cAnn.time === '09:00', JSON.stringify(cAnn && [cAnn.month, cAnn.day, cAnn.lunar, cAnn.occasion, cAnn.screen, cAnn.time]));
  // jump mini calendar to the month of next_date and check the mark
  const ny = Number(cAnn.next_date.slice(0, 4));
  const nm = Number(cAnn.next_date.slice(5, 7));
  const deltaM = (ny - Number(orig.today.slice(0, 4))) * 12 + (nm - Number(orig.today.slice(5, 7)));
  for (let i = 0; i < Math.abs(deltaM); i++) {
    await ev(`(() => { document.querySelector('[data-cal-nav="${deltaM > 0 ? 1 : -1}"]').click(); return 1; })()`);
  }
  await sleep(200);
  s = await probe();
  check('calendar: annual birthday marked in next month', s.rem.cal.month === ny + '年' + nm + '月' && s.rem.cal.marks.some(m => m === cAnn.next_date + ':bday'), JSON.stringify(s.rem.cal));
  const feb12 = await ev(`(() => { const c = document.querySelector('#mc-grid .mc-cell[data-date="${cAnn.next_date}"]'); if (!c) return ''; c.click(); return document.getElementById('mc-detail').textContent.trim(); })()`);
  check('calendar: clicking marked day shows detail', feb12.includes('自动生日') && feb12.includes('公历2月12日'), feb12);
  await shot('a3a4_02_settings_with_custom.png');

  // row toggle off/on (自动每天)
  await ev(`(() => { const r = [...document.querySelectorAll('#rem-list .led-row')].find(x => x.querySelector('.led-item').textContent === '自动每天'); r.querySelector('[data-rem-act="toggle"]').click(); return 1; })()`);
  await waitFor('row toggle off', async () => /已关闭这条提醒/.test((await probe()).rem.listMsg), 8000);
  api = await brain('/reminders');
  check('row toggle off persisted', api.tasks.find(t => t.title === '自动每天').enabled === false);
  await ev(`(() => { const r = [...document.querySelectorAll('#rem-list .led-row')].find(x => x.querySelector('.led-item').textContent === '自动每天'); r.querySelector('[data-rem-act="toggle"]').click(); return 1; })()`);
  await waitFor('row toggle on', async () => /已开启这条提醒/.test((await probe()).rem.listMsg), 8000);
  api = await brain('/reminders');
  check('row toggle on persisted', api.tasks.find(t => t.title === '自动每天').enabled === true);

  // fire via row button (久坐提醒) -> message text appears in rem-msg
  await ev(`(() => { const r = [...document.querySelectorAll('#rem-list .led-row')].find(x => x.querySelector('.led-item').textContent === '久坐提醒'); r.querySelector('[data-rem-act="fire"]').click(); return 1; })()`);
  await waitFor('row fire done', async () => /(已推到板子|本机试听)/.test((await probe()).rem.listMsg), 30000);
  s = await probe();
  check('row fire shows line', /奶茶|坐|歇/.test(s.rem.listMsg), s.rem.listMsg);

  // care fire buttons (offwork)
  await ev(`(() => { document.getElementById('rem-off-fire').click(); return 1; })()`);
  await waitFor('offwork fire done', async () => /(已推到板子|本机试听)/.test((await probe()).rem.offMsg), 30000);
  s = await probe();
  check('offwork fire shows angry line', /加班|回家|收拾/.test(s.rem.offMsg), s.rem.offMsg);

  // delete custom rows via UI
  await ev(`(() => { const b = [...document.querySelectorAll('#rem-list [data-rem-act="delete"]')][0]; if (b) b.click(); return 1; })()`);
  await waitFor('first custom deleted', async () => (await probe()).rem.rows.length === orig.tasks.length + 4 && /已删除提醒/.test((await probe()).rem.listMsg), 8000);
  for (let i = 0; i < 5; i++) {
    const left = await ev(`(() => { const b = [...document.querySelectorAll('#rem-list [data-rem-act="delete"]')][0]; if (!b) return 0; b.click(); return 1; })()`);
    if (!left) break;
    await sleep(500);
  }
  await waitFor('custom rows cleared', async () => (await probe()).rem.rows.length === orig.tasks.length, 8000);
  api = await brain('/reminders');
  check('cleanup: only builtin (+synced) tasks left in API', api.tasks.length === orig.tasks.length && api.tasks.every(t => t.builtin || t.source_memory_id), api.tasks.map(t => t.id));

  // ============ 5. mobile 390 ============
  await S('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(700);
  await clickTab('设置');
  await sleep(600);
  s = await probe();
  check('mobile settings: no overflow, tabs fit, care visible', s.overflowX <= 0 && s.tabsBox.w <= s.vw && s.tabsBox.right <= s.vw && s.views.settings && s.rem.rows.length === orig.tasks.length, JSON.stringify({ overflowX: s.overflowX, tabs: s.tabsBox, vw: s.vw, rows: s.rem.rows.length }));
  await shot('a3a4_03_mobile_settings.png');
  await S('Emulation.clearDeviceMetricsOverride');
  await sleep(400);

  // ============ 6. offline file:// ============
  await S('Page.navigate', { url: FILE_PAGE });
  await waitFor('file offline', async () => { const p = await probe(); return !p.blank; }, 15000);
  await sleep(500);
  await clickTab('设置');
  await sleep(400);
  s = await probe();
  const offlineList = await ev(`(() => { const e = document.getElementById('rem-list'); return e ? e.textContent.trim() : ''; })()`);
  check('file:// settings: reminders offline hint, no crash', s.views.settings && s.rem.rows.length === 0 && /本地服务未启动/.test(offlineList), offlineList);

  // ============ 7. back online: state restored ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('online again', async () => { const p = await probe(); return !p.blank && p.tabOn.length === 1; }, 15000);
  await sleep(600);
  const endApi = await brain('/reminders');
  const sedEnd = endApi.tasks.find(t => t.id === 'care_sedentary');
  const offEnd = endApi.tasks.find(t => t.id === 'care_offwork');
  check('care clean after test run', sedEnd.enabled === sed0.enabled && sedEnd.minutes === sed0.minutes && sedEnd.start === sed0.start && sedEnd.end === sed0.end && offEnd.enabled === off0.enabled && offEnd.time === off0.time && offEnd.dismiss_date === '', JSON.stringify([sedEnd.enabled, sedEnd.minutes, sedEnd.start, sedEnd.end, offEnd.enabled, offEnd.time, offEnd.dismiss_date]));
  check('no page errors', pageErrors.length === 0, JSON.stringify(pageErrors));
} catch (e) {
  failed++;
  console.log('TEST ABORTED:', e && e.stack || e);
} finally {
  await deleteCustom();
  await restoreCare();
  try { chrome.kill(); } catch {}
  await sleep(300);
  try { fs.rmSync(userDir, { recursive: true, force: true }); } catch {}
  console.log(failed ? `\nRESULT: ${failed} FAILED` : '\nRESULT: ALL PASSED');
  process.exit(failed ? 1 : 0);
}
