// Headless Chrome CDP end-to-end check for the 调试 (6th) tab in server/web.
// Run: node tools/web_ui_test_debug.mjs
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
const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-debug-test-'));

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
const apiSnapshot = async () => {
  const [status, reminders, memory, ledger, settings] = await Promise.all([
    brain('/status'), brain('/reminders'), brain('/memory'), brain('/ledger/summary'), brain('/settings')
  ]);
  return {
    raw: { status, reminders, memory, ledger, settings },
    state: {
      remIds: (reminders.tasks || []).map(t => t.id).sort(),
      memory: (memory.items || []).map(m => [m.id, m.kind, m.text]),
      ledger: ledger.entries || [],
      ledgerTotals: [ledger.today_total, ledger.month_total],
      city: settings.city,
      voice: settings.voice
    }
  };
};

let api0 = null;
try {
  try {
    api0 = await apiSnapshot();
  } catch (e) {}
  if (!api0) throw new Error('brain not reachable');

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
  await S('Page.bringToFront');
  try {
    await send('Browser.grantPermissions', {
      origin: BASE, permissions: ['clipboardReadWrite', 'clipboardSanitizedWrite']
    });
  } catch (e) { console.log('  (clipboard permission grant skipped:', e.message + ')'); }

  const pageErrors = [];
  listeners.push((m) => {
    if (m.method === 'Page.javascriptDialogOpening') {
      send('Page.handleJavaScriptDialog', { accept: false }, m.sessionId || sessionId).catch(() => {});
      console.log('  (unexpected dialog dismissed:', m.params.message, ')');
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
    if (document.readyState !== 'complete' || !$('tabs') || !$('dbg-log')) return { blank: true, views: {}, tabsBox: {}, dbg: {} };
    const items = [...document.querySelectorAll('#dbg-log .dbg-item')].map(it => ({
      text: it.querySelector('.log-text') ? it.querySelector('.log-text').textContent.trim() : '',
      tag: it.querySelector('.tag') ? it.querySelector('.tag').textContent.trim() : '',
      status: it.querySelector('.dbg-status') ? it.querySelector('.dbg-status').textContent.trim() : '',
      statusCls: it.querySelector('.dbg-status') ? it.querySelector('.dbg-status').className : '',
      reply: it.querySelector('.log-reply') ? it.querySelector('.log-reply').textContent.trim() : '',
      acts: [...it.querySelectorAll('.dbg-act')].map(b => b.textContent.trim()),
      raw: it.querySelector('.dbg-raw pre') ? it.querySelector('.dbg-raw pre').textContent : '',
      rawOpen: !!(it.querySelector('.dbg-raw') && it.querySelector('.dbg-raw').open)
    }));
    return {
      tabOn: [...document.querySelectorAll('#tabs .tab.on')].map(b => b.dataset.tab),
      tabs: [...document.querySelectorAll('#tabs .tab')].map(b => b.textContent.trim()),
      views: { chat: vis('view-chat'), control: vis('view-control'), status: vis('view-status'), ledger: vis('view-ledger'), settings: vis('view-settings'), debug: vis('view-debug') },
      dbg: {
        chip: val('dbg-state'), chipCls: $('dbg-state') ? $('dbg-state').className : '',
        note: val('dbg-mode-note'),
        modeOn: [...document.querySelectorAll('#dbg-mode .seg-btn.on')].map(b => b.dataset.dbgMode),
        modeBtns: [...document.querySelectorAll('#dbg-mode .seg-btn')].map(b => b.dataset.dbgMode + ':' + b.textContent.trim()),
        groups: [...document.querySelectorAll('#dbg-catalog .dbg-group')].map(g => ({
          title: g.querySelector('.group-title') ? g.querySelector('.group-title').textContent.trim() : '',
          danger: g.classList.contains('danger'),
          say: [...g.querySelectorAll('[data-dbg-say]')].map(b => b.dataset.dbgSay),
          dangerBtns: [...g.querySelectorAll('.dbg-btn.danger')].map(b => b.dataset.dbgSay),
          confirms: [...g.querySelectorAll('[data-dbg-say]')].filter(b => b.dataset.confirm).map(b => b.dataset.dbgSay + ' => ' + b.dataset.confirm)
        })),
        count: val('dbg-count'),
        empty: !!$('dbg-empty') && $('dbg-log').contains($('dbg-empty')),
        items: items,
        inputPlaceholder: $('dbg-input') ? $('dbg-input').placeholder : '',
        catalogCols: getComputedStyle($('dbg-catalog')).gridTemplateColumns.split(' ').filter(x => x).length,
        formFits: (() => { const f = $('dbg-form').getBoundingClientRect(); const s = $('dbg-send').getBoundingClientRect(); return Math.round(s.right) <= Math.round(f.right) + 1 && Math.round(f.right) <= window.innerWidth; })(),
        logScrollable: $('dbg-log').scrollHeight >= $('dbg-log').clientHeight
      },
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
      vw: window.innerWidth,
      tabsBox: (() => { const r = $('tabs').getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height), left: Math.round(r.left), right: Math.round(r.right) }; })(),
      tabRects: [...document.querySelectorAll('#tabs .tab')].map(b => { const r = b.getBoundingClientRect(); return { t: b.textContent.trim(), top: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height), right: Math.round(r.right) }; }),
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
  async function clickMode(mode) {
    const ok = await ev(`(() => { const b = document.querySelector('#dbg-mode [data-dbg-mode="${mode}"]'); if (!b) return false; b.click(); return true; })()`);
    if (!ok) throw new Error('mode button not found: ' + mode);
    await sleep(200);
  }
  async function clickSay(say) {
    const ok = await ev(`(() => { const b = [...document.querySelectorAll('#dbg-catalog [data-dbg-say]')].find(x => x.dataset.dbgSay === ${JSON.stringify(say)}); if (!b) return false; b.click(); return true; })()`);
    if (!ok) throw new Error('trigger button not found: ' + say);
  }
  async function waitItems(n, timeout = 20000) {
    await waitFor(`${n} debug log item(s) done`, async () => {
      const p = await probe();
      const it = p.dbg.items || [];
      return it.length === n && !/发送中/.test(it[it.length - 1].status);
    }, timeout);
    return probe();
  }
  async function installFetchSpy() {
    await ev(`(() => {
      if (!window.__origFetch) window.__origFetch = window.fetch.bind(window);
      window.fetch = function (u, o) {
        (window.__fetchLog = window.__fetchLog || []).push(String(u));
        return window.__origFetch(u, o);
      };
      window.__fetchLog = [];
      return 1;
    })()`);
  }
  function parseRaw(it) {
    try { return JSON.parse(it.raw); } catch (e) { return null; }
  }
  const checkFetchLog = async () => ev(`window.__fetchLog || []`);

  // ============ 1. load & tab layout ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('initial load', async () => { const p = await probe(); return !p.blank && p.tabOn.length === 1; }, 15000);
  await clickTab('调试');
  await waitFor('debug tab ready', async () => {
    const p = await probe();
    return p.tabOn.join() === 'debug' && p.views.debug && !/等待/.test(p.dbg.chip || '');
  }, 10000);
  await sleep(300);
  let s = await probe();
  check('6 tabs rendered in order', s.tabs.join(',') === '线上聊天,控制聊天,状态,账本,设置,调试', s.tabs.join(','));
  check('debug tab active, only debug view visible', s.tabOn.join() === 'debug' && s.views.debug && !s.views.chat && !s.views.control && !s.views.status && !s.views.ledger && !s.views.settings, JSON.stringify(s.views));
  check('no embedded secrets in web scripts', !/sk-[a-zA-Z0-9]{8,}/.test(s.scripts));
  check('desktop: no horizontal overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  check('catalog: 11 groups', s.dbg.groups.length === 11, s.dbg.groups.map(g => g.title).join(' / '));
  const allSay = s.dbg.groups.flatMap(g => g.say);
  check('catalog: 65 trigger buttons, unique', allSay.length === 65 && new Set(allSay).size === 65, 'count=' + allSay.length + ' unique=' + new Set(allSay).size);
  const expectPhrases = ['开灯', '关灯', '先去睡觉', '醒醒', '大声点', '小声点', '下一首', '别放了', '随便放首歌',
    '十分钟后提醒我喝水', '每天八点提醒我吃药', '每隔30分钟提醒我站起来活动', '明天早上九点提醒我开会',
    '2月12号提醒我过生日', '农历三月初三提醒我过生日', '来一个25分钟的番茄钟', '结束番茄钟', '我的提醒有哪些',
    '今天几号', '今天星期几', '现在几点了', '今年是哪一年', '看看这个月的日历',
    '我在哪个地区', '我想去旅游', '周末去哪玩',
    '从家到公司怎么走', '从唐山到北京开车多久', '从学校到火车站坐公交', '从唐山到北京步行多久',
    '今天天气怎么样', '明天天气怎么样', '明天要带伞吗', '后天保定天气', '把城市改成保定', '把城市改成唐山',
    '奶茶 22', '打车 28 块', '午饭花了 35', '今天花了多少钱', '账本',
    '记住我喜欢喝冰美式', '记住我生日是五月二十号', '你记得我什么', '忘掉我喜欢喝冰美式',
    '来玩猜拳', '石头', '剪刀', '布', '猜数字', '不玩了', '讲个睡前故事', '讲个笑话', '再讲一个',
    '夸夸我', '我有点累了', '推荐首歌', '你好呀',
    '今天有什么新闻', '贵州茅台股价', '今天大盘怎么样', '现在金价多少', '帮我搜一下马斯克是谁',
    '取消所有提醒', '清空所有记忆'];
  check('catalog: all expected trigger phrases present', expectPhrases.every(x => allSay.includes(x)), expectPhrases.filter(x => !allSay.includes(x)).join(','));
  const dangerGroup = s.dbg.groups.find(g => g.danger);
  check('catalog: danger group has exactly 2 confirmed commands', s.dbg.groups.filter(g => g.danger).length === 1 && !!dangerGroup &&
    dangerGroup.dangerBtns.join(',') === '取消所有提醒,清空所有记忆' &&
    dangerGroup.confirms.length === 2 && dangerGroup.confirms.every(c => c.includes('确定发送')) &&
    dangerGroup.confirms[0].includes('自定义提醒') && dangerGroup.confirms[1].includes('不可恢复'), JSON.stringify(dangerGroup && dangerGroup.confirms));
  check('catalog: only danger commands carry confirm', s.dbg.groups.every(g => g.say.every(x => {
    const c = g.confirms.some(z => z.startsWith(x + ' => '));
    return dangerGroup.dangerBtns.includes(x) ? c : !c;
  })));

  // ============ 2. default mode (board) uses live status ============
  const st0 = api0.raw.status;
  const expChip0 = !st0.online ? '服务在线 · 板子离线' : (st0.sleeping ? '板子在线 · 睡觉中' : '板子在线 · 可推送');
  check('default mode is board (/web/send)', s.dbg.modeOn.join() === 'board' && s.dbg.modeBtns.length === 2 && s.dbg.modeBtns[0].includes('推给板子') && s.dbg.modeBtns[1].includes('只测大脑'), s.dbg.modeBtns.join(' | ') + ' on=' + s.dbg.modeOn.join());
  check('board mode chip matches live board status', s.dbg.chip === expChip0, s.dbg.chip + ' expected=' + expChip0);
  if (st0.online && st0.sleeping) {
    check('board mode note warns brain sleeping', (s.dbg.note || '').includes('板子正在睡觉') && (s.dbg.note || '').includes('醒醒'), s.dbg.note);
  } else {
    check('board mode note describes push+history', (s.dbg.note || '').includes('推给板子') && (s.dbg.note || '').includes('对话记忆'), s.dbg.note);
  }
  check('log initially empty with placeholder', s.dbg.empty === true && s.dbg.items.length === 0 && s.dbg.count === '0 条');

  // ============ 3. brain mode (/text): real trigger, raw JSON, copy, retry, custom ============
  await installFetchSpy();
  await clickMode('brain');
  s = await probe();
  check('brain mode selected: chip/note/localStorage', s.dbg.modeOn.join() === 'brain' && s.dbg.chip === '服务在线 · 仅测大脑' && (s.dbg.note || '').includes('不推板子') && (await ev(`localStorage.getItem('xqq_debug_mode')`)) === 'brain', s.dbg.chip + ' | ' + s.dbg.note);
  await ev(`window.__fetchLog = []`);
  await clickSay('今天几号');
  s = await waitItems(1);
  let it = s.dbg.items[0];
  let raw = parseRaw(it);
  check('brain trigger: log entry rendered', it.text === '今天几号' && it.tag === '/text' && it.statusCls.includes('ok') && s.dbg.count === '1 条' && s.dbg.empty === false, JSON.stringify([it.text, it.tag, it.status, s.dbg.count]));
  check('brain trigger: summary has kind/action/audios/timing', it.status.includes('kind=calendar') && it.status.includes('action=none') && it.status.includes('audios=1') && it.status.includes('brain=') && it.status.includes('往返 '), it.status);
  check('brain trigger: reply shown from real brain', it.reply.startsWith('小千千：') && it.reply.includes('年') && /\d+月\d+日/.test(it.reply), it.reply);
  check('brain trigger: raw JSON matches response shape', !!raw && raw.ok === 1 && raw.kind === 'calendar' && raw.action === 'none' && raw.text === '今天几号' && Array.isArray(raw.audios) && raw.audios.length === 1 && typeof raw.reply === 'string' && raw.delivered === undefined && raw.timing && typeof raw.timing.brain === 'number', JSON.stringify(raw && { ok: raw.ok, kind: raw.kind, action: raw.action, audios: raw.audios.length, timing: raw.timing, delivered: raw.delivered }));
  check('brain trigger: raw details collapsed with action buttons', it.rawOpen === false && it.acts.join(',') === '再发一次,复制 JSON', it.acts.join(','));
  check('brain trigger: only /text was called, never web/send', JSON.stringify((await checkFetchLog()).filter(u => /text|web\/send/.test(u))) === JSON.stringify(['text']), JSON.stringify(await checkFetchLog()));
  await ev(`(() => { document.querySelector('#dbg-log .dbg-item:last-child .dbg-raw summary').click(); return 1; })()`);
  s = await probe();
  check('raw JSON details expand on click', s.dbg.items[0].rawOpen === true);
  await ev(`(() => { document.querySelector('#dbg-log .dbg-item:last-child [data-dbg-copy]').click(); return 1; })()`);
  await waitFor('copy button feedback', async () => { const p = await probe(); return p.dbg.items[0].acts.includes('已复制') || p.dbg.items[0].acts.includes('复制失败'); }, 4000);
  s = await probe();
  const copiedOk = s.dbg.items[0].acts.includes('已复制');
  let clip = '';
  try { clip = await ev(`navigator.clipboard.readText()`); } catch (e) { clip = 'ERR:' + e.message; }
  check('copy JSON: button confirms and clipboard holds exact raw JSON', copiedOk && clip.replace(/\r\n/g, '\n') === it.raw, 'btn=' + s.dbg.items[0].acts.join(',') + ' clipLen=' + clip.length + ' rawLen=' + it.raw.length);
  await ev(`(() => { document.querySelector('#dbg-log .dbg-item:last-child [data-dbg-retry]').click(); return 1; })()`);
  s = await waitItems(2);
  it = s.dbg.items[1];
  raw = parseRaw(it);
  check('retry re-sends same command in same mode', it.text === '今天几号' && it.tag === '/text' && it.status.includes('kind=calendar') && it.statusCls.includes('ok') && !!raw && raw.kind === 'calendar', it.status);
  check('retry used /text again (2 total), still no web/send', JSON.stringify((await checkFetchLog()).filter(u => /text|web\/send/.test(u))) === JSON.stringify(['text', 'text']), JSON.stringify(await checkFetchLog()));

  await ev(`(() => { const i = document.getElementById('dbg-input'); i.value = '现在几点了'; i.dispatchEvent(new Event('input', { bubbles: true })); document.getElementById('dbg-form').requestSubmit(); return 1; })()`);
  s = await waitItems(3);
  it = s.dbg.items[2];
  raw = parseRaw(it);
  check('custom input sends through selected mode', it.text === '现在几点了' && it.tag === '/text' && it.status.includes('kind=time') && it.statusCls.includes('ok') && !!raw && raw.kind === 'time' && it.reply.startsWith('小千千：'), it.status + ' | ' + it.reply);
  await ev(`document.getElementById('dbg-clear').click()`);
  await sleep(150);
  s = await probe();
  check('clear log restores placeholder and count', s.dbg.items.length === 0 && s.dbg.empty === true && s.dbg.count === '0 条');

  // ============ 4. board mode wiring (fetch stubbed so device is not disturbed) ============
  await clickMode('board');
  s = await probe();
  check('board mode re-selected', s.dbg.modeOn.join() === 'board' && s.dbg.chip === expChip0 && (await ev(`localStorage.getItem('xqq_debug_mode')`)) === 'board', s.dbg.chip);
  await ev(`(() => {
    window.fetch = function (u, o) {
      const url = String(u);
      if (url === 'web/send') {
        (window.__boardCalls = window.__boardCalls || []).push({ url: url, method: o && o.method, body: o && o.body, ct: o && o.headers ? o.headers['Content-Type'] : '' });
        return Promise.resolve(new Response(JSON.stringify({
          ok: 1, kind: 'calendar', action: 'none', reply: '测试回复', audios: ['http://127.0.0.1:8000/audio/fake.wav'],
          delivered: true, online: true, playing: null, queued: 0, state: { online: true, sleeping: false }, timing: { brain: 12 }
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
      }
      return window.__origFetch(u, o);
    };
    window.__boardCalls = [];
    window.__fetchLog = [];
    return 1;
  })()`);
  await clickSay('今天星期几');
  s = await waitItems(1);
  it = s.dbg.items[0];
  raw = parseRaw(it);
  const calls1 = await ev(`window.__boardCalls || []`);
  check('board mode: posts text/plain to web/send with exact phrase', calls1.length === 1 && calls1[0].url === 'web/send' && calls1[0].method === 'POST' && calls1[0].body === '今天星期几' && String(calls1[0].ct || '').toLowerCase().includes('text/plain'), JSON.stringify(calls1));
  check('board mode: log tag and delivered fields rendered', it.text === '今天星期几' && it.tag === '/web/send' && it.status.includes('kind=calendar') && it.status.includes('delivered=true') && it.status.includes('online=true') && it.status.includes('queued=0') && it.status.includes('brain=12ms') && it.statusCls.includes('ok'), it.status);
  check('board mode: reply/raw from web/send payload', it.reply === '小千千：测试回复' && !!raw && raw.delivered === true && raw.kind === 'calendar', it.reply + ' | ' + JSON.stringify(raw && { delivered: raw.delivered, kind: raw.kind }));
  check('board mode test stayed fully stubbed (no real fetch)', (await checkFetchLog()).length === 0, JSON.stringify(await checkFetchLog()));

  await ev(`(() => {
    window.__origConfirm = window.confirm;
    window.__confirmLog = [];
    window.__confirmAnswer = false;
    window.confirm = function (msg) { window.__confirmLog.push(String(msg)); return window.__confirmAnswer === true; };
    return 1;
  })()`);
  await clickSay('取消所有提醒');
  await sleep(300);
  let cf = await ev(`window.__confirmLog || []`);
  let pNow = await probe();
  check('danger: confirm dialog appears with warning text, cancel aborts', cf.length === 1 && cf[0].includes('删除所有自定义提醒') && cf[0].includes('确定发送') && pNow.dbg.items.length === 1 && (await ev(`window.__boardCalls.length`)) === 1, cf.join(' | '));
  await clickSay('清空所有记忆');
  await sleep(300);
  cf = await ev(`window.__confirmLog || []`);
  pNow = await probe();
  check('danger: memory wipe needs confirm with irreversible warning, cancel aborts', cf.length === 2 && cf[1].includes('长期记忆') && cf[1].includes('不可恢复') && pNow.dbg.items.length === 1 && (await ev(`window.__boardCalls.length`)) === 1, cf[1] || '');
  await ev(`window.__confirmAnswer = true`);
  await clickSay('取消所有提醒');
  s = await waitItems(2);
  it = s.dbg.items[1];
  cf = await ev(`window.__confirmLog || []`);
  const calls2 = await ev(`window.__boardCalls || []`);
  check('danger: accepting confirm sends the command (stubbed)', cf.length === 3 && calls2.length === 2 && calls2[1].body === '取消所有提醒' && it.text === '取消所有提醒' && it.tag === '/web/send' && it.status.includes('delivered=true'), it.status + ' | ' + JSON.stringify(calls2.map(c => c.body)));
  await ev(`(() => {
    window.fetch = function (u, o) {
      (window.__fetchLog = window.__fetchLog || []).push(String(u));
      return window.__origFetch(u, o);
    };
    window.confirm = window.__origConfirm;
    window.__confirmAnswer = false;
    window.__fetchLog = [];
    return 1;
  })()`);

  // ============ 5. reload restores debug tab + brain mode ============
  await clickMode('brain');
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('reload restores debug tab', async () => {
    const p = await probe();
    return !p.blank && p.tabOn.join() === 'debug' && p.views.debug && !/等待/.test(p.dbg.chip || '');
  }, 15000);
  await sleep(300);
  s = await probe();
  check('reload restores debug tab and brain mode', s.dbg.modeOn.join() === 'brain' && s.dbg.chip === '服务在线 · 仅测大脑' && (s.dbg.note || '').includes('不推板子') && (await ev(`localStorage.getItem('xqq_tab')`)) === 'debug', s.dbg.chip + ' | ' + s.dbg.note);
  await installFetchSpy();
  await clickSay('今天几号');
  await waitItems(1);
  await clickSay('我的提醒有哪些');
  s = await waitItems(2);
  const itSum = s.dbg.items[1];
  const rawSum = parseRaw(itSum);
  check('reminder list query safe and rendered', itSum.status.includes('kind=reminder') && itSum.statusCls.includes('ok') && itSum.reply.startsWith('小千千：') && itSum.reply.includes('提醒') && !!rawSum && rawSum.kind === 'reminder' && Array.isArray(rawSum.reminder && rawSum.reminder.tasks), itSum.status + ' | ' + itSum.reply);
  check('reloaded page used real /text only', JSON.stringify((await checkFetchLog()).filter(u => /text|web\/send/.test(u))) === JSON.stringify(['text', 'text']), JSON.stringify((await checkFetchLog()).filter(u => /text|web\/send/.test(u))));
  await shot('debug_01_desktop.png');

  // ============ 6. mobile 390 ============
  await S('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(700);
  s = await probe();
  const tops = new Set(s.tabRects.map(r => r.top));
  check('mobile: no overflow, 6 tabs in one row and inside viewport', s.overflowX <= 0 && s.tabsBox.w <= s.vw && s.tabsBox.right <= s.vw && s.tabsBox.left >= 0 && s.tabRects.length === 6 && tops.size === 1 && s.tabRects.every(r => r.w >= 30 && r.h >= 30 && r.right <= s.vw), JSON.stringify({ overflowX: s.overflowX, tabs: s.tabsBox, vw: s.vw, tops: [...tops], rects: s.tabRects }));
  check('mobile: debug catalog single column, log kept, form fits', s.views.debug && s.dbg.catalogCols === 1 && s.dbg.items.length === 2 && s.dbg.formFits && s.dbg.modeOn.join() === 'brain', JSON.stringify({ cols: s.dbg.catalogCols, items: s.dbg.items.length, formFits: s.dbg.formFits }));
  await shot('debug_02_mobile.png');
  await S('Emulation.clearDeviceMetricsOverride');
  await sleep(400);

  // ============ 7. offline file:// ============
  await S('Page.navigate', { url: FILE_PAGE });
  await waitFor('file offline load', async () => { const p = await probe(); return !p.blank && p.tabOn.length === 1; }, 15000);
  await clickTab('调试');
  await sleep(500);
  s = await probe();
  check('file:// debug: offline chip and catalog still visible', s.views.debug && s.dbg.chip === '本地服务未启动' && s.dbg.groups.length === 11 && s.dbg.items.length === 0 && s.dbg.empty === true && s.dbg.modeOn.join() === 'board', s.dbg.chip + ' mode=' + s.dbg.modeOn.join());
  await clickSay('今天几号');
  s = await waitItems(1);
  it = s.dbg.items[0];
  check('file:// trigger logs offline warning without crashing', it.text === '今天几号' && it.tag === '/web/send' && it.status.includes('本地服务未启动') && it.statusCls.includes('warn') && it.reply === '', it.tag + ' | ' + it.status);
  await ev(`(() => { const i = document.getElementById('dbg-input'); i.value = '现在几点了'; i.dispatchEvent(new Event('input', { bubbles: true })); document.getElementById('dbg-form').requestSubmit(); return 1; })()`);
  s = await waitItems(2);
  it = s.dbg.items[1];
  check('file:// custom submit also warns offline', it.text === '现在几点了' && it.status.includes('本地服务未启动') && it.statusCls.includes('warn'), it.status);
  await sleep(250);
  await shot('debug_03_offline.png');

  // ============ 8. data invariants ============
  const api1 = await apiSnapshot();
  check('no real data changed (reminders/memory/ledger/city/voice)', JSON.stringify(api1.state) === JSON.stringify(api0.state), JSON.stringify({ before: api0.state, after: api1.state }));
  const mem34 = api1.raw.memory.items.find(x => x.id === 34);
  check('memory item 34 preserved', !!mem34 && mem34.text === '我的生日是二月十二号', JSON.stringify(mem34 || api1.raw.memory.items));
  check('no page errors', pageErrors.length === 0, JSON.stringify(pageErrors));
} catch (e) {
  failed++;
  console.log('TEST ABORTED:', e && e.stack || e);
} finally {
  try { chrome.kill(); } catch {}
  await sleep(300);
  try { fs.rmSync(userDir, { recursive: true, force: true }); } catch {}
  console.log(failed ? `\nRESULT: ${failed} FAILED` : '\nRESULT: ALL PASSED');
  process.exit(failed ? 1 : 0);
}
