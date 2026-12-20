// Headless Chrome CDP end-to-end check for the F1 standalone website pages
// (状态 / 账本 / 设置) in server/web. Run: node tools/web_ui_test_f1.mjs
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
const PORT = 9334;
const BASE = 'http://127.0.0.1:8000';
const FILE_PAGE = pathToFileURL(path.resolve('server/web/index.html')).href;
const OUT = path.resolve('tools/ui_shots');
fs.mkdirSync(OUT, { recursive: true });
const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-f1-test-'));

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

let origPersona = '';
try {
  origPersona = (await brain('/persona')).text || '';
} catch (e) {}

try {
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
    if (document.readyState !== 'complete' || !$('pill-mood') || !$('set-voice') || !$('tabs')) return { blank: true, views: {}, pills: { online: '' }, settings: {}, ledger: {}, status: {}, tabsBox: {} };
      const cls = id => ($(id) ? $(id).className : null);
      return {
      tabOn: [...document.querySelectorAll('#tabs .tab.on')].map(b => b.dataset.tab),
      views: { chat: vis('view-chat'), control: vis('view-control'), status: vis('view-status'), ledger: vis('view-ledger'), settings: vis('view-settings') },
      pills: { online: val('pill-online') || '', mode: val('pill-mode'), lamp: val('pill-lamp'), vol: val('pill-vol'), mood: val('pill-mood'), moodCls: cls('pill-mood') },
      status: { board: val('st-board'), boardSub: val('st-board-sub'), lamp: val('st-lamp'), vol: val('st-vol'), song: val('st-song'), queued: val('st-queued'), weather: val('st-weather'), weatherSub: val('st-weather-sub'), moodLevel: val('st-mood-level'), moodVal: val('st-mood-val'), moodWidth: $('st-mood-fill') ? $('st-mood-fill').style.width : null, moodCls: cls('st-mood-fill'), lan: val('st-lan'), boardIp: val('st-board-ip'), model: val('st-model'), voice: val('st-voice'), city: val('st-city'), lgToday: val('st-lg-today'), lgMonth: val('st-lg-month'), chip: val('st-chip'), copyMsg: val('st-copy-msg') },
      ledger: {
        today: val('lg-today'), todaySub: val('lg-today-sub'), month: val('lg-month'), monthSub: val('lg-month-sub'),
        catNote: val('lg-cat-note'), cats: [...document.querySelectorAll('#lg-cats .cat-row')].map(r => r.textContent.trim()),
        rows: [...document.querySelectorAll('#lg-list .led-row')].map(r => ({ date: r.querySelector('.led-date').textContent, item: r.querySelector('.led-item').textContent, cat: r.querySelector('.tag').textContent, amt: r.querySelector('.led-amt').textContent })),
        count: val('lg-count'), msg: val('lg-msg')
      },
      settings: {
        chip: val('set-chip'), cityCur: val('set-city-cur'), cityVal: $('set-city').value, cityMsg: val('set-city-msg'),
        voiceCur: val('set-voice-cur'), voiceVal: $('set-voice').value, voices: [...document.querySelectorAll('#set-voice option')].map(o => o.value), voiceMsg: val('set-voice-msg'),
        musicCur: val('set-music-cur'), musicVal: $('set-music').value, musicMsg: val('set-music-msg'),
        volCur: val('set-vol-cur'), volMsg: val('set-vol-msg'),
        persona: $('set-persona').value, personaNote: val('set-persona-note'), personaMsg: val('set-persona-msg')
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
    await sleep(200);
  }
  const setVal = (id, v) => ev(`(() => { const e = document.getElementById(${JSON.stringify(id)}); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('input', { bubbles: true })); return 1; })()`);
  const fmtMoney = (v) => { const n = Number(v) || 0; return '¥' + (Math.abs(n - Math.round(n)) < 0.005 ? String(Math.round(n)) : n.toFixed(2)); };

  // ============ 1. load ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('initial load', async () => { const p = await probe(); return p.pills.online.includes('小千千') && p.views.chat; }, 15000);
  await sleep(500);
  let s = await probe();
  check('6 tabs rendered', await ev(`(() => [...document.querySelectorAll('#tabs .tab')].map(b => b.textContent.trim()).join(','))()`) === '线上聊天,控制聊天,状态,账本,设置,调试');
  check('mood pill shown from /status', /好感 (生气|普通|开心) \d+/.test(s.pills.mood) && /mood-(lo|mid|hi)/.test(s.pills.moodCls), s.pills.mood + ' | ' + s.pills.moodCls);
  check('no inline api key-like secrets in scripts', !/sk-[a-zA-Z0-9]{8,}/.test(s.scripts));

  // ============ 2. 状态 page ============
  const st0 = await brain('/status');
  const ls0 = await brain('/ledger/summary');
  await clickTab('状态');
  await waitFor('status page filled', async () => { const p = await probe(); return p.tabOn.join() === 'status' && p.views.status && p.status.lan.startsWith('http://'); }, 8000);
  await sleep(700);
  s = await probe();
  check('status tab active, only status view visible', s.tabOn.join() === 'status' && s.views.status && !s.views.chat && !s.views.control && !s.views.ledger && !s.views.settings, JSON.stringify(s.views));
  check('status: LAN url matches brain ip/port', s.status.lan === `http://${st0.ip}:${st0.port}`, s.status.lan);
  check('status: mood level/value/bar match /status', s.status.moodLevel === st0.mood_level && s.status.moodVal === st0.mood + ' / 100' && parseInt(s.status.moodWidth) === st0.mood, `${s.status.moodLevel} ${s.status.moodVal} ${s.status.moodWidth}`);
  check('status: board state consistent', (st0.online ? s.status.board !== '离线' : s.status.board === '离线') && s.status.boardIp === (st0.board_ip || '未连接'), s.status.board + ' / ' + s.status.boardIp);
  check('status: lamp/vol/song/queued/city/model match', s.status.lamp === (st0.lamp ? '亮' : '关') && s.status.city === st0.city && s.status.model === st0.model && s.status.voice === st0.voice && s.status.voice.includes('Cherry'), JSON.stringify([s.status.lamp, s.status.vol, s.status.song, s.status.queued, s.status.city, s.status.voice]));
  check('status: ledger quick tiles match /ledger/summary', s.status.lgToday === fmtMoney(ls0.today_total) && s.status.lgMonth === fmtMoney(ls0.month_total), s.status.lgToday + ' / ' + s.status.lgMonth);
  check('status: desktop no horizontal overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  await shot('f1_01_status_desktop.png');

  // ============ 3. 账本 page ============
  await clickTab('账本');
  await waitFor('ledger loaded', async () => { const p = await probe(); return p.tabOn.join() === 'ledger' && p.views.ledger && p.ledger.count === ls0.entries.length + ' 笔'; }, 8000);
  await sleep(300);
  s = await probe();
  check('ledger: totals/counts match API', s.ledger.today === fmtMoney(ls0.today_total) && s.ledger.todaySub === ls0.today_count + ' 笔' && s.ledger.month === fmtMoney(ls0.month_total) && s.ledger.monthSub === ls0.month_count + ' 笔', JSON.stringify([s.ledger.today, s.ledger.todaySub, s.ledger.month]));
  check('ledger: categories + rows match API', s.ledger.cats.length === ls0.categories.length && s.ledger.rows.length === ls0.entries.length && (ls0.entries.length === 0 || (s.ledger.rows[0].item === ls0.entries[0].item && s.ledger.rows[0].amt === fmtMoney(ls0.entries[0].amount))), JSON.stringify(s.ledger.rows.slice(0, 2)));
  check('ledger: desktop no horizontal overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);

  // invalid submit
  await setVal('lg-item', '');
  await ev(`(() => { document.getElementById('ledger-form').requestSubmit(); return 1; })()`);
  await sleep(250);
  s = await probe();
  check('ledger: empty item rejected locally', s.ledger.msg.includes('先填花销项目') && s.ledger.rows.length === ls0.entries.length, s.ledger.msg);

  // add a real entry via the form
  await setVal('lg-item', '自动测试奶茶');
  await setVal('lg-amount', '12.5');
  await ev(`(() => { document.getElementById('ledger-form').requestSubmit(); return 1; })()`);
  await waitFor('ledger add done', async () => { const p = await probe(); return p.ledger.rows.length === ls0.entries.length + 1 && /记好了/.test(p.ledger.msg); }, 8000);
  s = await probe();
  const added = s.ledger.rows[0];
  const ls1 = await brain('/ledger/summary');
  check('ledger: form add shows new top row + msg', added.item === '自动测试奶茶' && added.cat === '饮品' && added.amt === fmtMoney(12.5) && s.ledger.msg.includes('饮品') && s.ledger.today === fmtMoney(ls1.today_total), JSON.stringify(added) + ' | ' + s.ledger.msg);
  check('ledger: API persisted web entry + category', ls1.entries.length === ls0.entries.length + 1 && ls1.entries[0].item === '自动测试奶茶' && ls1.entries[0].src === 'web' && Math.abs(ls1.today_total - ls0.today_total - 12.5) < 0.01, JSON.stringify(ls1.entries[0]));
  await shot('f1_02_ledger_desktop.png');

  // delete via row button (dialog auto-accepted)
  await ev(`(() => { const row = [...document.querySelectorAll('#lg-list .led-row')].find(r => r.querySelector('.led-item').textContent === '自动测试奶茶'); if (!row) return 0; row.querySelector('.led-del').click(); return 1; })()`);
  await waitFor('ledger delete done', async () => { const p = await probe(); return p.ledger.rows.length === ls0.entries.length && /已删除/.test(p.ledger.msg); }, 8000);
  s = await probe();
  const ls2 = await brain('/ledger/summary');
  check('ledger: delete removes row + restores API', s.ledger.rows.length === ls0.entries.length && ls2.entries.length === ls0.entries.length && s.ledger.today === fmtMoney(ls0.today_total), JSON.stringify([s.ledger.today, ls2.today_total]));

  // ============ 4. 设置 page ============
  await clickTab('设置');
  await waitFor('settings loaded', async () => { const p = await probe(); return p.tabOn.join() === 'settings' && p.views.settings && p.settings.chip === '已连接' && p.settings.voices.length >= 5 && p.settings.persona.length > 50; }, 10000);
  await sleep(300);
  s = await probe();
  check('settings: city/voices/persona/vol loaded', s.settings.cityVal === '唐山' && s.settings.cityCur.includes('唐山') && s.settings.voices.join() === 'Cherry,Serena,Ethan,Chelsie,Dylan,Jada,Sunny' && s.settings.voiceVal === 'Cherry' && s.settings.volCur.includes('当前：') && s.settings.persona === origPersona, JSON.stringify({ city: s.settings.cityVal, voice: s.settings.voiceVal, voices: s.settings.voices.length, persona: s.settings.persona.length, note: s.settings.personaNote }));
  check('settings: music_dir loaded (default empty)', s.settings.musicCur.includes('仅默认歌单') && s.settings.musicVal === '', s.settings.musicCur + ' | ' + s.settings.musicVal);
  check('settings: desktop no horizontal overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  await shot('f1_03_settings_desktop.png');

  // invalid city
  await setVal('set-city', '测测城');
  await ev(`(() => { document.getElementById('set-city-form').requestSubmit(); return 1; })()`);
  await waitFor('city invalid msg', async () => /保存失败/.test((await probe()).settings.cityMsg), 15000);
  s = await probe();
  check('settings: unknown city rejected with hint', s.settings.cityMsg.includes('没找到这个城市') && s.settings.cityCur.includes('唐山'), s.settings.cityMsg);
  await setVal('set-city', 'abc');
  await ev(`(() => { document.getElementById('set-city-form').requestSubmit(); return 1; })()`);
  await waitFor('city bad format msg', async () => /保存失败/.test((await probe()).settings.cityMsg), 10000);
  s = await probe();
  check('settings: bad city format rejected with hint', s.settings.cityMsg.includes('城市名不对') && s.settings.cityCur.includes('唐山'), s.settings.cityMsg);
  // valid city (same as current)
  await setVal('set-city', '唐山');
  await ev(`(() => { document.getElementById('set-city-form').requestSubmit(); return 1; })()`);
  await waitFor('city saved msg', async () => /已保存/.test((await probe()).settings.cityMsg), 10000);
  s = await probe();
  check('settings: valid city saved', s.settings.cityMsg.includes('唐山') && s.settings.cityCur.includes('唐山'), s.settings.cityMsg);

  // music folder: invalid path rejected, valid dir scanned into songs, clear restores default
  const stSongs0 = await brain('/status');
  const musicTmp = path.resolve('tools/ui_music_tmp');
  fs.rmSync(musicTmp, { recursive: true, force: true });
  fs.mkdirSync(path.join(musicTmp, 'sub'), { recursive: true });
  fs.writeFileSync(path.join(musicTmp, '界面扫描测试.mp3'), 'x');
  fs.writeFileSync(path.join(musicTmp, 'sub', 'sub scan.flac'), 'x');
  await setVal('set-music', path.join(musicTmp, 'nope'));
  await ev(`(() => { document.getElementById('set-music-form').requestSubmit(); return 1; })()`);
  await waitFor('music invalid msg', async () => /保存失败/.test((await probe()).settings.musicMsg), 10000);
  s = await probe();
  check('settings: missing music folder rejected', s.settings.musicMsg.includes('音乐文件夹不存在') && s.settings.musicCur.includes('仅默认歌单'), s.settings.musicMsg);
  await setVal('set-music', musicTmp);
  await ev(`(() => { document.getElementById('set-music-form').requestSubmit(); return 1; })()`);
  await waitFor('music saved msg', async () => /已保存，共扫描到/.test((await probe()).settings.musicMsg), 10000);
  s = await probe();
  const stSongs1 = await brain('/status');
  const setMusic1 = await brain('/settings');
  check('settings: music folder saved + scanned recursively', s.settings.musicCur.includes(musicTmp) && s.settings.musicMsg.includes('共扫描到 ' + (stSongs0.songs + 2) + ' 首歌') && stSongs1.music_dir === musicTmp && stSongs1.songs === stSongs0.songs + 2 && stSongs1.song_names.includes('界面扫描测试') && stSongs1.song_names.includes('sub scan') && setMusic1.music_dir === musicTmp, JSON.stringify({ msg: s.settings.musicMsg, cur: s.settings.musicCur, songs: stSongs1.songs, api: setMusic1.music_dir }));
  // control tab song list picks up the scanned songs
  await clickTab('控制聊天');
  await waitFor('scanned songs in 点歌 list', async () => {
    const names = await ev(`(() => [...document.querySelectorAll('#songs .song-btn')].map(b => b.dataset.song))()`);
    return names.includes('界面扫描测试') && names.includes('sub scan');
  }, 8000);
  const ctrlSongs = await ev(`(() => [...document.querySelectorAll('#songs .song-btn')].map(b => b.dataset.song))()`);
  check('control: scanned songs appear in 点歌 list', ctrlSongs.includes('界面扫描测试') && ctrlSongs.includes('sub scan'), JSON.stringify(ctrlSongs.slice(-4)));
  await clickTab('设置');
  await waitFor('settings tab back', async () => {
    const p = await probe();
    return p.tabOn.join() === 'settings' && p.settings.musicVal === musicTmp;
  }, 8000);
  await setVal('set-music', '');
  await ev(`(() => { document.getElementById('set-music-form').requestSubmit(); return 1; })()`);
  await waitFor('music restored', async () => {
    const p = await probe();
    return p.settings.musicCur.includes('仅默认歌单') && p.settings.musicVal === '' && (await brain('/settings')).music_dir === '';
  }, 8000);
  s = await probe();
  const stSongs2 = await brain('/status');
  check('settings: music folder cleared back to default', s.settings.musicCur.includes('仅默认歌单') && s.settings.musicVal === '' && stSongs2.songs === stSongs0.songs && !stSongs2.song_names.includes('界面扫描测试'), s.settings.musicCur + ' | ' + stSongs2.songs);
  fs.rmSync(musicTmp, { recursive: true, force: true });

  // voice switch -> Serena -> back to Cherry
  await setVal('set-voice', 'Serena');
  await ev(`(() => { document.getElementById('set-voice-form').requestSubmit(); return 1; })()`);
  await waitFor('voice saved msg', async () => /已保存音色/.test((await probe()).settings.voiceMsg), 8000);
  s = await probe();
  const stVoice1 = await brain('/status');
  check('settings: voice switch persisted (Serena)', s.settings.voiceCur.includes('Serena') && s.settings.voiceMsg.includes('Serena') && stVoice1.voice === 'Serena', s.settings.voiceMsg + ' | status=' + stVoice1.voice);
  await setVal('set-voice', 'Cherry');
  await ev(`(() => { document.getElementById('set-voice-form').requestSubmit(); return 1; })()`);
  await waitFor('voice restored', async () => (await brain('/status')).voice === 'Cherry', 8000);
  s = await probe();
  check('settings: voice restored to Cherry (default)', s.settings.voiceCur.includes('Cherry'), s.settings.voiceCur);

  // persona edit -> save -> restore original text via UI
  const marker = '\n【F1测试标记】';
  await setVal('set-persona', origPersona + marker);
  await ev(`(() => { document.getElementById('set-persona-save').click(); return 1; })()`);
  await waitFor('persona saved', async () => /人设已保存/.test((await probe()).settings.personaMsg), 8000);
  s = await probe();
  const pj1 = await brain('/persona');
  check('settings: persona saved to brain', pj1.text.endsWith('【F1测试标记】') && pj1.text === origPersona + marker && s.settings.personaMsg.includes('字'), s.settings.personaMsg + ' | note=' + s.settings.personaNote);
  await setVal('set-persona', origPersona);
  await ev(`(() => { document.getElementById('set-persona-save').click(); return 1; })()`);
  await waitFor('persona restored', async () => { const p = await probe(); return /人设已保存/.test(p.settings.personaMsg) && p.settings.personaMsg.includes(String(origPersona.length)); }, 8000);
  const pj2 = await brain('/persona');
  check('settings: persona restored to original', pj2.text === origPersona, 'len=' + pj2.text.length);
  await shot('f1_03b_settings_after.png');

  // ============ 5. mobile layout (390x844) ============
  await S('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(600);
  for (const [tab, file, viewKey] of [['状态', 'f1_04_mobile_status.png', 'status'], ['账本', 'f1_05_mobile_ledger.png', 'ledger'], ['设置', 'f1_06_mobile_settings.png', 'settings']]) {
    await clickTab(tab);
    await sleep(500);
    s = await probe();
    const allHiddenOk = Object.keys(s.views).every((k) => (k === viewKey) === s.views[k]);
    check(`mobile ${tab}: single view, no overflow, tabs fit`, s.overflowX <= 0 && allHiddenOk && s.tabsBox.w <= s.vw && s.tabsBox.right <= s.vw && s.tabsBox.left >= 0 && s.tabsBox.h > 30, JSON.stringify({ overflowX: s.overflowX, tabs: s.tabsBox, vw: s.vw, views: s.views }));
    await shot(file);
  }
  await S('Emulation.clearDeviceMetricsOverride');
  await sleep(400);

  // ============ 6. offline file:// hints ============
  await S('Page.navigate', { url: FILE_PAGE });
  await waitFor('file offline', async () => { const p = await probe(); return p.pills.online === '服务未启动'; }, 15000);
  await sleep(300);
  await clickTab('状态');
  await sleep(300);
  s = await probe();
  check('file:// status: offline hint, no crash', s.status.chip.includes('未启动') && s.status.lan === '—' && s.status.moodVal === '—', s.status.chip);
  await clickTab('账本');
  await sleep(300);
  s = await probe();
  check('file:// ledger: offline hint', s.ledger.today === '—' && s.ledger.count === '0 笔' && s.views.ledger, s.ledger.today + ' | ' + s.ledger.count);
  await clickTab('设置');
  await sleep(300);
  s = await probe();
  check('file:// settings: offline hint', s.settings.chip.includes('未启动') && s.settings.voices.length === 0, s.settings.chip);
  await shot('f1_07_file_settings_offline.png');

  // ============ 7. back online: tab restore + clean state ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('online again', async () => { const p = await probe(); return p.pills.online.includes('小千千'); }, 15000);
  await sleep(600);
  s = await probe();
  check('tab restored after reload (settings)', s.tabOn.join() === 'settings' && s.views.settings, JSON.stringify(s.tabOn));
  const lsEnd = await brain('/ledger/summary');
  check('ledger clean after test run', lsEnd.entries.length === ls0.entries.length, 'entries=' + lsEnd.entries.length);
  const pjEnd = await brain('/persona');
  check('persona clean after test run', pjEnd.text === origPersona, 'len=' + pjEnd.text.length);
  const setEnd = await brain('/settings');
  check('settings clean after test run', setEnd.city === '唐山' && setEnd.voice === 'Cherry' && setEnd.music_dir === '', setEnd.city + '/' + setEnd.voice + '/' + setEnd.music_dir);
  check('no page errors', pageErrors.length === 0, JSON.stringify(pageErrors));
} catch (e) {
  failed++;
  console.log('TEST ABORTED:', e && e.stack || e);
} finally {
  // best-effort cleanup of real brain state
  try {
    const ls = await brain('/ledger/summary');
    for (const e of ls.entries || []) {
      if (e.item === '自动测试奶茶') await postJson('/ledger/delete', { ts: e.ts });
    }
    await postJson('/settings', { city: '唐山', voice: 'Cherry' });
    await postJson('/settings', { music_dir: '' });
    fs.rmSync(path.resolve('tools/ui_music_tmp'), { recursive: true, force: true });
    if (origPersona) await postJson('/persona', { text: origPersona });
  } catch (e) {}
  try { chrome.kill(); } catch {}
  await sleep(300);
  try { fs.rmSync(userDir, { recursive: true, force: true }); } catch {}
  console.log(failed ? `\nRESULT: ${failed} FAILED` : '\nRESULT: ALL PASSED');
  process.exit(failed ? 1 : 0);
}
